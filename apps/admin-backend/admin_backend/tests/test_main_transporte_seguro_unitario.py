"""`main.py` arma los clientes HTTP de la Auth Admin y del JWKS con transporte seguro y los cierra al apagar."""

import httpx
import pytest
from platform_auth import VerificadorJWT
from turnos_config import ConfigInvalida
from turnos_seguridad_http import TransporteSeguro

from admin_backend import main
from admin_backend.app import crear_app
from admin_backend.tests.soporte import AUD, SECRETO, AuthAdminFalso, PoolFalso, config_prueba

URLS_NO_PUBLICAS = [
    "https://10.0.0.5",
    "https://127.0.0.1",
    "https://169.254.169.254",
    "https://localhost",
    "http://127.0.0.1:54321",
]


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setattr(main.Config, "desde_entorno", classmethod(lambda cls, env: config_prueba()))
    monkeypatch.setattr(
        main.VerificadorJWT,
        "desde_entorno",
        classmethod(lambda cls, env, **kw: VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO)),
    )
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "clave-de-servicio-de-prueba")
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("CALENDAR_OAUTH_ENTORNO", raising=False)
    return monkeypatch


@pytest.mark.parametrize("url", URLS_NO_PUBLICAS)
def test_en_produccion_una_supabase_url_no_publica_impide_arrancar(entorno, url):
    entorno.setenv("RENDER", "true")
    entorno.setenv("SUPABASE_URL", url)
    with pytest.raises(ConfigInvalida):
        main.crear_app_desde_entorno()


def test_en_produccion_un_jwks_no_publico_impide_arrancar(entorno):
    entorno.setenv("RENDER", "true")
    entorno.setenv("SUPABASE_URL", "https://abc.supabase.co")
    entorno.setenv("SUPABASE_JWKS_URL", "https://169.254.169.254/jwks.json")
    with pytest.raises(ConfigInvalida):
        main.crear_app_desde_entorno()


def test_el_cliente_de_la_auth_admin_sale_por_transporte_seguro(entorno):
    entorno.setenv("RENDER", "true")
    entorno.setenv("SUPABASE_URL", "https://abc.supabase.co")
    clientes = []
    original = httpx.AsyncClient

    def espia(*args, **kwargs):
        cliente = original(*args, **kwargs)
        clientes.append(kwargs.get("transport"))
        return cliente

    entorno.setattr(main.httpx, "AsyncClient", espia)
    main.crear_app_desde_entorno()
    assert clientes and all(isinstance(t, TransporteSeguro) for t in clientes)


def test_fuera_de_produccion_admite_supabase_local_en_http(entorno):
    entorno.setenv("SUPABASE_URL", "http://127.0.0.1:54321")
    assert main.crear_app_desde_entorno() is not None


async def test_el_lifespan_cierra_los_clientes_http_de_main():
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    app = crear_app(
        config_prueba(),
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=PoolFalso(),
        pool_readonly=PoolFalso(),
        cliente_auth_admin=AuthAdminFalso(),
        configurar_observabilidad=False,
        clientes_http=(cliente,),
    )
    async with app.router.lifespan_context(app):
        assert not cliente.is_closed
    assert cliente.is_closed
