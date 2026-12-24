"""Los clientes de `platform_auth` y `platform_notifications` con `TransporteSeguro` y un destino prohibido.

Un destino fuera de la lista, una IP privada o de metadatos o `http` se rechaza antes de enviar el pedido (el transporte
interno no se toca) y el cliente lo traduce a su error de dominio: nunca una excepción de httpx sin tratar.
"""

import uuid

import httpx
import pytest
from platform_auth import (
    ErrorCambioEmail,
    ErrorEliminacionCuenta,
    ErrorFactoresMfa,
    ErrorInvitacion,
    SupabaseAuthAdmin,
)
from platform_notifications import ErrorEnvio, TelegramAdapter
from turnos_seguridad_http import TransporteSeguro

CLAVE = "clave-de-servicio-de-prueba"
USUARIO = uuid.uuid4()
DESTINOS_PROHIBIDOS = [
    "https://10.0.0.5",
    "https://169.254.169.254",
    "https://127.0.0.1",
    "https://otro-host.ejemplo.test",
    "http://abc.supabase.co",
]


async def _publico(host: str) -> list[str]:
    return ["93.184.216.34"]


def _cliente_seguro(vistos: list[httpx.Request]) -> httpx.AsyncClient:
    def atender(pedido: httpx.Request) -> httpx.Response:
        vistos.append(pedido)
        return httpx.Response(200, json={"id": str(USUARIO)})

    transporte = TransporteSeguro(
        httpx.MockTransport(atender), hosts_extra=["abc.supabase.co", "api.telegram.org"], resolvedor=_publico
    )
    return httpx.AsyncClient(transport=transporte)


@pytest.mark.parametrize("destino", DESTINOS_PROHIBIDOS)
async def test_auth_admin_traduce_un_destino_prohibido_a_su_error_de_dominio(destino):
    vistos: list[httpx.Request] = []
    auth = SupabaseAuthAdmin(destino, CLAVE, http=_cliente_seguro(vistos))
    with pytest.raises(ErrorInvitacion) as invitar:
        await auth.invitar_por_email("persona@ejemplo.invalid")
    assert invitar.value.reintentable is True
    with pytest.raises(ErrorCambioEmail):
        await auth.cambiar_email(USUARIO, "nuevo@ejemplo.invalid")
    with pytest.raises(ErrorFactoresMfa):
        await auth.listar_factores_totp(USUARIO)
    with pytest.raises(ErrorFactoresMfa):
        await auth.eliminar_factor(USUARIO, str(uuid.uuid4()))
    with pytest.raises(ErrorEliminacionCuenta):
        await auth.eliminar_usuario(USUARIO)
    assert vistos == []  # ningún pedido llegó al transporte real
    for error in (invitar.value,):
        assert CLAVE not in str(error) and destino not in str(error)


async def test_auth_admin_con_el_host_permitido_si_envia():
    vistos: list[httpx.Request] = []
    auth = SupabaseAuthAdmin("https://abc.supabase.co", CLAVE, http=_cliente_seguro(vistos))
    await auth.invitar_por_email("persona@ejemplo.invalid")
    assert len(vistos) == 1


@pytest.mark.parametrize(
    "base_url", ["http://api.telegram.org", "https://10.0.0.5", "https://169.254.169.254", "https://otro.ejemplo.test"]
)
async def test_telegram_traduce_un_destino_prohibido_a_error_envio(base_url):
    vistos: list[httpx.Request] = []
    adapter = TelegramAdapter("123456:token-de-prueba", _cliente_seguro(vistos), base_url=base_url)
    with pytest.raises(ErrorEnvio) as error:
        await adapter.send_message("42", "hola")
    assert error.value.codigo == "red"
    assert "123456:token-de-prueba" not in str(error.value) and base_url not in str(error.value)
    with pytest.raises(ErrorEnvio):
        await adapter.responder_callback("cb-1")
    assert vistos == []


async def test_telegram_con_la_base_oficial_si_envia():
    vistos: list[httpx.Request] = []
    adapter = TelegramAdapter("123456:token-de-prueba", _cliente_seguro(vistos))
    await adapter.send_message("42", "hola")
    assert len(vistos) == 1
