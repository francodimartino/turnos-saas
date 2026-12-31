"""La matriz de autorización (`contratos/autorizacion.json`) coincide con las rutas de cada backend y se cumple.

Con las piezas falsas de cada servicio (sin red ni base):

  - Cada ruta publicada está en la matriz y cada entrada de la matriz es una ruta real: un endpoint nuevo sin
    declarar quién lo puede llamar rompe este test.
  - Para cada endpoint, cada negocio (A y B) y cada quien llama (anónimo, cliente web de cada negocio, staff sin
    permisos, staff con otro permiso, staff con el permiso, owner), lo que la matriz no permite da 401, 403 o 404 y
    un cuerpo sin datos; lo que permite no se rechaza por autorización.

Las pruebas con la base real y los roles de Postgres están en
`tests/integracion/test_matriz_autorizacion_integracion.py`.
"""

import asyncio
import json
import re
import secrets
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from http.cookies import SimpleCookie
from typing import Any

import asyncpg
import httpx
import pytest
from admin_backend.tests.soporte import ORIGEN as ORIGEN_ADMIN
from admin_backend.tests.soporte import ConnFalsa as ConnAdmin
from admin_backend.tests.soporte import PoolFalso as PoolAdmin
from admin_backend.tests.soporte import app_de_prueba as app_admin
from admin_backend.tests.soporte import http as http_admin
from admin_backend.tests.soporte import sesion_json as sesion_json_admin
from admin_backend.tests.soporte import token as token_admin
from dashboard_backend.tests.soporte import ORIGEN as ORIGEN_PANEL
from dashboard_backend.tests.soporte import ConnFalsa as ConnPanel
from dashboard_backend.tests.soporte import PoolFalso, config_prueba, sesion_json
from dashboard_backend.tests.soporte import app_de_prueba as app_panel
from dashboard_backend.tests.soporte import http as http_panel
from dashboard_backend.tests.soporte import token as token_panel
from fastapi import FastAPI
from platform_auth import ErrorCambioEmail, ErrorFactoresMfa, ErrorInvitacion, Permiso
from soporte_matriz_autorizacion import (
    CODIGOS_DE_RECHAZO,
    ROLES,
    cargar_matriz,
    casos_limite,
    diferencias,
    endpoints_de,
    endpoints_de_la_matriz,
    es_error_de_dominio,
    pedido_de,
    permisos_de,
    recibe_entradas,
    sin_datos,
)
from turnos_almacenamiento import ClienteAlmacenamiento
from turnos_bot import crear_app as crear_app_bot
from turnos_bot.tests.conftest import PoolFalso as PoolBot
from turnos_bot.tests.conftest import update as update_telegram
from turnos_email import ErrorEmail
from turnos_proteccion_login import ConfigIp, TurnstileNoDisponible
from turnos_seguridad_http import ConfigOrigen
from web_backend import cookie_sesion
from web_backend.tests.soporte import ORIGEN as ORIGEN_WEB
from web_backend.tests.soporte import TENANT_A, TENANT_B
from web_backend.tests.soporte import app_de_prueba as app_web
from web_backend.tests.soporte import http as http_web

ENCABEZADO_IP = "cf-connecting-ip"
PERMISOS = tuple(p.value for p in Permiso)
NEGOCIOS = ("A", "B")


# --- Servicios: cada uno arma su app de prueba y sabe llamar como cada quien ----------------------------------------


@dataclass
class Llamada:
    quien: str  # nombre de quien llama, para el mensaje de falla
    rol: str  # el rol de la matriz que representa
    # Si es True, representa al staff que no tiene el permiso del endpoint (solo cuenta cuando el endpoint lo pide).
    sin_el_permiso: bool = False


class _ConnPanelConPermisos(ConnPanel):
    """Conexión del panel que contesta el permiso por clave y el owner según lo configurado."""

    def __init__(self) -> None:
        super().__init__()
        self.permisos: frozenset[str] = frozenset()
        self.falla: BaseException | None = None  # la base se cae: toda consulta levanta esto
        # La base rechaza el dato con un `check` (como las duraciones, precios y rangos reales): solo las escrituras
        # y búsquedas que el doble no sabe contestar.
        self.rechaza_datos = False

    async def execute(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        return await super().execute(sql, *args)

    async def fetch(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        if sql.strip() == "select key from public.permissions":
            return [{"key": clave} for clave in self.catalogo_permisos]
        return await super().fetch(sql, *args)

    async def fetchval(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        return await super().fetchval(sql, *args)

    async def fetchrow(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        if "u.is_owner, u.is_active" in sql and "exists" in sql:
            clave = getattr(args[2], "value", args[2]) if len(args) > 2 else None
            return {
                "is_owner": self.estado_tenant["is_owner"],
                "is_active": True,
                "tiene": clave in self.permisos,
            }
        fila = await super().fetchrow(sql, *args)
        if fila is None and self.rechaza_datos:
            raise asyncpg.exceptions.CheckViolationError("el dato no cumple la restricción")
        return fila


class _AdminFalso:
    def __init__(self) -> None:
        self.falla: BaseException | None = None
        self.falla_cambio: BaseException | None = None

    async def invitar_por_email(self, email, nombre=None):
        if self.falla is not None:
            raise self.falla
        return uuid.uuid4()

    async def cambiar_email(self, auth_user_id, email_nuevo):
        if self.falla_cambio is not None:
            raise self.falla_cambio


class _CorreoPanel:
    """Cliente de email del panel de prueba: no envía nada; falla si se le pide."""

    def __init__(self) -> None:
        self.falla: BaseException | None = None

    async def enviar(self, *_args, **_kwargs):
        if self.falla is not None:
            raise self.falla

    async def cerrar(self):
        return None


class _Almacenamiento:
    """Storage de prueba: contesta 500 a todo (nada de lo que se prueba acá lo necesita) o corta la red."""

    def __init__(self) -> None:
        self.cortado = False
        self.cliente = ClienteAlmacenamiento(
            "https://proy.supabase.co",
            "clave-" + secrets.token_hex(8),
            http=httpx.AsyncClient(transport=httpx.MockTransport(self._atender)),
        )

    def _atender(self, req: httpx.Request) -> httpx.Response:
        if self.cortado:
            raise httpx.ConnectError("sin red", request=req)
        return httpx.Response(500, json={})


class ServicioPanel:
    nombre = "dashboard-backend"

    def __init__(self) -> None:
        pool = PoolFalso()
        pool.conn = _ConnPanelConPermisos()
        self.almacenamiento = _Almacenamiento()
        self.admin = _AdminFalso()
        self.app, self.supabase, self.pool = app_panel(
            pool=pool,
            almacenamiento=self.almacenamiento.cliente,
            # La matriz hace cientos de pedidos seguidos con las mismas sesiones: sin esto contestaría el tope de
            # pedidos (429) en vez de la autorización. El tope tiene sus propias pruebas.
            config=config_prueba(
                config_ip=ConfigIp(header=ENCABEZADO_IP),
                pedidos_limite_sesion=1_000_000,
                pedidos_limite_negocio=1_000_000,
            ),
        )
        self.supabase.responder("POST", "/auth/v1/token", 200, sesion_json())
        # El staff sin segundo factor (aal1): su cuenta no tiene factores verificados.
        self.supabase.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": "ana@ejemplo.test"})
        self.app.state.cliente_admin = self.admin
        self.correo = _CorreoPanel()
        self.app.state.cliente_email = self.correo
        self.tenant = uuid.uuid4()
        self.negocio = "A"

    def llamadas(self, entrada: dict) -> list[Llamada]:
        llamadas = [
            Llamada("anonimo", "anonimo"),
            Llamada("cliente_web_de_a", "cliente_web"),
            Llamada("cliente_web_de_b", "cliente_web"),
            Llamada("staff_sin_permisos", "staff", sin_el_permiso=True),
            Llamada("staff_con_el_permiso", "staff"),
            Llamada("owner", "owner"),
        ]
        llamadas.extend(
            Llamada(f"staff_con_todos_menos_{p}", "staff", sin_el_permiso=True) for p in permisos_de(entrada)
        )
        return llamadas

    FALLAS = ("base", "almacenamiento", "proveedor_de_auth", "invitaciones", "email", "cambio_email")

    @contextmanager
    def base_que_rechaza_datos(self):
        self.pool.conn.rechaza_datos = True
        try:
            yield
        finally:
            self.pool.conn.rechaza_datos = False

    def valores_base(self) -> dict[str, str]:
        return {}

    @contextmanager
    def con_falla(self, tipo: str):
        """Mientras dura el bloque, la dependencia `tipo` falla."""
        if tipo == "base":
            self.pool.conn.falla = OSError("conexión cortada")
        elif tipo == "almacenamiento":
            self.almacenamiento.cortado = True
        elif tipo == "proveedor_de_auth":
            self.supabase.fallar_red("POST", "/auth/v1/token")
            self.supabase.fallar_red("POST", "/auth/v1/factors")
            self.supabase.fallar_red("POST", "/auth/v1/verify")
            self.supabase.fallar_red("POST", "/auth/v1/logout")
        elif tipo == "invitaciones":
            self.admin.falla = ErrorInvitacion("el proveedor no responde", reintentable=True)
        elif tipo == "email":
            self.correo.falla = ErrorEmail(estado_http=502)
        elif tipo == "cambio_email":
            self.admin.falla_cambio = ErrorCambioEmail("el proveedor no responde", reintentable=True)
        try:
            yield
        finally:
            self.pool.conn.falla = None
            self.almacenamiento.cortado = False
            self.admin.falla = None
            self.admin.falla_cambio = None
            self.correo.falla = None
            self.supabase.responder("POST", "/auth/v1/token", 200, sesion_json())
            for ruta in ("/auth/v1/factors", "/auth/v1/verify", "/auth/v1/logout"):
                self.supabase.rutas.pop(("POST", ruta), None)

    async def cabeceras_de(self, llamada: Llamada, entrada: dict) -> dict:
        requeridos = permisos_de(entrada)
        # Una IP distinta por pedido: los topes de intentos por IP no deben mezclar un caso con el otro.
        cabeceras = {"Origin": ORIGEN_PANEL, ENCABEZADO_IP: f"198.51.100.{secrets.randbelow(250) + 1}"}
        es_owner = llamada.rol == "owner"
        if llamada.quien.startswith("staff_con_todos_menos_"):
            permisos = frozenset(PERMISOS) - {llamada.quien.removeprefix("staff_con_todos_menos_")}
        elif llamada.rol == "staff" and not llamada.sin_el_permiso:
            permisos = frozenset(requeridos)
        else:
            permisos = frozenset()
        self.pool.conn.permisos = permisos
        self.pool.conn.estado_tenant = {"status": "active", "is_owner": es_owner, "is_active": True, "aceptada": True}
        if llamada.rol in ("staff", "owner"):
            jwt = token_panel(
                user_id=uuid.uuid4(),
                tenant_id=self.tenant,
                is_owner=es_owner,
                aal="aal2" if es_owner else "aal1",
                totp_hace=0 if es_owner else None,
            )
            cabeceras["Cookie"] = f"__Host-dash_acceso={jwt}; __Host-dash_refresco=refresco-{secrets.token_hex(4)}"
        elif llamada.rol == "cliente_web":
            tenant_cliente = TENANT_A if llamada.quien.endswith("_a") else TENANT_B
            cabeceras["Cookie"] = f"{cookie_sesion.nombre(tenant_cliente)}={secrets.token_hex(16)}"
        return cabeceras

    async def llamar(
        self,
        llamada: Llamada,
        clave: str,
        entrada: dict,
        valores: dict[str, str] | None = None,
        *,
        cabeceras: dict | None = None,
        pedido: dict | None = None,
    ) -> httpx.Response:
        cabeceras = cabeceras or await self.cabeceras_de(llamada, entrada)
        pedido = pedido or pedido_de(self.app, clave, valores or {}, entrada.get("cuerpo"))
        return await http_panel(self.app).request(
            clave.split(" ", 1)[0],
            pedido["url"],
            params=pedido["params"],
            json=pedido.get("json"),
            content=pedido.get("contenido"),
            headers={**cabeceras, **({"Content-Type": "application/json"} if pedido.get("contenido") else {})},
        )


class ServicioWeb:
    nombre = "web-backend"

    def __init__(self) -> None:
        self.app, self.pool = app_web()
        self.negocio = "A"
        self._contador = 0

    def _slug(self, de: str) -> str:
        return "sol" if de == "A" else "luna"

    async def _abrir_sesion(self, negocio: str) -> str:
        self._contador += 1
        email = f"cliente{self._contador}-{negocio.lower()}@ejemplo.test"
        cabeceras = {"CF-Connecting-IP": f"203.0.113.{self._contador % 250 + 1}", "Origin": ORIGEN_WEB}
        slug = self._slug(negocio)
        cliente = http_web(self.app)
        r = await cliente.post(
            f"/negocios/{slug}/codigos", json={"email": email, "turnstile_token": "captcha"}, headers=cabeceras
        )
        assert r.status_code == 202, r.text
        codigo = self.app.state.cliente_email.ultimo_codigo()
        r = await cliente.post(f"/negocios/{slug}/sesion", json={"email": email, "codigo": codigo}, headers=cabeceras)
        assert r.status_code == 200, r.text
        tenant = TENANT_A if negocio == "A" else TENANT_B
        nombre = cookie_sesion.nombre(tenant)
        return f"{nombre}={SimpleCookie(r.headers['set-cookie'])[nombre].value}"

    def llamadas(self, entrada: dict) -> list[Llamada]:
        return [
            Llamada("anonimo", "anonimo"),
            Llamada("staff", "staff"),
            Llamada("owner", "owner"),
            Llamada("cliente_del_negocio", "cliente_web"),
            Llamada("cliente_del_otro_negocio", "cliente_web", sin_el_permiso=True),
        ]

    FALLAS = ("base", "pool", "turnstile_caido", "turnstile_rechaza", "email")

    @contextmanager
    def base_que_rechaza_datos(self):
        yield  # el doble de la web ya contesta como la base: la rechaza o no encuentra, nunca devuelve None suelto

    def valores_base(self) -> dict[str, str]:
        return {"slug": self._slug(self.negocio)}

    @contextmanager
    def con_falla(self, tipo: str):
        """Mientras dura el bloque, la dependencia `tipo` falla."""
        conn, turnstile, email = self.pool.conn, self.app.state.turnstile, self.app.state.cliente_email
        if tipo == "base":
            conn.error = asyncpg.exceptions.ConnectionDoesNotExistError("conexión cortada")
        elif tipo == "pool":
            self.pool.error_al_adquirir = OSError("sin conexiones")
        elif tipo == "turnstile_caido":
            turnstile.error = TurnstileNoDisponible()
        elif tipo == "turnstile_rechaza":
            turnstile.valido = False
        elif tipo == "email":
            email.error = ErrorEmail(estado_http=503)
        try:
            yield
        finally:
            conn.error = None
            self.pool.error_al_adquirir = None
            turnstile.error = None
            turnstile.valido = True
            email.error = None

    async def cabeceras_de(self, llamada: Llamada, entrada: dict) -> dict:
        cabeceras = {"Origin": ORIGEN_WEB, "CF-Connecting-IP": "198.51.100.9"}
        if llamada.rol in ("staff", "owner"):
            # Credenciales del panel: el servicio público no las conoce.
            cabeceras["Cookie"] = "__Host-dash_acceso=" + token_panel(user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
            cabeceras["Authorization"] = "Bearer " + token_panel(user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
        elif llamada.rol == "cliente_web":
            propio = self.negocio if llamada.quien == "cliente_del_negocio" else ("B" if self.negocio == "A" else "A")
            cabeceras["Cookie"] = await self._abrir_sesion(propio)
        return cabeceras

    async def llamar(
        self,
        llamada: Llamada,
        clave: str,
        entrada: dict,
        valores: dict[str, str] | None = None,
        *,
        cabeceras: dict | None = None,
        pedido: dict | None = None,
    ) -> httpx.Response:
        cabeceras = cabeceras or await self.cabeceras_de(llamada, entrada)
        pedido = pedido or pedido_de(
            self.app, clave, {"slug": self._slug(self.negocio), **(valores or {})}, entrada.get("cuerpo")
        )
        return await http_web(self.app).request(
            clave.split(" ", 1)[0],
            pedido["url"],
            params=pedido["params"],
            json=pedido.get("json"),
            content=pedido.get("contenido"),
            headers={**cabeceras, **({"Content-Type": "application/json"} if pedido.get("contenido") else {})},
        )


class _ConnAdmin(ConnAdmin):
    """Conexión del admin: la base se cae (toda consulta levanta `falla`) o rechaza el dato con un `check`."""

    def __init__(self) -> None:
        super().__init__()
        self.falla: BaseException | None = None
        self.rechaza_datos = False

    async def execute(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        return await super().execute(sql, *args)

    async def fetch(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        return []

    async def fetchval(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        return await super().fetchval(sql, *args)

    async def fetchrow(self, sql, *args):
        if self.falla is not None:
            raise self.falla
        fila = await super().fetchrow(sql, *args)
        escribe = sql.lstrip().lower().startswith(("insert", "update", "delete"))
        if fila is None and escribe and self.rechaza_datos:
            raise asyncpg.exceptions.CheckViolationError("el dato no cumple la restricción")
        return fila


class _AuthAdminDeFactores:
    """Auth Admin API de prueba: invitaciones y factores TOTP; todo falla si `falla` está puesto."""

    def __init__(self) -> None:
        self.falla = False

    async def invitar(self, email, nombre=None):
        if self.falla:
            raise ErrorInvitacion("el proveedor no responde", reintentable=True)
        return uuid.uuid4()

    async def listar_factores_totp(self, auth_user_id):
        if self.falla:
            raise ErrorFactoresMfa("el proveedor no responde")
        return []

    async def eliminar_factor(self, auth_user_id, factor_id):
        if self.falla:
            raise ErrorFactoresMfa("el proveedor no responde")
        return False


class ServicioAdmin:
    nombre = "admin-backend"
    FALLAS = ("base", "proveedor_de_auth", "auth_admin")

    def __init__(self) -> None:
        pool = PoolAdmin()
        pool.conn = _ConnAdmin()
        self.pool = pool
        self.pool_readonly = PoolAdmin()
        self.pool_readonly.conn = _ConnAdmin()
        self.auth_admin = _AuthAdminDeFactores()
        self.app, self.supabase, _ = app_admin(pool=pool, pool_readonly=self.pool_readonly, auth_admin=self.auth_admin)
        self.supabase.responder("POST", "/auth/v1/token", 200, sesion_json_admin())
        self.negocio = "A"

    def llamadas(self, entrada: dict) -> list[Llamada]:
        return [
            Llamada("anonimo", "anonimo"),
            Llamada("staff_de_un_negocio", "staff"),
            Llamada("owner_de_un_negocio", "owner"),
            Llamada("admin_sin_segundo_factor", "admin_aal1"),
            Llamada("admin_con_segundo_factor", "admin_aal2"),
        ]

    @contextmanager
    def base_que_rechaza_datos(self):
        self.pool.conn.rechaza_datos = self.pool_readonly.conn.rechaza_datos = True
        try:
            yield
        finally:
            self.pool.conn.rechaza_datos = self.pool_readonly.conn.rechaza_datos = False

    def valores_base(self) -> dict[str, str]:
        return {}

    @contextmanager
    def con_falla(self, tipo: str):
        """Mientras dura el bloque, la dependencia `tipo` falla."""
        if tipo == "base":
            self.pool.conn.falla = self.pool_readonly.conn.falla = OSError("conexión cortada")
        elif tipo == "proveedor_de_auth":
            self.supabase.fallar_red("POST", "/auth/v1/token")
            self.supabase.fallar_red("POST", "/auth/v1/factors")
            self.supabase.fallar_red("POST", "/auth/v1/verify")
            self.supabase.fallar_red("POST", "/auth/v1/logout")
        elif tipo == "auth_admin":
            self.auth_admin.falla = True
        try:
            yield
        finally:
            self.pool.conn.falla = self.pool_readonly.conn.falla = None
            self.auth_admin.falla = False
            self.supabase.responder("POST", "/auth/v1/token", 200, sesion_json_admin())
            for ruta in ("/auth/v1/factors", "/auth/v1/verify", "/auth/v1/logout"):
                self.supabase.rutas.pop(("POST", ruta), None)

    async def cabeceras_de(self, llamada: Llamada, entrada: dict) -> dict:
        # Una IP distinta por pedido: los topes de intentos por IP no deben mezclar un caso con el otro.
        cabeceras = {"Origin": ORIGEN_ADMIN, "CF-Connecting-IP": f"198.51.100.{secrets.randbelow(250) + 1}"}
        self.pool.conn.es_admin = True
        if llamada.rol == "anonimo":
            return cabeceras
        credenciales = {
            "staff": {"is_platform_admin": False, "tenant_id": uuid.uuid4(), "aal": "aal1"},
            "owner": {"is_platform_admin": False, "tenant_id": uuid.uuid4(), "is_owner": True, "aal": "aal2"},
            "admin_aal1": {"aal": "aal1"},
            "admin_aal2": {"aal": "aal2"},
        }[llamada.rol]
        jwt = token_admin(user_id=uuid.uuid4(), **credenciales)
        cabeceras["Authorization"] = f"Bearer {jwt}"
        return cabeceras

    async def llamar(
        self,
        llamada: Llamada,
        clave: str,
        entrada: dict,
        valores: dict[str, str] | None = None,
        *,
        cabeceras: dict | None = None,
        pedido: dict | None = None,
    ) -> httpx.Response:
        cabeceras = cabeceras or await self.cabeceras_de(llamada, entrada)
        pedido = pedido or pedido_de(self.app, clave, valores or {}, entrada.get("cuerpo"))
        return await http_admin(self.app).request(
            clave.split(" ", 1)[0],
            pedido["url"],
            params=pedido["params"],
            json=pedido.get("json"),
            content=pedido.get("contenido"),
            headers={**cabeceras, **({"Content-Type": "application/json"} if pedido.get("contenido") else {})},
        )


CABECERA_SECRETO = "X-Telegram-Bot-Api-Secret-Token"  # noqa: S105 - nombre de una cabecera HTTP, no un secreto
CLAVE_DEL_WEBHOOK = "clave-" + uuid.uuid4().hex


class _PoolBot(PoolBot):
    """Pool del bot: la base se cae (resolver el negocio y abrir una conexión levantan `falla`)."""

    def __init__(self, tenant_id, secret_json) -> None:
        super().__init__(tenant_id, secret_json)
        self.falla: BaseException | None = None

    def acquire(self):
        if self.falla is not None:
            raise self.falla
        return super().acquire()

    async def fetchrow(self, sql: str, *args):
        if self.falla is not None:
            raise self.falla
        return await super().fetchrow(sql, *args)


class ServicioBot:
    nombre = "bot"
    FALLAS = ("base", "pool")

    def __init__(self) -> None:
        self.token = f"{secrets.randbelow(10**9)}:{secrets.token_urlsafe(24)}"
        self.secreto = secrets.token_urlsafe(48)
        self.pool = _PoolBot(uuid.uuid4(), json.dumps({"bot_token": self.token, "webhook_secret": self.secreto}))
        cliente = httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": True})))
        self.app = crear_app_bot(pool=self.pool, cliente_http=cliente, config_origen=ConfigOrigen.desactivada())
        self.negocio = "A"

    def llamadas(self, entrada: dict) -> list[Llamada]:
        return [
            Llamada("sin_secreto", "anonimo"),
            Llamada("secreto_incorrecto", "anonimo"),
            Llamada("secreto_correcto", "con_secreto"),
        ]

    @contextmanager
    def base_que_rechaza_datos(self):
        yield  # el doble del bot no devuelve filas sueltas: no hay un dato que la base pueda rechazar

    def valores_base(self) -> dict[str, str]:
        return {"webhook_key": CLAVE_DEL_WEBHOOK}

    @contextmanager
    def con_falla(self, tipo: str):
        """Mientras dura el bloque, la dependencia `tipo` falla."""
        self.pool.falla = OSError("conexión cortada") if tipo == "base" else TimeoutError("sin conexiones")
        try:
            yield
        finally:
            self.pool.falla = None

    def casos_extra(self, clave: str) -> list[tuple[str, dict]]:
        """Lo que el esquema de la ruta no expresa: el cuerpo del update es libre y la clave, cualquier texto."""
        cuerpos = {
            "cuerpo_vacio": b"",
            "cuerpo_que_no_es_json": b"no es json {",
            "cuerpo_nulo": b"null",
            "cuerpo_lista": b"[]",
            "cuerpo_con_tipos_cambiados": json.dumps({"update_id": "x", "message": 5}).encode(),
            "cuerpo_anidado_hasta_desbordar": b"[" * 100_000 + b"]" * 100_000,
            "cuerpo_con_texto_enorme": json.dumps(update_telegram(texto="x" * 5000)).encode(),
            "cuerpo_con_bytes_invalidos": b"\xff\xfe\x00",
        }
        base = {"url": f"/api/bot/telegram/{CLAVE_DEL_WEBHOOK}", "params": None, "json": None}
        casos = [(nombre, {**base, "contenido": c}) for nombre, c in cuerpos.items()]
        for claves in ("%00", "x" * 500, "../../etc/passwd", "ÑANDÚ", "a b", "1; drop table tenants"):
            casos.append((f"clave_{claves[:12]}", {**base, "url": f"/api/bot/telegram/{claves}", "contenido": b"{}"}))
        return casos

    async def cabeceras_de(self, llamada: Llamada, entrada: dict) -> dict:
        if llamada.quien == "secreto_incorrecto":
            return {CABECERA_SECRETO: secrets.token_urlsafe(48)}
        if llamada.rol == "con_secreto":
            return {CABECERA_SECRETO: self.secreto}
        return {}

    async def llamar(
        self,
        llamada: Llamada,
        clave: str,
        entrada: dict,
        valores: dict[str, str] | None = None,
        *,
        cabeceras: dict | None = None,
        pedido: dict | None = None,
    ) -> httpx.Response:
        cabeceras = cabeceras if cabeceras is not None else await self.cabeceras_de(llamada, entrada)
        pedido = pedido or pedido_de(
            self.app, clave, {"webhook_key": CLAVE_DEL_WEBHOOK, **(valores or {})}, update_telegram()
        )
        transporte = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transporte, base_url="http://bot") as cliente:
            return await cliente.request(
                clave.split(" ", 1)[0],
                pedido["url"],
                params=pedido["params"],
                json=pedido.get("json") if pedido.get("contenido") is None else None,
                content=pedido.get("contenido"),
                headers={**cabeceras, **({"Content-Type": "application/json"} if pedido.get("contenido") else {})},
            )


SERVICIOS: dict[str, Callable[[], Any]] = {
    "web-backend": ServicioWeb,
    "dashboard-backend": ServicioPanel,
    "admin-backend": ServicioAdmin,
    "bot": ServicioBot,
}
_EN_USO: dict[str, Any] = {}


def _servicio(nombre: str, negocio: str = "A") -> Any:
    """La app de prueba del servicio (una por corrida: armarla es lo más caro) puesta del lado del negocio."""
    if nombre not in _EN_USO:
        _EN_USO[nombre] = SERVICIOS[nombre]()
    _EN_USO[nombre].negocio = negocio
    return _EN_USO[nombre]


def _permitido(llamada: Llamada, entrada: dict, servicio: str) -> bool:
    acceso = entrada["acceso"]
    if llamada.rol == "cliente_web" and llamada.sin_el_permiso:
        # La sesión de otro negocio no vale en este: solo pasa lo público.
        return "anonimo" in acceso
    if llamada.rol == "staff" and llamada.sin_el_permiso:
        return "staff" in acceso and not entrada.get("permiso")
    if llamada.rol == "cliente_web" and servicio == "dashboard-backend":
        # Un cliente web no tiene sesión del panel, de ningún negocio.
        return "anonimo" in acceso
    return llamada.rol in acceso


CASOS = [
    pytest.param(servicio, clave, negocio, id=f"{servicio}-{negocio}-{clave}")
    for servicio, endpoints in sorted(
        (nombre, cargar_matriz()["servicios"][nombre]["endpoints"]) for nombre in SERVICIOS
    )
    for clave in sorted(endpoints)
    for negocio in NEGOCIOS
]


# --- La matriz coincide con las rutas ---------------------------------------------------------------------------------


@pytest.mark.parametrize("servicio", sorted(SERVICIOS))
def test_cada_ruta_esta_en_la_matriz_y_cada_entrada_es_una_ruta(servicio):
    app = _servicio(servicio).app
    sin_matriz, sin_ruta = diferencias(servicio, app)
    assert not sin_matriz, f"{servicio}: rutas sin declarar en contratos/autorizacion.json: {sin_matriz}"
    assert not sin_ruta, f"{servicio}: entradas de la matriz sin ruta: {sin_ruta}"


def test_una_ruta_nueva_que_no_esta_en_la_matriz_se_detecta():
    app = ServicioWeb().app  # una app sin esquema armado todavía: no se le puede agregar una ruta después
    assert isinstance(app, FastAPI)

    @app.get("/ruta-nueva-sin-declarar")
    async def nueva():
        return {}

    sin_matriz, sin_ruta = diferencias("web-backend", app)
    assert sin_matriz == ["GET /ruta-nueva-sin-declarar"]
    assert sin_ruta == []


def test_la_matriz_esta_bien_formada():
    matriz = cargar_matriz()
    assert set(matriz["servicios"]) >= set(SERVICIOS)
    for servicio, datos in matriz["servicios"].items():
        for clave, entrada in datos["endpoints"].items():
            donde = f"{servicio}: {clave}"
            metodo, _, ruta = clave.partition(" ")
            assert metodo in {"GET", "POST", "PUT", "PATCH", "DELETE"} and ruta.startswith("/"), donde
            assert entrada["acceso"] and set(entrada["acceso"]) <= set(ROLES), donde
            assert set(entrada) <= {
                "acceso",
                "permiso",
                "nota",
                "cuerpo",
                "credencial_en_el_cuerpo",
                "limites_no_aplican",
                "dependencias",
            }, donde
            if "permiso" in entrada:
                assert permisos_de(entrada) and set(permisos_de(entrada)) <= set(PERMISOS), donde
                assert "staff" in entrada["acceso"] and "anonimo" not in entrada["acceso"], donde
            if "staff" in entrada["acceso"]:
                assert "owner" in entrada["acceso"], f"{donde}: el owner tiene todos los permisos"
    assert json.loads(json.dumps(matriz)) == matriz


# --- La matriz se cumple ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("servicio", "clave", "negocio"), CASOS)
async def test_lo_no_permitido_da_401_403_o_404_sin_datos_y_lo_permitido_no_se_rechaza(servicio, clave, negocio):
    fabrica = _servicio(servicio, negocio)
    entrada = endpoints_de_la_matriz(servicio)[clave]
    fallas = []
    for llamada in fabrica.llamadas(entrada):
        respuesta = await fabrica.llamar(llamada, clave, entrada)
        if _permitido(llamada, entrada, servicio):
            # Con la credencial en el cuerpo (código, contraseña, token) un 401 es la credencial de prueba rechazada.
            if respuesta.status_code in ((403,) if entrada.get("credencial_en_el_cuerpo") else (401, 403)):
                fallas.append(f"{llamada.quien}: debía poder y dio {respuesta.status_code}")
            continue
        if respuesta.status_code not in CODIGOS_DE_RECHAZO:
            fallas.append(f"{llamada.quien}: no debía poder y dio {respuesta.status_code}")
        elif not sin_datos(respuesta):
            fallas.append(f"{llamada.quien}: el rechazo trae datos: {respuesta.text[:200]}")
    assert not fallas, f"{servicio} {clave} (negocio {negocio}): " + "; ".join(fallas)


def test_la_matriz_declara_los_endpoints_de_los_dos_servicios():
    assert len(endpoints_de_la_matriz("web-backend")) == len(endpoints_de(_servicio("web-backend").app))
    assert len(endpoints_de_la_matriz("dashboard-backend")) == len(endpoints_de(_servicio("dashboard-backend").app))


# --- Entradas inválidas en la ruta: un error de dominio, nunca un 500 ---------------------------------------------

IDS_INVALIDOS = ("no-es-un-id", "0" * 500, "%00", "1; drop table turnos", "00000000-0000-0000-0000-00000000000g")
CON_ID_EN_LA_RUTA = [
    pytest.param(servicio, clave, id=f"{servicio}-{clave}")
    for servicio in sorted(SERVICIOS)
    for clave in sorted(endpoints_de_la_matriz(servicio))
    if re.search(r"\{(?!slug\})[^}]+\}", clave)
]


@pytest.mark.parametrize(("servicio", "clave"), CON_ID_EN_LA_RUTA)
async def test_un_id_invalido_en_la_ruta_no_termina_en_500(servicio, clave):
    fabrica = _servicio(servicio)
    entrada = endpoints_de_la_matriz(servicio)[clave]
    quien = next(c for c in fabrica.llamadas(entrada) if c.quien == _principal(servicio, entrada).quien)
    nombres = re.findall(r"\{(?!slug\})([^}]+)\}", clave)
    fallas = []
    for invalido in IDS_INVALIDOS:
        respuesta = await fabrica.llamar(quien, clave, entrada, valores=dict.fromkeys(nombres, invalido))
        if respuesta.status_code >= 500:
            fallas.append(f"{invalido[:20]!r}: {respuesta.status_code}")
    assert not fallas, f"{servicio} {clave}: " + "; ".join(fallas)


# --- Casos límite, duplicados, concurrencia y fallas de dependencia sobre cada endpoint ----------------------------

TODOS = [
    pytest.param(servicio, clave, id=f"{servicio}-{clave}")
    for servicio in sorted(SERVICIOS)
    for clave in sorted(endpoints_de_la_matriz(servicio))
]
SLUGS_LIMITE = ("", "x" * 500, "%00", "../../etc/passwd", "ÑANDÚ", "a b", "-", "1; drop table tenants")


def _principal(servicio: str, entrada: dict) -> Llamada:
    """Quien llama con todo en regla: el owner en el panel, el admin con segundo factor en el admin, el secreto
    correcto en el bot; en la web el anónimo si es público, si no el cliente."""
    if servicio == "dashboard-backend":
        return Llamada("owner", "owner")
    if servicio == "admin-backend":
        return Llamada("admin_con_segundo_factor", "admin_aal2")
    if servicio == "bot":
        return Llamada("secreto_correcto", "con_secreto")
    if "anonimo" in entrada["acceso"]:
        return Llamada("anonimo", "anonimo")
    return Llamada("cliente_del_negocio", "cliente_web")


def test_cada_endpoint_declara_si_los_casos_limite_no_le_aplican():
    for servicio in sorted(SERVICIOS):
        app = _servicio(servicio).app
        for clave, entrada in endpoints_de_la_matriz(servicio).items():
            if recibe_entradas(app, clave):
                assert "limites_no_aplican" not in entrada, f"{servicio}: {clave} recibe entradas y se prueba"
            else:
                assert entrada.get("limites_no_aplican"), f"{servicio}: {clave} no recibe entradas: declarar el motivo"


@pytest.mark.parametrize(("servicio", "clave"), TODOS)
async def test_entrada_rota_o_en_el_borde_da_error_de_dominio_nunca_500(servicio, clave):
    fabrica = _servicio(servicio)
    entrada = endpoints_de_la_matriz(servicio)[clave]
    if "limites_no_aplican" in entrada:
        pytest.skip(entrada["limites_no_aplican"])
    quien = _principal(servicio, entrada)
    cabeceras = await fabrica.cabeceras_de(quien, entrada)
    with fabrica.base_que_rechaza_datos():
        fallas = await _recorrer_casos_limite(fabrica, servicio, clave, entrada, quien, cabeceras)
    assert not fallas, f"{servicio} {clave}: " + "; ".join(fallas)


async def _recorrer_casos_limite(fabrica, servicio, clave, entrada, quien, cabeceras) -> list[str]:
    casos = casos_limite(fabrica.app, clave, fabrica.valores_base(), entrada.get("cuerpo"))
    fallas: list[str] = []
    for nombre, pedido in casos:
        respuesta = await fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras, pedido=pedido)
        if not es_error_de_dominio(respuesta):
            fallas.append(f"{nombre}: {respuesta.status_code} {respuesta.text[:120]}")
    if servicio == "web-backend":
        for slug in SLUGS_LIMITE:
            pedido = pedido_de(fabrica.app, clave, {"slug": slug}, entrada.get("cuerpo"))
            respuesta = await fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras, pedido=pedido)
            if not es_error_de_dominio(respuesta):
                fallas.append(f"slug {slug[:20]!r}: {respuesta.status_code} {respuesta.text[:120]}")
    for nombre, pedido in getattr(fabrica, "casos_extra", lambda _clave: [])(clave):
        respuesta = await fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras, pedido=pedido)
        if not es_error_de_dominio(respuesta):
            fallas.append(f"{nombre}: {respuesta.status_code} {respuesta.text[:120]}")
    # El mismo pedido tres veces a la vez: tampoco hay 500 por repetirlo o por correr juntos.
    if casos:
        pedido = casos[0][1]
        repetidas = await asyncio.gather(
            *[fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras, pedido=pedido) for _ in range(3)]
        )
        fallas += [f"repetido: {r.status_code}" for r in repetidas if not es_error_de_dominio(r)]
    return fallas


@pytest.mark.parametrize(("servicio", "clave"), TODOS)
async def test_la_falla_de_una_dependencia_da_error_de_dominio_nunca_500(servicio, clave):
    fabrica = _servicio(servicio)
    entrada = endpoints_de_la_matriz(servicio)[clave]
    quien = _principal(servicio, entrada)
    fallas = []
    for tipo in fabrica.FALLAS:
        if tipo not in ("base", "pool") and tipo not in entrada.get("dependencias", ()):
            continue  # la dependencia no interviene en este endpoint
        cabeceras = await fabrica.cabeceras_de(quien, entrada)  # la sesión se arma con todo andando
        with fabrica.con_falla(tipo):
            respuesta = await fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras)
        if clave == "GET /health":
            # El chequeo de salud no es un endpoint de dominio: con la base caída dice 503 y nada más.
            esperado = 503 if tipo in ("base", "pool") else 200
            if respuesta.status_code != esperado or "conexión" in respuesta.text:
                fallas.append(f"{tipo}: {respuesta.status_code} {respuesta.text[:120]}")
        elif not es_error_de_dominio(respuesta):
            fallas.append(f"{tipo}: {respuesta.status_code} {respuesta.text[:120]}")
        elif any(detalle in respuesta.text for detalle in ("conexión cortada", "sin conexiones", "sin red")):
            fallas.append(f"{tipo}: la respuesta trae el detalle interno")
    assert not fallas, f"{servicio} {clave}: " + "; ".join(fallas)


async def test_un_codigo_pedido_dos_veces_y_a_la_vez_nunca_da_500():
    fabrica = _servicio("web-backend")
    pedido = {
        "url": "/negocios/sol/codigos",
        "params": None,
        "json": {"email": "repetido@ejemplo.test", "turnstile_token": "captcha"},
    }
    cabeceras = {"Origin": ORIGEN_WEB, "CF-Connecting-IP": "198.51.100.77"}
    quien = Llamada("anonimo", "anonimo")
    clave = "POST /negocios/{slug}/codigos"
    entrada = endpoints_de_la_matriz("web-backend")[clave]
    respuestas = await asyncio.gather(
        *[fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras, pedido=pedido) for _ in range(8)]
    )
    assert all(es_error_de_dominio(r) for r in respuestas), [r.status_code for r in respuestas]
    assert {r.status_code for r in respuestas} <= {202, 429}


async def test_cerrar_la_sesion_dos_veces_la_segunda_es_un_401_de_dominio():
    fabrica = _servicio("web-backend")
    clave = "POST /negocios/{slug}/sesion/cerrar"
    entrada = endpoints_de_la_matriz("web-backend")[clave]
    quien = Llamada("cliente_del_negocio", "cliente_web")
    cabeceras = await fabrica.cabeceras_de(quien, entrada)
    primera = await fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras)
    segunda = await fabrica.llamar(quien, clave, entrada, cabeceras=cabeceras)
    assert primera.status_code == 200
    assert segunda.status_code == 401 and segunda.json()["detail"]["codigo"] == "sesion_invalida"
