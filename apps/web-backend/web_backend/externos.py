"""Llamadas a servicios externos del acceso por código: el captcha y el envío del email. Sin FastAPI.

Se hacen siempre fuera de una transacción de base (quien las llama las ordena). Cada una tiene su plazo explícito y su
error propio: si el servicio no responde, falla cerrado (no se genera ni se envía nada sin el captcha, y una persona a
quien no le llegó el código lo sabe). Ningún error ni log lleva el email, el código, el token ni la IP.
"""

import asyncio
import logging
from typing import Any

from turnos_email import ErrorEmail
from turnos_negocio import asunto_con_negocio
from turnos_proteccion_login import TurnstileNoDisponible

from web_backend import acceso

_log = logging.getLogger("web_backend.externos")

# Tope de toda la verificación del captcha; el cliente HTTP ya corta cada conexión a los 5 s.
TIMEOUT_CAPTCHA_SEG = 8.0
ASUNTO_EMAIL_CAMBIADO = "Cambió el email de tus reservas"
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


def _asunto_del_codigo(negocio: str, codigo: str) -> str:
    """El código va primero para leerlo desde la notificación, sin abrir el email. El nombre del negocio se sanea (un
    salto de línea inyectaría encabezados) y se acorta."""
    return asunto_con_negocio(f"{codigo} es tu código", negocio)


def _texto_del_codigo(negocio: str, codigo: str) -> str:
    return (
        f"Tu código para ingresar a {negocio} es {codigo}.\n\n"
        f"Vale {acceso.VIGENCIA_CODIGO_MIN} minutos y se usa una sola vez. "
        "Si no lo pediste vos, ignorá este mensaje: nadie puede entrar sin el código.\n\n"
        f"{AVISO_ANTIFRAUDE}"
    )


def _texto_del_codigo_de_cambio(negocio: str, codigo: str) -> str:
    return (
        f"Tu código para confirmar este email en tus reservas de {negocio} es {codigo}.\n\n"
        f"Vale {acceso.VIGENCIA_CODIGO_MIN} minutos y se usa una sola vez. "
        "Si no lo pediste vos, ignorá este mensaje: nada cambia sin el código.\n\n"
        f"{AVISO_ANTIFRAUDE}"
    )


async def enviar_codigo(correo: Any, destino: str, negocio: str, codigo: str, *, de_cambio: bool = False) -> None:
    """Envía el código al email. `EnvioNoDisponible` si el proveedor falla; el motivo queda solo como tipo en el log."""
    texto = _texto_del_codigo_de_cambio if de_cambio else _texto_del_codigo
    try:
        await correo.enviar(
            destino,
            _asunto_del_codigo(negocio, codigo),
            texto(negocio, codigo),
            cabeceras=CABECERAS_TRANSACCIONAL,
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


async def avisar_cambio_de_email(correo: Any, destino: str, negocio: str, nuevo_enmascarado: str | None) -> None:
    """Avisa al email anterior. `EnvioNoDisponible` si el proveedor falla."""
    nuevo = "otro" if nuevo_enmascarado is None else nuevo_enmascarado
    texto = (
        f"El email de tus reservas en {negocio} cambió a {nuevo}. "
        "Desde ahora los códigos de ingreso y los avisos van a ese email.\n\n"
        "Si no fuiste vos, escribile al negocio."
    )
    try:
        await correo.enviar(destino, ASUNTO_EMAIL_CAMBIADO, texto, cabeceras=CABECERAS_TRANSACCIONAL)
    except ErrorEmail as error:
        _log.warning("aviso_cambio_email_fallido", extra={"estado": error.estado_http})
        raise EnvioNoDisponible from None
