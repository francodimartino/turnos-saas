"""El cliente de email usa `TransporteSeguro` por defecto y falla con `ErrorEmail`."""

import asyncio

import httpx
import pytest
from turnos_seguridad_http import TransporteSeguro

from turnos_email.cliente import ClienteEmail
from turnos_email.config import ConfigEmail
from turnos_email.errores import ErrorEmail

CLAVE = "clave-de-prueba"


def _config(url: str = "https://api.resend.com") -> ConfigEmail:
    return ConfigEmail(api_key=CLAVE, remitente="avisos@ejemplo.test", url_base=url, max_reintentos=0)


def test_por_defecto_usa_transporte_seguro_con_el_host_de_resend():
    async def probar() -> None:
        cliente = ClienteEmail(_config())
        try:
            assert isinstance(cliente._http._transport, TransporteSeguro)
            assert cliente._http._transport._hosts_extra == ("api.resend.com",)
        finally:
            await cliente.cerrar()

    asyncio.run(probar())


def test_transporte_inyectado_se_respeta():
    propio = httpx.MockTransport(lambda p: httpx.Response(200))

    async def probar() -> None:
        cliente = ClienteEmail(_config(), transporte=propio)
        try:
            assert cliente._http._transport is propio
        finally:
            await cliente.cerrar()

    asyncio.run(probar())


@pytest.mark.parametrize(
    "url", ["https://10.0.0.5", "https://169.254.169.254", "https://192.168.1.1", "https://127.0.0.1"]
)
def test_url_base_prohibida_es_error_de_email_sin_enviar(url):
    async def probar() -> None:
        # Aunque la configuración nombre el host, una dirección no pública nunca pasa la revisión.
        cliente = ClienteEmail(_config(url))
        try:
            with pytest.raises(ErrorEmail):
                await cliente.enviar("a@ejemplo.test", "asunto", "texto")
        finally:
            await cliente.cerrar()

    asyncio.run(probar())


def test_host_fuera_de_la_lista_se_rechaza_antes_de_enviar():
    async def probar() -> None:
        cliente = ClienteEmail(_config())
        try:
            with pytest.raises(httpx.UnsupportedProtocol):
                await cliente._http.post("https://otro-host.example.com/emails", json={})
        finally:
            await cliente.cerrar()

    asyncio.run(probar())
