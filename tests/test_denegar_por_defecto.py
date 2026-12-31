"""Denegar por defecto: una ruta que alguien agrega sin declarar su autenticación nunca queda abierta a un anónimo.

Para cada backend (panel, web de reservas, admin, bot y enviador):
  - una ruta nueva sin dependencia de sesión responde 401 a un anónimo, también con credenciales inventadas;
  - se recorren todas las rutas reales: o están en la lista explícita de públicas (o de autenticación propia), o un
    anónimo recibe 401;
  - las listas no tienen entradas que ya no son rutas (una lista vieja no puede tapar una ruta que reaparezca).
"""

import json
import re
import secrets
import uuid

import httpx
import pytest
from admin_backend.app import RUTAS_CON_AUTENTICACION_PROPIA as PROPIAS_ADMIN
from admin_backend.app import RUTAS_PUBLICAS as PUBLICAS_ADMIN
from admin_backend.tests.soporte import ORIGEN as ORIGEN_ADMIN
from admin_backend.tests.soporte import app_de_prueba as app_admin
from admin_backend.tests.soporte import http as http_admin
from dashboard_backend.app import RUTAS_CON_AUTENTICACION_PROPIA as PROPIAS_PANEL
from dashboard_backend.app import RUTAS_PUBLICAS as PUBLICAS_PANEL
from dashboard_backend.tests.soporte import ORIGEN as ORIGEN_PANEL
from dashboard_backend.tests.soporte import app_de_prueba as app_panel
from dashboard_backend.tests.soporte import http as http_panel
from enviador_app.app import RUTAS_PUBLICAS as PUBLICAS_ENVIADOR
from enviador_app.app import crear_app as crear_app_enviador
from enviador_app.config import Config as ConfigEnviador
from enviador_app.tests.soporte import CorreoSimulado, Mundo, Reportes, Telegram
from fastapi import FastAPI
from turnos_bot import crear_app as crear_app_bot
from turnos_bot.app import RUTAS_CON_AUTENTICACION_PROPIA as PROPIAS_BOT
from turnos_bot.app import RUTAS_PUBLICAS as PUBLICAS_BOT
from turnos_bot.tests.conftest import PoolFalso as PoolBot
from turnos_http import claves_de_rutas, rutas_sin_guardia
from turnos_seguridad_http import ConfigOrigen
from web_backend.app import RUTAS_CON_AUTENTICACION_PROPIA as PROPIAS_WEB
from web_backend.app import RUTAS_PUBLICAS as PUBLICAS_WEB
from web_backend.tests.soporte import ORIGEN as ORIGEN_WEB
from web_backend.tests.soporte import app_de_prueba as app_web
from web_backend.tests.soporte import http as http_web


def _app_bot() -> FastAPI:
    pool = PoolBot(uuid.uuid4(), json.dumps({"bot_token": "1:x", "webhook_secret": secrets.token_urlsafe(24)}))
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"ok": True})))
    # Sin Cloudflare por delante: la verificación de origen apagada, como la excepción de desarrollo.
    return crear_app_bot(pool=pool, cliente_http=cliente, config_origen=ConfigOrigen())


def _app_enviador() -> FastAPI:
    config = ConfigEnviador.desde_entorno(
        {
            "ENVIADOR_DATABASE_URL": "postgresql://enviador:clave-de-prueba@h:5432/postgres?sslmode=require",
            "RESEND_API_KEY": "re_clave_de_prueba",
            "EMAIL_REMITENTE": "avisos@agendemos.ar",
        }
    )
    return crear_app_enviador(
        config, pool=Mundo(), cliente_http=Telegram().cliente, cliente_email=CorreoSimulado(), reportar=Reportes()
    )


def _cliente_asgi(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://servicio.test")


# nombre -> (fábrica de la app, fábrica del cliente, cabeceras de un navegador del propio sitio, públicas, con
# autenticación propia). Sin `Origin`, las escrituras de los servicios con cookies dan 403 antes de llegar a las rutas.
SERVICIOS = {
    "dashboard-backend": (lambda: app_panel()[0], http_panel, {"Origin": ORIGEN_PANEL}, PUBLICAS_PANEL, PROPIAS_PANEL),
    "web-backend": (lambda: app_web()[0], http_web, {"Origin": ORIGEN_WEB}, PUBLICAS_WEB, PROPIAS_WEB),
    "admin-backend": (lambda: app_admin()[0], http_admin, {"Origin": ORIGEN_ADMIN}, PUBLICAS_ADMIN, PROPIAS_ADMIN),
    "bot": (
        _app_bot,
        lambda app: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bot.test"),
        {},
        PUBLICAS_BOT,
        PROPIAS_BOT,
    ),
    "enviador": (_app_enviador, _cliente_asgi, {}, PUBLICAS_ENVIADOR, frozenset()),
}

# Credenciales inventadas que cada servicio podría confundir con una sesión: un anónimo con esto sigue siendo anónimo.
CREDENCIALES_INVENTADAS = {
    "web-backend": [{"Cookie": "web_sesion_x=1"}, {"Cookie": f"web_sesion_{uuid.uuid4()}=basura"}],
    "dashboard-backend": [
        {"Authorization": "Bearer basura"},
        {"Cookie": "sb-access-token=basura; panel_acceso=basura"},
    ],
    "admin-backend": [{"Authorization": "Bearer basura"}, {"Cookie": "sb-access-token=basura; admin_acceso=basura"}],
    "bot": [{"Authorization": "Bearer basura"}],
    "enviador": [{"Authorization": "Bearer basura"}],
}


def _ruta_concreta(plantilla: str) -> str:
    """Rellena los parámetros: `slug` con un negocio que existe en el pool de prueba y los demás con un UUID válido."""
    return re.sub(r"\{([^}]+)\}", lambda m: "sol" if m.group(1) == "slug" else str(uuid.uuid4()), plantilla)


@pytest.mark.parametrize("nombre", SERVICIOS)
async def test_una_ruta_nueva_sin_dependencia_de_sesion_responde_401_a_un_anonimo(nombre):
    crear, cliente, cabeceras, _, _ = SERVICIOS[nombre]
    app = crear()

    @app.get("/ruta-nueva-olvidada")
    async def nueva():
        return {"dato": "sensible"}

    @app.post("/ruta-nueva-olvidada")
    async def nueva_escritura():
        return {"dato": "sensible"}

    async with cliente(app) as c:
        lectura = await c.get("/ruta-nueva-olvidada", headers=cabeceras)
        escritura = await c.post("/ruta-nueva-olvidada", json={}, headers=cabeceras)
    assert lectura.status_code == 401, lectura.text
    assert escritura.status_code == 401, escritura.text
    assert "sensible" not in lectura.text + escritura.text


@pytest.mark.parametrize("nombre", SERVICIOS)
async def test_una_ruta_nueva_sin_dependencia_de_sesion_responde_401_con_credenciales_inventadas(nombre):
    crear, cliente, cabeceras, _, _ = SERVICIOS[nombre]
    app = crear()

    @app.get("/ruta-nueva-olvidada")
    async def nueva():
        return {"dato": "sensible"}

    async with cliente(app) as c:
        for inventadas in CREDENCIALES_INVENTADAS[nombre]:
            r = await c.get("/ruta-nueva-olvidada", headers={**cabeceras, **inventadas})
            assert r.status_code == 401, f"{inventadas}: {r.status_code} {r.text}"
            assert "sensible" not in r.text


@pytest.mark.parametrize("nombre", SERVICIOS)
def test_todas_las_rutas_de_la_app_son_apiroute(nombre):
    """Un `add_route` o un `mount` no reciben el guardia ni aparecen en el recorrido: no se admiten."""
    app = SERVICIOS[nombre][0]()
    assert rutas_sin_guardia(app) == []


def test_el_detector_ve_un_add_route_y_un_mount():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_route("/cruda", lambda request: None)
    app.mount("/montada", FastAPI())
    assert sorted(rutas_sin_guardia(app)) == ["Mount /montada", "Route /cruda"]


@pytest.mark.parametrize("nombre", SERVICIOS)
async def test_todas_las_rutas_son_publicas_por_lista_o_exigen_sesion(nombre):
    crear, cliente, cabeceras, publicas, propias = SERVICIOS[nombre]
    app = crear()
    existentes = claves_de_rutas(app)
    exentas = set(publicas) | set(propias)
    assert exentas <= existentes, f"entradas de la lista que no son rutas: {sorted(exentas - existentes)}"
    assert not set(publicas) & set(propias), "una ruta no puede ser pública y a la vez de autenticación propia"
    async with cliente(app) as c:
        for metodo, plantilla in sorted(existentes):
            r = await c.request(
                metodo, _ruta_concreta(plantilla), json={} if metodo != "GET" else None, headers=cabeceras
            )
            if (metodo, plantilla) in publicas:
                continue
            if (metodo, plantilla) in propias:
                assert r.status_code in (401, 403), f"{metodo} {plantilla} dio {r.status_code} a un anónimo"
            else:
                assert r.status_code == 401, f"{metodo} {plantilla} dio {r.status_code} a un anónimo"


def test_las_listas_de_publicas_son_las_esperadas():
    assert {
        ("GET", "/health"),
        ("GET", "/calendar/callback"),
        ("POST", "/auth/login"),
        ("POST", "/auth/logout"),
        ("POST", "/auth/invitacion/aceptar"),
        ("POST", "/auth/recuperar"),
        ("POST", "/auth/recuperar/confirmar"),
    } == PUBLICAS_PANEL
    assert {("GET", "/health"), ("POST", "/auth/login"), ("POST", "/auth/logout")} == PUBLICAS_ADMIN
    assert {("GET", "/health")} == PUBLICAS_BOT
    assert {("GET", "/health")} == PUBLICAS_ENVIADOR
    assert {("POST", "/api/bot/telegram/{webhook_key}")} == PROPIAS_BOT
    # Reservas: el catálogo, los huecos, pedir el código, iniciar la sesión, denunciar, leer el enlace de un aviso de
    # hueco y usar el enlace privado de un turno son anónimos por diseño.
    assert {
        ("GET", "/health"),
        ("GET", "/negocios/{slug}"),
        ("GET", "/negocios/{slug}/huecos"),
        ("POST", "/negocios/{slug}/codigos"),
        ("POST", "/negocios/{slug}/sesion"),
        ("POST", "/negocios/{slug}/reportes"),
        ("POST", "/negocios/{slug}/aviso-hueco"),
        ("POST", "/negocios/{slug}/enlace-turno"),
        ("POST", "/negocios/{slug}/enlace-turno/confirmar"),
        ("POST", "/negocios/{slug}/enlace-turno/cancelar"),
        ("POST", "/negocios/{slug}/enlace-turno/horarios"),
        ("POST", "/negocios/{slug}/enlace-turno/mover"),
    } == PUBLICAS_WEB
    assert len(PROPIAS_WEB) == 17  # las rutas con sesión de la persona: cada una comprueba la cookie contra la base
