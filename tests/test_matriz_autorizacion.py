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

import json
import re
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from http.cookies import SimpleCookie
from typing import Any

import httpx
import pytest
from dashboard_backend.tests.soporte import ORIGEN as ORIGEN_PANEL
from dashboard_backend.tests.soporte import ConnFalsa as ConnPanel
from dashboard_backend.tests.soporte import PoolFalso, config_prueba, sesion_json
from dashboard_backend.tests.soporte import app_de_prueba as app_panel
from dashboard_backend.tests.soporte import http as http_panel
from dashboard_backend.tests.soporte import token as token_panel
from fastapi import FastAPI
from platform_auth import Permiso
from soporte_matriz_autorizacion import (
    CODIGOS_DE_RECHAZO,
    ROLES,
    cargar_matriz,
    diferencias,
    endpoints_de,
    endpoints_de_la_matriz,
    pedido_de,
    sin_datos,
)
from turnos_almacenamiento import ClienteAlmacenamiento
from turnos_proteccion_login import ConfigIp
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

    async def fetchrow(self, sql, *args):
        if "u.is_owner, u.is_active" in sql and "exists" in sql:
            clave = getattr(args[2], "value", args[2]) if len(args) > 2 else None
            return {
                "is_owner": self.estado_tenant["is_owner"],
                "is_active": True,
                "tiene": clave in self.permisos,
            }
        return await super().fetchrow(sql, *args)


class _AdminFalso:
    async def invitar_por_email(self, email, nombre=None):
        return uuid.uuid4()


def _almacenamiento() -> ClienteAlmacenamiento:
    def _atender(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    return ClienteAlmacenamiento(
        "https://proy.supabase.co",
        "clave-" + secrets.token_hex(8),
        http=httpx.AsyncClient(transport=httpx.MockTransport(_atender)),
    )


class ServicioPanel:
    nombre = "dashboard-backend"

    def __init__(self) -> None:
        pool = PoolFalso()
        pool.conn = _ConnPanelConPermisos()
        self.app, supabase, self.pool = app_panel(
            pool=pool,
            almacenamiento=_almacenamiento(),
            config=config_prueba(config_ip=ConfigIp(header=ENCABEZADO_IP)),
        )
        supabase.responder("POST", "/auth/v1/token", 200, sesion_json())
        self.app.state.cliente_admin = _AdminFalso()
        self.tenant = uuid.uuid4()
        self.negocio = "A"

    def llamadas(self, entrada: dict) -> list[Llamada]:
        permiso = entrada.get("permiso")
        llamadas = [
            Llamada("anonimo", "anonimo"),
            Llamada("cliente_web_de_a", "cliente_web"),
            Llamada("cliente_web_de_b", "cliente_web"),
            Llamada("staff_sin_permisos", "staff", sin_el_permiso=True),
            Llamada("staff_con_el_permiso", "staff"),
            Llamada("owner", "owner"),
        ]
        if permiso:
            llamadas.append(Llamada("staff_con_todos_menos_ese", "staff", sin_el_permiso=True))
        return llamadas

    async def llamar(
        self, llamada: Llamada, clave: str, entrada: dict, valores: dict[str, str] | None = None
    ) -> httpx.Response:
        permiso = entrada.get("permiso")
        # Una IP distinta por pedido: los topes de intentos por IP no deben mezclar un caso con el otro.
        cabeceras = {"Origin": ORIGEN_PANEL, ENCABEZADO_IP: f"198.51.100.{secrets.randbelow(250) + 1}"}
        es_owner = llamada.rol == "owner"
        if llamada.quien == "staff_con_todos_menos_ese":
            permisos = frozenset(PERMISOS) - {permiso}
        elif llamada.rol == "staff" and not llamada.sin_el_permiso:
            permisos = frozenset({permiso} if permiso else ())
        else:
            permisos = frozenset()
        self.pool.conn.permisos = permisos
        self.pool.conn.estado_tenant = {"status": "active", "is_owner": es_owner, "is_active": True}
        if llamada.rol in ("staff", "owner"):
            jwt = token_panel(
                user_id=uuid.uuid4(), tenant_id=self.tenant, is_owner=es_owner, aal="aal2" if es_owner else "aal1"
            )
            cabeceras["Cookie"] = f"dash_acceso={jwt}; dash_refresco=refresco-{secrets.token_hex(4)}"
        elif llamada.rol == "cliente_web":
            tenant_cliente = TENANT_A if llamada.quien.endswith("_a") else TENANT_B
            cabeceras["Cookie"] = f"{cookie_sesion.nombre(tenant_cliente)}={secrets.token_hex(16)}"
        pedido = pedido_de(self.app, clave, valores or {}, entrada.get("cuerpo"))
        return await http_panel(self.app).request(
            clave.split(" ", 1)[0],
            pedido["url"],
            params=pedido["params"],
            json=pedido["json"],
            headers=cabeceras,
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

    async def llamar(
        self, llamada: Llamada, clave: str, entrada: dict, valores: dict[str, str] | None = None
    ) -> httpx.Response:
        cabeceras = {"Origin": ORIGEN_WEB, "CF-Connecting-IP": "198.51.100.9"}
        if llamada.rol in ("staff", "owner"):
            # Credenciales del panel: el servicio público no las conoce.
            cabeceras["Cookie"] = "dash_acceso=" + token_panel(user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
            cabeceras["Authorization"] = "Bearer " + token_panel(user_id=uuid.uuid4(), tenant_id=uuid.uuid4())
        elif llamada.rol == "cliente_web":
            propio = self.negocio if llamada.quien == "cliente_del_negocio" else ("B" if self.negocio == "A" else "A")
            cabeceras["Cookie"] = await self._abrir_sesion(propio)
        pedido = pedido_de(
            self.app, clave, {"slug": self._slug(self.negocio), **(valores or {})}, entrada.get("cuerpo")
        )
        return await http_web(self.app).request(
            clave.split(" ", 1)[0],
            pedido["url"],
            params=pedido["params"],
            json=pedido["json"],
            headers=cabeceras,
        )


SERVICIOS: dict[str, Callable[[], Any]] = {
    "web-backend": ServicioWeb,
    "dashboard-backend": ServicioPanel,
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
            assert set(entrada) <= {"acceso", "permiso", "nota", "cuerpo", "credencial_en_el_cuerpo"}, donde
            if "permiso" in entrada:
                assert entrada["permiso"] in PERMISOS, donde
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
    propio = "cliente_del_negocio" if servicio == "web-backend" else "owner"
    quien = next(c for c in fabrica.llamadas(entrada) if c.quien == propio)
    nombres = re.findall(r"\{(?!slug\})([^}]+)\}", clave)
    fallas = []
    for invalido in IDS_INVALIDOS:
        respuesta = await fabrica.llamar(quien, clave, entrada, valores=dict.fromkeys(nombres, invalido))
        if respuesta.status_code >= 500:
            fallas.append(f"{invalido[:20]!r}: {respuesta.status_code}")
    assert not fallas, f"{servicio} {clave}: " + "; ".join(fallas)
