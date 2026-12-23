"""El cliente de almacenamiento usa `TransporteSeguro` por defecto y falla con error de dominio."""

import asyncio

import pytest
from turnos_seguridad_http import TransporteSeguro

from turnos_almacenamiento.cliente import AlmacenamientoNoDisponible, ClienteAlmacenamiento

CLAVE = "clave-de-prueba"


def _cliente(url: str) -> ClienteAlmacenamiento:
    return ClienteAlmacenamiento(url, CLAVE)


def test_por_defecto_el_cliente_http_usa_transporte_seguro():
    async def probar() -> None:
        cliente = _cliente("https://abc.supabase.co")
        try:
            assert isinstance(cliente._http._transport, TransporteSeguro)
            assert cliente._http._transport._hosts_extra == ("abc.supabase.co",)
        finally:
            await cliente.cerrar()

    asyncio.run(probar())


def test_desarrollo_local_http_loopback_sigue_funcionando():
    async def probar() -> None:
        cliente = _cliente("http://127.0.0.1:54321")
        try:
            assert not isinstance(cliente._http._transport, TransporteSeguro)
        finally:
            await cliente.cerrar()

    asyncio.run(probar())


@pytest.mark.parametrize(
    "url",
    [
        "https://10.0.0.5",
        "https://169.254.169.254",
        "https://192.168.0.1",
        "https://fuera-de-la-lista.example.com",
    ],
)
def test_destino_no_permitido_es_error_de_dominio_sin_enviar(url):
    async def probar() -> None:
        # Base legítima; la URL prohibida se arma con la misma ruta que usa el cliente.
        cliente = _cliente("https://abc.supabase.co")
        try:
            with pytest.raises(AlmacenamientoNoDisponible):
                await cliente._pedir("GET", url + "/storage/v1/object/logos/x")
        finally:
            await cliente.cerrar()

    asyncio.run(probar())


def test_http_inyectado_no_se_toca():
    import httpx

    async def probar() -> None:
        propio = httpx.AsyncClient(transport=httpx.MockTransport(lambda p: httpx.Response(200)))
        cliente = ClienteAlmacenamiento("https://abc.supabase.co", CLAVE, http=propio)
        try:
            assert cliente._http is propio
            assert not isinstance(propio._transport, TransporteSeguro)
        finally:
            await cliente.cerrar()

    asyncio.run(probar())
