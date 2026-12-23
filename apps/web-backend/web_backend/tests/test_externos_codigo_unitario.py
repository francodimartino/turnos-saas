"""El email del código de acceso: texto antifraude, cabeceras de mensaje transaccional y nada ajeno en el cuerpo."""

import pytest
from turnos_email import ErrorEmail

from web_backend import externos
from web_backend.tests.soporte_acceso import EmailFalso

FRASE_ANTIFRAUDE = (
    "No compartas este código con nadie. Ni agendemos.ar ni el negocio te lo van a pedir por WhatsApp, "
    "Telegram ni teléfono"
)
DESTINO = "quien.pide@ejemplo.com"


async def _enviar(negocio="Barbería Centro", codigo="123456", destino=DESTINO):
    correo = EmailFalso([])
    await externos.enviar_codigo(correo, destino, negocio, codigo)
    return correo.enviados[-1]


async def test_el_email_lleva_la_frase_antifraude_exacta():
    assert FRASE_ANTIFRAUDE in (await _enviar())["texto"]


async def test_el_email_sigue_llevando_el_codigo_y_la_vigencia():
    texto = (await _enviar(codigo="654321"))["texto"]
    assert "654321" in texto and "10 minutos" in texto


async def test_el_email_lleva_la_cabecera_de_mensaje_transaccional():
    cabeceras = (await _enviar())["cabeceras"]
    assert cabeceras == externos.CABECERAS_TRANSACCIONAL
    assert cabeceras["Auto-Submitted"] == "auto-generated"


async def test_el_email_no_lleva_texto_controlado_por_quien_pide_el_codigo():
    # Lo único que controla quien lo pide es el destino (y la IP, que ni llega acá): no debe aparecer ni en el
    # cuerpo ni en el asunto, ni siquiera su parte local.
    enviado = await _enviar(destino="ATAQUE.llama-al-9999@ejemplo.com")
    for campo in ("texto", "asunto"):
        assert "ataque" not in enviado[campo].lower() and "9999" not in enviado[campo]
    assert enviado["html"] is None


async def test_el_cuerpo_solo_depende_del_negocio_y_del_codigo():
    a = await _enviar(destino="uno@ejemplo.com")
    b = await _enviar(destino="otro@ejemplo.org")
    assert a["texto"] == b["texto"] and a["asunto"] == b["asunto"]


async def test_un_fallo_del_proveedor_es_envio_no_disponible_y_no_un_500():
    correo = EmailFalso([])
    correo.error = ErrorEmail(estado_http=503)
    with pytest.raises(externos.EnvioNoDisponible):
        await externos.enviar_codigo(correo, DESTINO, "Negocio", "123456")
