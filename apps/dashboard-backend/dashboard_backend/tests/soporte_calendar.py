"""Soporte de los tests de la conexión de Google Calendar: conexión falsa que habla el SQL de `conexion_calendar` y un
Google simulado con transporte HTTP mockeado (`httpx.MockTransport`): ningún test sale a la red.

Nada de credenciales reales: el proyecto Google de prueba se genera al azar en cada corrida.
"""

import json
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

import httpx
from platform_auth import VerificadorJWT
from platform_calendar import ConfigGoogle, crear_calendario
from platform_secrets import crear_almacen

from dashboard_backend import conexion_calendar as rc
from dashboard_backend.app import crear_app
from dashboard_backend.tests.soporte import AUD, SECRETO, ConnFalsa, PoolFalso, SupabaseSimulado, config_prueba

REDIRECT_URI = "https://api.ejemplo.test/calendar/callback"


def config_google() -> ConfigGoogle:
    return ConfigGoogle(
        client_id="cliente-" + secrets.token_hex(6),
        client_secret=secrets.token_urlsafe(24),
        redirect_uri=REDIRECT_URI,
        state_secret=secrets.token_bytes(32),
    )


class GoogleSimulado:
    """Endpoint de tokens de Google simulado: registra los pedidos y responde lo configurado."""

    def __init__(self, *, estado: int = 200, cuerpo: dict | None = None, red: bool = False):
        self.config = config_google()
        self.refresh_token = "refresco-" + secrets.token_urlsafe(16)
        self.estado = estado
        self.cuerpo = cuerpo
        self.red = red
        self.pedidos: list[httpx.Request] = []

    @property
    def revocaciones(self) -> list[httpx.Request]:
        return [p for p in self.pedidos if str(p.url) == "https://oauth2.googleapis.com/revoke"]

    def _atender(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        if self.red:
            raise httpx.ConnectError("sin red", request=request)
        cuerpo = self.cuerpo
        if cuerpo is None:
            cuerpo = {"access_token": "acceso-" + secrets.token_urlsafe(12), "refresh_token": self.refresh_token}
        return httpx.Response(self.estado, json=cuerpo)

    def servicio(self, conn, reloj=time.time, cache_tokens=None):
        http = httpx.AsyncClient(transport=httpx.MockTransport(self._atender))
        return crear_calendario(self.config, crear_almacen(conn), http, reloj, cache_tokens)

    def fabrica(self, cache_tokens=None):
        """`cache_tokens`: dict compartido entre los servicios que arma (como la caché de proceso del proveedor)."""

        @asynccontextmanager
        async def _fabrica(conn):
            yield self.servicio(conn, cache_tokens=cache_tokens)

        return _fabrica

    def state_de(self, tenant_id, professional_id, usuario_id, *, antes_seg: float = 0.0) -> str:
        """Un `state` firmado con la clave de este Google de prueba, atado a `usuario_id` (la sesión que inicia la
        conexión). `antes_seg` > 0 lo emite en el pasado."""
        servicio = self.servicio(None, reloj=lambda: time.time() - antes_seg)
        url = servicio.url_autorizacion(tenant_id, professional_id, usuario_id)
        return httpx.URL(url).params["state"]


class ConnCalendar(ConnFalsa):
    """Responde el SQL de `conexion_calendar` con estado en memoria; registra la auditoría de las funciones SQL."""

    def __init__(self):
        super().__init__()
        # professional_id -> {"tenant_id", "is_active", "vinculado_a": auth_user_id | None}
        self.profesionales: dict[uuid.UUID, dict] = {}
        self.integraciones: dict[uuid.UUID, dict] = {}  # professional_id -> {"id", "config", "secret"}
        self.autoras: dict = {}  # professional_id -> cuenta que hizo la conexión
        self.retiros: dict = {}  # (tenant_id, professional_id) -> fila de `calendar_retiros`
        self.auditoria: list[tuple[str, uuid.UUID]] = []
        self.nonces_consumidos: set[str] = set()  # lo que hace `consume_oauth_state_nonce` en la base
        self.sin_ver_turnos = False  # a la sesión le quitaron `view_bookings` (al owner no le importa)

    def agregar_profesional(self, tenant_id, *, activo=True, vinculado_a=None) -> uuid.UUID:
        i = uuid.uuid4()
        self.profesionales[i] = {"tenant_id": tenant_id, "is_active": activo, "vinculado_a": vinculado_a}
        return i

    def conectar(self, professional_id, refresh_token: str | None = None, cuenta_google: str | None = None) -> None:
        """Deja al profesional conectado; con `refresh_token`, la integración trae credenciales legibles."""
        secreto = None if refresh_token is None else json.dumps({"refresh_token": refresh_token})
        config = {} if cuenta_google is None else {"cuenta_google": cuenta_google}
        self.integraciones[professional_id] = {"id": uuid.uuid4(), "config": config, "secret": secreto}

    def _actor(self) -> str | None:
        """`app.current_actor_id` de la última transacción que lo fijó."""
        for sql, args in reversed(self.ejecutado):
            if "set_config('app.current_actor_id'" in sql:
                return str(args[-1])
        return None

    def _negocio(self) -> str | None:
        """`app.current_tenant_id` de la última transacción que lo fijó."""
        for sql, args in reversed(self.ejecutado):
            if "set_config('app.current_tenant_id'" in sql:
                return str(args[0])
        return None

    def _cuentas_google_del_negocio(self) -> dict:
        """professional_id -> cuenta de Google, de las conexiones del negocio de la transacción."""
        return {
            i: integracion["config"].get("cuenta_google")
            for i, integracion in self.integraciones.items()
            if str(self.profesionales.get(i, {}).get("tenant_id")) == self._negocio()
        }

    def sentencias_de_escritura_directa(self) -> list[str]:
        """INSERT/UPDATE/DELETE sobre `tenant_integrations` (no debería haber: se escribe solo por funciones SQL)."""
        return [
            s
            for s in self.sentencias()
            if "tenant_integrations" in s.lower() and s.lstrip().lower().startswith(("insert", "update", "delete"))
        ]

    async def fetchrow(self, sql, *args):
        if "tenant_user_permissions" in sql and "view_bookings" in args:
            self.ejecutado.append((sql, args))
            return {**self.estado_staff, "tiene": not self.sin_ver_turnos}
        if sql == rc.SQL_PROFESIONAL:
            self.ejecutado.append((sql, args))
            tenant_id, professional_id, auth_user_id = args
            p = self.profesionales.get(professional_id)
            if p is None or p["tenant_id"] != tenant_id:
                return None
            return {
                "id": professional_id,
                "is_active": p["is_active"],
                "es_el_propio": p["vinculado_a"] is not None and p["vinculado_a"] == auth_user_id,
            }
        if sql == rc.SQL_INTEGRACION:
            self.ejecutado.append((sql, args))
            integracion = self.integraciones.get(args[1])
            if integracion is None:
                return None
            return {"created_at": datetime(2030, 1, 1, tzinfo=timezone.utc)}  # noqa: UP017
        if sql == rc.SQL_CUENTAS_DE_LA_CONEXION:
            self.ejecutado.append((sql, args))
            p = self.profesionales.get(args[0])
            if p is None:
                return None
            return {"autora": self.autoras.get(args[0]), "vinculada": p["vinculado_a"]}
        if sql == rc.SQL_RETIRO:
            self.ejecutado.append((sql, args))
            return self.retiros.get((args[0], args[1]))
        return await super().fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        if sql == rc.SQL_CUENTA_USA_CALENDAR:
            # La función de la base mira todas las fichas de la cuenta del actor, en cualquier estado.
            self.ejecutado.append((sql, args))
            return any(
                self._actor() in (str(p["vinculado_a"]), str(self.autoras.get(i))) and i in self.integraciones
                for i, p in self.profesionales.items()
            )
        if sql == rc.SQL_CUENTA_GOOGLE_DE_LA_CONEXION:
            self.ejecutado.append((sql, args))
            return self._cuentas_google_del_negocio().get(args[0])
        if sql == rc.SQL_CUENTA_GOOGLE_EN_USO:
            self.ejecutado.append((sql, args))
            # La función de la base mira las conexiones de todos los negocios.
            return any(i["config"].get("cuenta_google") == args[0] for i in self.integraciones.values())
        if sql == rc.SQL_CONSUMIR_NONCE:
            self.ejecutado.append((sql, args))
            nonce, expira = args
            if nonce in self.nonces_consumidos or expira.timestamp() < time.time():
                return False
            self.nonces_consumidos.add(nonce)
            return True
        if "store_professional_integration" in sql:
            self.ejecutado.append((sql, args))
            _tipo, professional_id, config, secret = args
            integracion = self.integraciones.setdefault(professional_id, {"id": uuid.uuid4()})
            integracion.update(config=json.loads(config), secret=secret)
            self.auditoria.append(("connect_google_calendar", professional_id))
            return integracion["id"]
        if "get_integration_secret" in sql:
            self.ejecutado.append((sql, args))
            for integracion in self.integraciones.values():
                if integracion["id"] == args[0]:
                    return integracion["secret"]
            return None
        if "find_integration" in sql:
            self.ejecutado.append((sql, args))
            integracion = self.integraciones.get(args[1])
            return None if integracion is None else integracion["id"]
        if "delete_professional_integration" in sql:
            self.ejecutado.append((sql, args))
            existia = self.integraciones.pop(args[0], None) is not None
            if existia:
                self.auditoria.append(("disconnect_google_calendar", args[0]))
            return existia
        return await super().fetchval(sql, *args)


def app_calendar(*, google: GoogleSimulado | None = None, usar_fabrica_por_defecto=False, pool=None, fabrica=None):
    """App con el pool falso (o el real). Devuelve `(app, conn, google)`.

    Con `usar_fabrica_por_defecto` la app lee el proyecto Google del entorno (para probar el 503 sin configurar).
    """
    conn = None
    if pool is None:
        conn = ConnCalendar()
        pool = PoolFalso()
        pool.conn = conn
    google = google or GoogleSimulado()
    app = crear_app(
        config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=pool,
        cliente_auth=SupabaseSimulado().cliente(),
        fabrica_calendario=None if usar_fabrica_por_defecto else (fabrica or google.fabrica()),
        configurar_observabilidad=False,
    )
    return app, conn, google
