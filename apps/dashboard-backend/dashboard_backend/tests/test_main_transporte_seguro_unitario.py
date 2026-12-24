"""`main.py` y `crear_app` arman los clientes HTTP de Telegram, la Auth Admin y el JWKS con transporte seguro."""

import httpx
import pytest
from platform_auth import VerificadorJWT
from turnos_config import ConfigInvalida
from turnos_seguridad_http import TransporteSeguro

from dashboard_backend import main
from dashboard_backend.app import crear_app
from dashboard_backend.avisos_turnos import OpcionesAvisos
from dashboard_backend.tests.soporte import AUD, SECRETO, PoolFalso, config_prueba

URLS_NO_PUBLICAS = [
    "https://10.0.0.5",
    "https://127.0.0.1",
    "https://169.254.169.254",
    "https://localhost",
    "http://127.0.0.1:54321",
]


def _verificador():
    return VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO)


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setattr(main.Config, "desde_entorno", classmethod(lambda cls, env: config_prueba()))
    monkeypatch.setattr(main.VerificadorJWT, "desde_entorno", classmethod(lambda cls, env, **kw: _verificador()))
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "clave-de-servicio-de-prueba")
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    for variable in ("RENDER", "CALENDAR_OAUTH_ENTORNO", "TELEGRAM_API_BASE_URL"):
        monkeypatch.delenv(variable, raising=False)
    return monkeypatch


@pytest.mark.parametrize("url", URLS_NO_PUBLICAS)
def test_en_produccion_una_supabase_url_no_publica_impide_arrancar(entorno, url):
    entorno.setenv("RENDER", "true")
    entorno.setenv("SUPABASE_URL", url)
    with pytest.raises(ConfigInvalida):
        main.crear_app_desde_entorno()


def test_en_produccion_un_jwks_no_publico_impide_arrancar(entorno):
    entorno.setenv("RENDER", "true")
    entorno.setenv("SUPABASE_JWKS_URL", "https://169.254.169.254/jwks.json")
    with pytest.raises(ConfigInvalida):
        main.crear_app_desde_entorno()


@pytest.mark.parametrize("url", ["http://localhost:8120", "http://127.0.0.1:8120", "http://telegram-sim:8120"])
def test_en_produccion_un_simulador_de_telegram_impide_arrancar(entorno, url):
    entorno.setenv("RENDER", "true")
    entorno.setenv("TELEGRAM_API_BASE_URL", url)
    with pytest.raises(ConfigInvalida):
        main.crear_app_desde_entorno()


def test_fuera_de_produccion_el_simulador_de_telegram_no_se_valida(entorno):
    entorno.setenv("TELEGRAM_API_BASE_URL", "http://telegram-sim:8120")
    app = main.crear_app_desde_entorno()
    cliente = app.state.opciones_avisos.cliente_http
    assert not isinstance(cliente._transport, TransporteSeguro)  # el simulador local es http: no se valida


def test_en_produccion_los_clientes_http_salen_por_transporte_seguro(entorno):
    entorno.setenv("RENDER", "true")
    app = main.crear_app_desde_entorno()
    assert isinstance(app.state.opciones_avisos.cliente_http._transport, TransporteSeguro)
    transportes = []
    original = httpx.AsyncClient

    def espia(*args, **kwargs):
        transportes.append(kwargs.get("transport"))
        return original(*args, **kwargs)

    entorno.setattr(main.httpx, "AsyncClient", espia)
    main.crear_app_desde_entorno()
    assert transportes and all(isinstance(t, TransporteSeguro) for t in transportes)


async def test_opciones_sin_cliente_ni_fabrica_no_envian():
    with pytest.raises(RuntimeError):
        await OpcionesAvisos().adaptador(object())


async def test_el_lifespan_cierra_el_cliente_de_avisos_y_los_de_main():
    de_main = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    app = crear_app(
        config_prueba(),
        verificador=_verificador(),
        pool=PoolFalso(),
        configurar_observabilidad=False,
        clientes_http=(de_main,),
    )
    avisos = app.state.opciones_avisos.cliente_http
    async with app.router.lifespan_context(app):
        assert not avisos.is_closed and not de_main.is_closed
    assert avisos.is_closed and de_main.is_closed
