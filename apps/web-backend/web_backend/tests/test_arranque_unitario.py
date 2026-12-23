"""Arranque del servicio: pool propio con el tamaño de `TAMANOS_POOL`, cierre ordenado y fábrica de producción."""

import secrets

import httpx
import pytest

from web_backend import app as modulo_app
from web_backend import main
from web_backend.config import ConfigInvalida
from web_backend.tests.soporte import PoolFalso, app_de_prueba, config_prueba, http

ENTORNO = {
    "WEB_DATABASE_URL": "postgresql://web_reservas@127.0.0.1/db?sslmode=require",
    "WEB_ORIGIN": "https://agendemos.ar",
    "WEB_CLAVE_HMAC": "c" * 32,
    "TURNSTILE_SECRET_KEY": "t" * 12,
    "RESEND_API_KEY": "r" * 12,
    "EMAIL_REMITENTE": "no-responder@agendemos.ar",
    "LOGIN_IP_HEADER": "CF-Connecting-IP",
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
}


@pytest.fixture(autouse=True)
def _sin_observabilidad_real(monkeypatch):
    """La fábrica de producción configura logs y Sentry: en estos tests no se toca el logger raíz."""
    monkeypatch.setattr(modulo_app, "configurar_logging", lambda: None)
    monkeypatch.setattr(modulo_app, "iniciar_sentry", lambda dsn, servicio, **kw: False)


class PoolCerrable(PoolFalso):
    def __init__(self):
        super().__init__()
        self.cerrado = False

    async def close(self):
        self.cerrado = True


async def test_al_arrancar_crea_el_pool_del_servicio_web_y_al_cerrar_lo_cierra(monkeypatch):
    pool = PoolCerrable()
    creaciones: list[tuple] = []

    async def crear_pool_falso(dsn, **kw):
        creaciones.append((dsn, kw))
        return pool

    monkeypatch.setattr(modulo_app, "crear_pool", crear_pool_falso)
    config = config_prueba(database_url="postgresql://web_reservas@127.0.0.1/db", statement_cache_size=0)
    app = modulo_app.crear_app(config, configurar_observabilidad=False)
    async with app.router.lifespan_context(app):
        r = await http(app).get("/health")
        assert r.status_code == 200
        assert not pool.cerrado
    assert creaciones == [("postgresql://web_reservas@127.0.0.1/db", {"servicio": "web", "statement_cache_size": 0})]
    assert pool.cerrado


async def test_un_pool_inyectado_no_se_crea_ni_se_cierra():
    pool = PoolCerrable()
    app = modulo_app.crear_app(config_prueba(), pool=pool, configurar_observabilidad=False)
    async with app.router.lifespan_context(app):
        pass
    assert not pool.cerrado


async def test_sin_pool_inicializado_health_es_503():
    app = modulo_app.crear_app(config_prueba(), configurar_observabilidad=False)
    r = await http(app).get("/health")
    assert r.status_code == 503 and r.json() == {"estado": "no_disponible", "commit": "desconocido"}


def test_la_fabrica_de_produccion_falla_al_arrancar_si_la_configuracion_es_invalida(monkeypatch):
    monkeypatch.setattr(main.os, "environ", {**ENTORNO, "WEB_ORIGIN": "*"})
    with pytest.raises(ConfigInvalida, match="WEB_ORIGIN"):
        main.crear_app_desde_entorno()


def test_la_fabrica_de_produccion_arma_la_app_con_la_configuracion_validada(monkeypatch):
    monkeypatch.setattr(main.os, "environ", {**ENTORNO, "SUPABASE_URL": "https://x.supabase.co"})
    app = main.crear_app_desde_entorno()
    assert app.state.config.web_origin == "https://agendemos.ar"
    assert app.state.config.supabase_url == "https://x.supabase.co"


async def test_los_clientes_externos_se_crean_al_armar_la_app_con_plazos_explicitos_y_se_cierran_al_apagar():
    app = modulo_app.crear_app(config_prueba(), pool=PoolCerrable(), configurar_observabilidad=False)
    turnstile, correo = app.state.turnstile, app.state.cliente_email
    assert turnstile.activo and turnstile._http is not None and turnstile._http.timeout == httpx.Timeout(5.0)
    assert correo._http.timeout == httpx.Timeout(10.0, connect=3.0)
    async with app.router.lifespan_context(app):
        await http(app).get("/negocios/sol")
        assert app.state.turnstile is turnstile and app.state.cliente_email is correo  # uno solo para todos los pedidos
        assert not turnstile._http.is_closed and not correo._http.is_closed
    assert turnstile._http.is_closed and correo._http.is_closed


async def test_los_clientes_inyectados_no_los_cierra_la_app():
    app, _ = app_de_prueba()
    async with app.router.lifespan_context(app):
        pass
    assert not app.state.turnstile.cerrado and not app.state.cliente_email.cerrado


def test_sin_clave_de_turnstile_el_captcha_queda_apagado_solo_en_desarrollo_local():
    config = config_prueba(turnstile_secret="")
    app = modulo_app.crear_app(config, pool=PoolCerrable(), configurar_observabilidad=False)
    assert not app.state.turnstile.activo
