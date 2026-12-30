"""Los emails de la cuenta del panel: el enlace para confirmar el email nuevo, el aviso al viejo y la invitación a
sumarse a un negocio para quien ya tiene la cuenta confirmada.

Los textos del cambio de email no llevan el nombre del negocio ni el email de la otra dirección: quien recibe el aviso
se entera de que pasó, no de a qué dirección. La invitación (`enviar_invitacion_al_equipo`) nombra solo al negocio que
invita y lleva el enlace para aceptar; no dice nada de la cuenta ni de otros negocios.
Ningún error ni log de este módulo lleva destinos, enlaces ni tokens.
"""

import uuid
from typing import Any

from turnos_email import ErrorEmail
from turnos_negocio.avisos import nombre_negocio_para_asunto

__all__ = [
    "ErrorEmail",
    "avisar_cambio_al_email_viejo",
    "enviar_confirmacion_al_email_nuevo",
    "enviar_invitacion_al_equipo",
]

CABECERAS_TRANSACCIONAL = {"Auto-Submitted": "auto-generated", "X-Auto-Response-Suppress": "All"}
ASUNTO_CONFIRMACION = "Confirmá tu nuevo email de acceso"
ASUNTO_AVISO = "Cambió el email de acceso de tu cuenta"
ASUNTO_INVITACION = "Te invitaron a sumarte al equipo de {negocio}"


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


def _texto_invitacion(negocio: str, enlace: str) -> str:
    return (
        f"{negocio} te invitó a sumarte a su equipo en Agendemos.\n\n"
        "Para aceptar, abrí este enlace y entrá con tu email y tu contraseña de siempre:\n\n"
        f"{enlace}\n\n"
        "Si no recordás la contraseña o nunca la configuraste, usá «Olvidé mi contraseña» en la pantalla de ingreso y "
        "después volvé a abrir este enlace.\n\n"
        "Hasta que aceptes no vas a tener acceso. Si no esperabas este mensaje, ignoralo."
    )


async def enviar_invitacion_al_equipo(
    correo: Any, destino: str, negocio: str | None, enlace: str, tenant_user_id: uuid.UUID
) -> None:
    """Invita a quien ya confirmó su cuenta a aceptar su pertenencia a `negocio`.

    `ErrorEmail` si el proveedor no lo acepta.

    La clave de idempotencia es nueva en cada llamada: reinvitar tiene que volver a mandar el email."""
    nombre = nombre_negocio_para_asunto(negocio) or "un negocio"  # va al asunto, que es un encabezado
    await correo.enviar(
        destino,
        ASUNTO_INVITACION.format(negocio=nombre),
        _texto_invitacion(nombre, enlace),
        cabeceras=CABECERAS_TRANSACCIONAL,
        clave_idempotencia=f"invitacion-equipo-{tenant_user_id}-{uuid.uuid4()}",
    )
