"""Sin cliente inyectado, el proxy de Supabase habla por `TransporteSeguro` y falla con `AuthNoDisponible`."""

import asyncio
import secrets

import httpx
import pytest
from turnos_config import ConfigInvalida
from turnos_seguridad_http import TransporteSeguro, transporte_seguro_para

from turnos_supabase_proxy import AuthNoDisponible, ClienteSupabaseAuth
from turnos_supabase_proxy import cliente as modulo

ANON = secrets.token_urlsafe(24)


async def _publico(host: str) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "url", ["https://10.0.0.5", "https://169.254.169.254", "https://192.168.1.1", "https://127.0.0.1"]
)
def test_url_base_no_publica_es_error_de_dominio(url):
    cliente = ClienteSupabaseAuth(url, ANON)
    with pytest.raises(AuthNoDisponible):
        asyncio.run(cliente.login_password("a@ejemplo.test", secrets.token_urlsafe(8)))


def test_por_defecto_arma_el_transporte_seguro_con_el_host_configurado(monkeypatch):
    armados: list[httpx.AsyncBaseTransport] = []
    visto: list[httpx.Request] = []

    def espiar(*urls, **kw):
        transporte = transporte_seguro_para(
            *urls,
            interno=httpx.MockTransport(lambda p: (visto.append(p), httpx.Response(401))[1]),
            resolvedor=_publico,
        )
        armados.append(transporte)
        return transporte

    monkeypatch.setattr(modulo, "transporte_seguro_para", espiar)
    cliente = ClienteSupabaseAuth("https://proyecto.supabase.co", ANON)
    with pytest.raises(Exception) as error:
        asyncio.run(cliente.login_password("a@ejemplo.test", "x" * 10))
    assert error.type.__name__ == "CredencialesInvalidas"
    assert isinstance(armados[0], TransporteSeguro)
    assert armados[0]._hosts_extra == ("proyecto.supabase.co",)
    assert len(visto) == 1


def test_http_loopback_de_desarrollo_no_usa_transporte_seguro():
    assert not isinstance(transporte_seguro_para("http://127.0.0.1:54321"), TransporteSeguro)


def test_loopback_en_produccion_falla_al_construir_el_cliente_y_no_en_cada_pedido(monkeypatch):
    monkeypatch.setenv("CALENDAR_OAUTH_ENTORNO", "produccion")
    with pytest.raises(ConfigInvalida):
        ClienteSupabaseAuth("http://127.0.0.1:54321", ANON)


def test_loopback_fuera_de_produccion_se_construye(monkeypatch):
    monkeypatch.delenv("CALENDAR_OAUTH_ENTORNO", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    assert ClienteSupabaseAuth("http://127.0.0.1:54321", ANON) is not None


def test_el_transporte_se_arma_una_sola_vez_al_construir(monkeypatch):
    armados: list[str] = []

    def contar(*urls, **kw):
        armados.append(urls[0])
        return transporte_seguro_para(
            *urls, interno=httpx.MockTransport(lambda p: httpx.Response(401)), resolvedor=_publico
        )

    monkeypatch.setattr(modulo, "transporte_seguro_para", contar)
    cliente = ClienteSupabaseAuth("https://proyecto.supabase.co", ANON)
    assert len(armados) == 1
    for _ in range(2):
        with pytest.raises(Exception) as error:
            asyncio.run(cliente.login_password("a@ejemplo.test", "x" * 10))
        assert error.type.__name__ == "CredencialesInvalidas"
    assert len(armados) == 1


def test_con_cliente_inyectado_no_se_arma_transporte(monkeypatch):
    def prohibido(*urls, **kw):
        raise AssertionError("no debía armarse")

    monkeypatch.setattr(modulo, "transporte_seguro_para", prohibido)
    inyectado = httpx.AsyncClient(transport=httpx.MockTransport(lambda p: httpx.Response(401)))
    assert ClienteSupabaseAuth("http://127.0.0.1:54321", ANON, http=inyectado) is not None
