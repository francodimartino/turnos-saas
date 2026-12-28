"""Los emails de la cuenta del panel: el enlace para confirmar el email nuevo, el aviso al viejo y el aviso a quien ya
tiene una cuenta y fue invitado a otro negocio.

Los textos no llevan el nombre del negocio ni el email de la otra dirección: quien recibe el aviso del cambio se entera
de que pasó, no de a qué dirección. El aviso de cuenta existente (`avisar_cuenta_existente`) le dice a quien ya tiene
una cuenta confirmada que lo quisieron sumar a un negocio y que, como una cuenta pertenece a un solo negocio, necesita
otro email; no nombra el negocio ni a quien invitó, y se manda después de responder la invitación.
Ningún error ni log de este módulo lleva destinos, enlaces ni tokens.
"""

import uuid
from typing import Any

from turnos_email import ErrorEmail

__all__ = [
    "ErrorEmail",
    "avisar_cambio_al_email_viejo",
    "avisar_cuenta_existente",
    "enviar_confirmacion_al_email_nuevo",
]

CABECERAS_TRANSACCIONAL = {"Auto-Submitted": "auto-generated", "X-Auto-Response-Suppress": "All"}
ASUNTO_CONFIRMACION = "Confirmá tu nuevo email de acceso"
ASUNTO_AVISO = "Cambió el email de acceso de tu cuenta"
ASUNTO_CUENTA_EXISTENTE = "Ya tenés una cuenta en Agendemos"


def _texto_confirmacion(enlace: str, vigencia_horas: int) -> str:
    return (
        "Pediste usar este email para entrar a tu cuenta de Agendemos.\n\n"
        "Para confirmarlo, abrí este enlace con tu sesión iniciada:\n\n"
        f"{enlace}\n\n"
        f"El enlace vale {vigencia_horas} horas y se usa una sola vez. Hasta que lo confirmes, tu email de acceso no "
        "cambia.\n\n"
        "Si no lo pediste vos, ignorá este mensaje: sin el enlace no se cambia nada."
    )


def _texto_aviso() -> str:
    return (
        "El email de acceso de tu cuenta de Agendemos se cambió a otra dirección y ya no vas a entrar con este.\n\n"
        "Las sesiones que ya estaban abiertas no se pueden renovar, pero pueden seguir funcionando hasta una hora más. "
        "Si no fuiste vos, avisale enseguida a la persona que administra tu negocio y cambiá tu contraseña."
    )


async def enviar_confirmacion_al_email_nuevo(
    correo: Any, destino: str, enlace: str, solicitud_id: uuid.UUID, vigencia_horas: int
) -> None:
    """Manda el enlace al email nuevo. `ErrorEmail` si el proveedor no lo acepta."""
    await correo.enviar(
        destino,
        ASUNTO_CONFIRMACION,
        _texto_confirmacion(enlace, vigencia_horas),
        cabeceras=CABECERAS_TRANSACCIONAL,
        clave_idempotencia=f"cambio-email-confirmar-{solicitud_id}",
    )


async def avisar_cambio_al_email_viejo(correo: Any, destino: str, solicitud_id: uuid.UUID) -> None:
    """Avisa al email que dejó de ser el de acceso. `ErrorEmail` si el proveedor no lo acepta."""
    await correo.enviar(
        destino,
        ASUNTO_AVISO,
        _texto_aviso(),
        cabeceras=CABECERAS_TRANSACCIONAL,
        clave_idempotencia=f"cambio-email-aviso-{solicitud_id}",
    )


def _texto_cuenta_existente() -> str:
    return (
        "Alguien intentó sumarte al equipo de un negocio en Agendemos con este email, pero ya tenés una cuenta.\n\n"
        "Cada cuenta pertenece a un solo negocio. Para sumarte a otro necesitás usar otro email: pedile a quien te "
        "invitó que te invite con esa otra dirección.\n\n"
        "Si no esperabas este mensaje, ignoralo: tu cuenta no cambió."
    )


async def avisar_cuenta_existente(correo: Any, destino: str, clave_idempotencia: str) -> None:
    """Le avisa a quien ya tiene cuenta que lo invitaron a otro negocio y que necesita otro email. No nombra el negocio
    ni a quien invitó. `ErrorEmail` si el proveedor no lo acepta."""
    await correo.enviar(
        destino,
        ASUNTO_CUENTA_EXISTENTE,
        _texto_cuenta_existente(),
        cabeceras=CABECERAS_TRANSACCIONAL,
        clave_idempotencia=clave_idempotencia,
    )
