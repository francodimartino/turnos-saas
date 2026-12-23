"""`python -m jobs_purga`: el cliente de Storage se cierra aunque falle el arranque posterior."""

import httpx
import pytest
from turnos_config import ConfigInvalida

from jobs_purga import __main__ as principal


class _Borrador:
    def __init__(self):
        self.cerrado = False

    async def cerrar(self):
        self.cerrado = True


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setenv("PURGE_DATABASE_URL", "postgresql://purge@localhost/db?sslmode=require")
    monkeypatch.setattr(principal, "config_google_desde_entorno", lambda: None)
    monkeypatch.setattr(principal.SupabaseAuthAdmin, "desde_entorno", classmethod(lambda cls, env, **kw: object()))
    borrador = _Borrador()
    monkeypatch.setattr(principal, "borrador_desde_entorno", lambda env: borrador)
    return borrador


async def test_si_falla_crear_el_pool_se_cierra_el_cliente_de_storage(entorno, monkeypatch):
    async def pool_roto(*args, **kwargs):
        raise ConnectionError("sin base")

    monkeypatch.setattr(principal, "crear_pool", pool_roto)
    with pytest.raises(ConnectionError):
        await principal._correr()
    assert entorno.cerrado is True


async def test_si_el_job_falla_se_cierra_el_pool_y_el_cliente_de_storage(entorno, monkeypatch):
    class Pool:
        cerrado = False

        async def close(self):
            Pool.cerrado = True

    async def crear(*args, **kwargs):
        return Pool()

    async def job_roto(*args, **kwargs):
        raise RuntimeError("falla")

    monkeypatch.setattr(principal, "crear_pool", crear)
    monkeypatch.setattr(principal, "ejecutar_job_unico", job_roto)
    monkeypatch.setattr(principal.ConfigReintento, "desde_entorno", classmethod(lambda cls, env: None))
    with pytest.raises(RuntimeError):
        await principal._correr()
    assert entorno.cerrado is True and Pool.cerrado is True


async def _privado(host):
    return ["10.0.0.5"]


async def _publico(host):
    return ["93.184.216.34"]


@pytest.fixture
def fuera_de_produccion(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("CALENDAR_OAUTH_ENTORNO", raising=False)


async def test_el_cliente_http_del_job_rechaza_un_host_privado_y_uno_fuera_de_la_lista_sin_enviar(fuera_de_produccion):
    pedidos = []

    def manejar(pedido):
        pedidos.append(pedido)
        return httpx.Response(200)

    async with principal.crear_cliente_http(
        "https://proyecto.supabase.co", interno=httpx.MockTransport(manejar), resolvedor=_privado
    ) as cliente:
        for url in ("https://proyecto.supabase.co/auth/v1/admin/users/x", "https://otro-host.example/x"):
            with pytest.raises(httpx.UnsupportedProtocol):
                await cliente.get(url)
    assert pedidos == []


async def test_el_cliente_http_del_job_admite_supabase_google_y_nada_mas(fuera_de_produccion):
    pedidos = []

    def manejar(pedido):
        pedidos.append(str(pedido.url))
        return httpx.Response(200)

    async with principal.crear_cliente_http(
        "https://proyecto.supabase.co", interno=httpx.MockTransport(manejar), resolvedor=_publico
    ) as cliente:
        await cliente.get("https://proyecto.supabase.co/auth/v1/admin/users/x")
        await cliente.get("https://www.googleapis.com/calendar/v3/x")
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.get("https://otro-proyecto.supabase.co/x")
    assert len(pedidos) == 2


async def test_el_job_arma_un_solo_cliente_y_se_lo_pasa_a_la_auth_admin_y_a_google(entorno, monkeypatch):
    visto = {}

    def auth(cls, env, **kw):
        visto["auth"] = kw.get("http")
        return object()

    monkeypatch.setattr(principal.SupabaseAuthAdmin, "desde_entorno", classmethod(auth))

    class Pool:
        async def close(self):
            pass

    async def crear(*args, **kwargs):
        return Pool()

    async def job(pool, cliente_auth, fabrica, *args, **kwargs):
        visto["fabrica"] = fabrica
        return "ok"

    monkeypatch.setattr(principal, "crear_pool", crear)
    monkeypatch.setattr(principal, "ejecutar_job_unico", job)
    monkeypatch.setattr(principal.ConfigReintento, "desde_entorno", classmethod(lambda cls, env: None))
    monkeypatch.setattr(principal, "fabrica_calendario", lambda config, http: http)
    monkeypatch.setenv("SUPABASE_URL", "https://proyecto.supabase.co")
    assert await principal._correr() == "ok"
    assert isinstance(visto["auth"], httpx.AsyncClient) and visto["fabrica"] is visto["auth"]
    assert visto["auth"].is_closed


async def test_un_loopback_de_supabase_en_produccion_falla_al_arrancar_y_cierra_lo_abierto(entorno, monkeypatch):
    monkeypatch.setenv("CALENDAR_OAUTH_ENTORNO", "produccion")
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321")

    async def pool_prohibido(*args, **kwargs):
        raise AssertionError("no debía crearse el pool")

    monkeypatch.setattr(principal, "crear_pool", pool_prohibido)
    with pytest.raises(ConfigInvalida):
        await principal._correr()
