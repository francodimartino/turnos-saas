"""Llamadas a servicios externos del acceso por código: el captcha y el envío del email. Sin FastAPI.

Se hacen siempre fuera de una transacción de base (quien las llama las ordena). Cada una tiene su plazo explícito y su
error propio: si el servicio no responde, falla cerrado (no se genera ni se envía nada sin el captcha, y una persona a
quien no le llegó el código lo sabe). Ningún error ni log lleva el email, el código, el token ni la IP.
"""

import asyncio
import logging
from typing import Any

from turnos_email import ErrorEmail
from turnos_proteccion_login import TurnstileNoDisponible

from web_backend import acceso

_log = logging.getLogger("web_backend.externos")

# Tope de toda la verificación del captcha; el cliente HTTP ya corta cada conexión a los 5 s.
TIMEOUT_CAPTCHA_SEG = 8.0
ASUNTO_CODIGO = "Tu código para reservar"
# Resend no tiene una cabecera propia para "transaccional": se marca con las estándar de un mensaje automático.
# `Auto-Submitted: auto-generated` (RFC 3834) dice que lo generó el sistema y que no hay que contestarle;
# `X-Auto-Response-Suppress: All` (Microsoft) evita respuestas automáticas; `Precedence` no se usa (es de listas
# masivas).
CABECERAS_TRANSACCIONAL = {"Auto-Submitted": "auto-generated", "X-Auto-Response-Suppress": "All"}
AVISO_ANTIFRAUDE = (
    "No compartas este código con nadie. Ni agendemos.ar ni el negocio te lo van a pedir por WhatsApp, "
    "Telegram ni teléfono."
)


class CaptchaInvalido(Exception):
    """El captcha no pasó: token ausente, vencido, repetido o rechazado por Cloudflare."""


class CaptchaNoDisponible(Exception):
    """No se pudo consultar a Cloudflare (red, plazo vencido, error del servidor)."""


class EnvioNoDisponible(Exception):
    """El proveedor de email no aceptó el mensaje o no respondió."""


async def verificar_captcha(turnstile: Any, token: str | None, ip: str, accion: str) -> None:
    """Pasa si el captcha de `accion` es válido (o está apagado en desarrollo); si no, levanta el error."""
    try:
        valido = await asyncio.wait_for(turnstile.verificar(token, ip, accion), TIMEOUT_CAPTCHA_SEG)
    except (TurnstileNoDisponible, asyncio.TimeoutError):  # noqa: UP041 - en 3.10 no es el mismo tipo que TimeoutError
        _log.warning("captcha_no_disponible")
        raise CaptchaNoDisponible from None
    except Exception as error:
        # Cualquier otra falla del verificador (un bug, una respuesta que no esperábamos) también rechaza: nunca deja
        # pasar y nunca llega al cliente como un 500. Solo el tipo: el mensaje podría traer el token o la IP.
        _log.warning("captcha_falla_inesperada", extra={"error_tipo": type(error).__name__})
        raise CaptchaNoDisponible from None
    if not valido:
        raise CaptchaInvalido


def _texto_del_codigo(negocio: str, codigo: str) -> str:
    return (
        f"Tu código para ingresar a {negocio} es {codigo}.\n\n"
        f"Vale {acceso.VIGENCIA_CODIGO_MIN} minutos y se usa una sola vez. "
        "Si no lo pediste vos, ignorá este mensaje: nadie puede entrar sin el código.\n\n"
        f"{AVISO_ANTIFRAUDE}"
    )


async def enviar_codigo(correo: Any, destino: str, negocio: str, codigo: str) -> None:
    """Envía el código al email. `EnvioNoDisponible` si el proveedor falla; el motivo queda solo como tipo en el log."""
    try:
        await correo.enviar(
            destino, ASUNTO_CODIGO, _texto_del_codigo(negocio, codigo), cabeceras=CABECERAS_TRANSACCIONAL
        )
    except ErrorEmail as error:
        _log.warning("envio_codigo_fallido", extra={"estado": error.estado_http})
        raise EnvioNoDisponible from None


async def enviar_denuncia(correo: Any, destino: str, asunto: str, texto: str) -> None:
    """Envía la denuncia a la casilla de contacto. `EnvioNoDisponible` si el proveedor falla."""
    try:
        await correo.enviar(destino, asunto, texto, cabeceras=CABECERAS_TRANSACCIONAL)
    except ErrorEmail as error:
        _log.warning("envio_denuncia_fallido", extra={"estado": error.estado_http})
        raise EnvioNoDisponible from None
