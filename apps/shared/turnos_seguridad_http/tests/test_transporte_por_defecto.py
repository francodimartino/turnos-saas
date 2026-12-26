"""`transporte_seguro_para`: el transporte por defecto de los clientes HTTP de producción."""

import asyncio

import httpx
import pytest
from turnos_config import ConfigInvalida

from turnos_seguridad_http import DestinoProhibido, TransporteSeguro, transporte_seguro_para, validar_destino


async def _publico(host: str) -> list[str]:
    return ["93.184.216.34"]


def _interno(visto: list[httpx.Request], respuesta: httpx.Response | None = None) -> httpx.MockTransport:
    def atender(pedido: httpx.Request) -> httpx.Response:
        visto.append(pedido)
        return respuesta or httpx.Response(200, json={"ok": True})

    return httpx.MockTransport(atender)


def test_url_https_devuelve_transporte_seguro():
    transporte = transporte_seguro_para("https://abc.supabase.co")
    assert isinstance(transporte, TransporteSeguro)


def test_loopback_http_de_desarrollo_no_se_valida():
    for url in ("http://localhost:54321", "http://127.0.0.1:54321", "http://[::1]:9999"):
        assert not isinstance(transporte_seguro_para(url), TransporteSeguro)


def test_http_a_un_host_publico_no_es_excepcion():
    assert isinstance(transporte_seguro_para("http://abc.supabase.co"), TransporteSeguro)


@pytest.mark.parametrize("url", ["", "no es una url", "https://", "https://[::1"])
def test_url_vacia_o_invalida_no_agrega_hosts_ni_falla(url):
    assert isinstance(transporte_seguro_para(url), TransporteSeguro)


@pytest.mark.parametrize(
    "destino",
    [
        "https://10.0.0.5/x",
        "https://192.168.1.10/x",
        "https://169.254.169.254/latest/meta-data",
        "https://127.0.0.1/x",
        "https://otro-host.example.com/x",
        "http://abc.supabase.co/x",
    ],
)
def test_destinos_prohibidos_se_rechazan_antes_de_enviar(destino):
    visto: list[httpx.Request] = []
    transporte = transporte_seguro_para("https://abc.supabase.co", interno=_interno(visto), resolvedor=_publico)

    async def probar() -> None:
        async with httpx.AsyncClient(transport=transporte) as cliente:
            with pytest.raises(httpx.UnsupportedProtocol):
                await cliente.get(destino)

    asyncio.run(probar())
    assert visto == []


def test_host_configurado_funciona_y_el_duplicado_no_molesta():
    visto: list[httpx.Request] = []
    transporte = transporte_seguro_para(
        "https://abc.supabase.co", "https://abc.supabase.co/storage", interno=_interno(visto), resolvedor=_publico
    )

    async def probar() -> httpx.Response:
        async with httpx.AsyncClient(transport=transporte) as cliente:
            return await cliente.get("https://abc.supabase.co/auth/v1/user")

    assert asyncio.run(probar()).status_code == 200
    assert len(visto) == 1


def test_host_configurado_que_resuelve_a_ip_privada_se_rechaza():
    async def privado(host: str) -> list[str]:
        return ["10.1.2.3"]

    visto: list[httpx.Request] = []
    transporte = transporte_seguro_para("https://abc.supabase.co", interno=_interno(visto), resolvedor=privado)

    async def probar() -> None:
        async with httpx.AsyncClient(transport=transporte) as cliente:
            with pytest.raises(httpx.UnsupportedProtocol):
                await cliente.get("https://abc.supabase.co/x")

    asyncio.run(probar())
    assert visto == []


def test_redirect_a_otro_host_se_rechaza():
    visto: list[httpx.Request] = []
    redireccion = httpx.Response(302, headers={"location": "https://169.254.169.254/latest"})
    transporte = transporte_seguro_para(
        "https://abc.supabase.co", interno=_interno(visto, redireccion), resolvedor=_publico
    )

    async def probar() -> None:
        async with httpx.AsyncClient(transport=transporte, follow_redirects=True) as cliente:
            with pytest.raises(httpx.UnsupportedProtocol):
                await cliente.get("https://abc.supabase.co/x")

    asyncio.run(probar())
    assert [p.url.host for p in visto] == ["abc.supabase.co"]


def test_pedidos_concurrentes_se_validan_cada_uno():
    visto: list[httpx.Request] = []
    transporte = transporte_seguro_para("https://abc.supabase.co", interno=_interno(visto), resolvedor=_publico)

    async def probar() -> list[object]:
        async with httpx.AsyncClient(transport=transporte) as cliente:
            pedidos = [
                cliente.get("https://abc.supabase.co/x") if i % 2 == 0 else cliente.get("https://10.0.0.1/x")
                for i in range(10)
            ]
            return await asyncio.gather(*pedidos, return_exceptions=True)

    resultados = asyncio.run(probar())
    assert sum(isinstance(r, httpx.UnsupportedProtocol) for r in resultados) == 5
    assert len(visto) == 5


def test_la_lista_sale_solo_de_las_urls_dadas():
    with pytest.raises(DestinoProhibido):
        asyncio.run(validar_destino("https://abc.supabase.co/x", hosts_extra=[], resolvedor=_publico))


@pytest.mark.parametrize("entorno", [{"RENDER": "true"}, {"CALENDAR_OAUTH_ENTORNO": "produccion"}])
@pytest.mark.parametrize("url", ["http://localhost:54321", "http://127.0.0.1:54321", "http://[::1]:9999"])
def test_loopback_en_produccion_se_rechaza_al_construir(entorno, url):
    with pytest.raises(ConfigInvalida) as error:
        transporte_seguro_para(url, entorno=entorno)
    assert url not in str(error.value)


def test_loopback_fuera_de_produccion_se_admite_con_entorno_explicito():
    assert not isinstance(transporte_seguro_para("http://127.0.0.1:54321", entorno={}), TransporteSeguro)


def test_url_publica_en_produccion_sigue_siendo_transporte_seguro():
    assert isinstance(transporte_seguro_para("https://abc.supabase.co", entorno={"RENDER": "true"}), TransporteSeguro)


def test_por_defecto_lee_el_entorno_del_proceso(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(ConfigInvalida):
        transporte_seguro_para("http://localhost:54321")
    monkeypatch.delenv("RENDER")
    monkeypatch.delenv("CALENDAR_OAUTH_ENTORNO", raising=False)
    assert not isinstance(transporte_seguro_para("http://localhost:54321"), TransporteSeguro)


@pytest.mark.parametrize(
    "url", ["http://telegram-sim:8120", "http://host.docker.internal:8120", "http://localhost:8120"]
)
def test_simulador_local_de_telegram_fuera_de_produccion_no_se_valida(url):
    # `base_url_api` admite estos hosts: el entorno local de desarrollo no puede quedar sin avisos por Telegram.
    assert not isinstance(transporte_seguro_para(url, entorno={}), TransporteSeguro)


@pytest.mark.parametrize("url", ["http://telegram-sim:8120", "http://host.docker.internal:8120"])
def test_simulador_local_en_produccion_se_rechaza_al_construir(url):
    with pytest.raises(ConfigInvalida) as error:
        transporte_seguro_para(url, entorno={"RENDER": "true"})
    assert url not in str(error.value)


@pytest.mark.parametrize(
    "url",
    [
        "https://10.0.0.5",
        "https://127.0.0.1",
        "https://169.254.169.254",
        "https://192.168.1.10/auth",
        "https://[::1]",
        "https://localhost",
        "https://app.localhost",
    ],
)
def test_https_a_ip_no_publica_o_localhost_en_produccion_se_rechaza_al_construir(url):
    with pytest.raises(ConfigInvalida) as error:
        transporte_seguro_para(url, entorno={"RENDER": "true"})
    assert url not in str(error.value)


def test_https_a_ip_no_publica_fuera_de_produccion_sigue_validandose_en_cada_pedido():
    assert isinstance(transporte_seguro_para("https://10.0.0.5", entorno={}), TransporteSeguro)
