"""Avisos por email al titular de la cuenta cuando cambia algo que le da acceso: la contraseña, sus factores o un
negocio que se le suma.

Los textos no llevan contraseñas, códigos, secretos ni datos del dispositivo: la persona se entera de que pasó y de qué
hacer si no fue ella. Son de mejor esfuerzo: el cambio ya se hizo, y que el email no salga (sin cliente de email, sin
dirección conocida, el proveedor caído) se deja en el log, sin datos, y no rompe el pedido.
"""

import logging
import uuid
from typing import Any

from turnos_email import ErrorEmail
from turnos_supabase_proxy import ErrorSupabaseAuth

_log = logging.getLogger("turnos_sesion.avisos")

CABECERAS_TRANSACCIONAL = {"Auto-Submitted": "auto-generated", "X-Auto-Response-Suppress": "All"}

CONTRASENA_CAMBIADA = "contrasena_cambiada"
# La de quien administra la plataforma: no tiene a nadie de un negocio a quien avisar.
CONTRASENA_CAMBIADA_PLATAFORMA = "contrasena_cambiada_plataforma"
FACTOR_AGREGADO = "factor_agregado"
FACTOR_ELIMINADO = "factor_eliminado"
SUMADO_A_NEGOCIO = "sumado_a_negocio"

_CAMBIO_DE_CONTRASENA = (
    "La contraseña de tu cuenta de Agendemos se cambió hace un momento. "
    "Las sesiones que ya estaban abiertas no se pueden renovar, pero pueden seguir funcionando hasta una hora más.\n\n"
    "Si fuiste vos, no tenés que hacer nada. Si no fuiste vos, "
)

_AVISOS = {
    CONTRASENA_CAMBIADA: (
        "Cambió la contraseña de tu cuenta",
        _CAMBIO_DE_CONTRASENA + "avisale enseguida a la persona que administra tu negocio o a soporte: alguien puede "
        "tener acceso a tu cuenta.",
    ),
    CONTRASENA_CAMBIADA_PLATAFORMA: (
        "Cambió la contraseña de tu cuenta",
        _CAMBIO_DE_CONTRASENA + "avisale enseguida a soporte: alguien puede tener acceso a tu cuenta.",
    ),
    FACTOR_AGREGADO: (
        "Se agregó un método de verificación a tu cuenta",
        "Se empezó a agregar un nuevo método de verificación en dos pasos (una app de autenticación) a tu cuenta de "
        "Agendemos.\n\n"
        "Si fuiste vos, no tenés que hacer nada. Si no fuiste vos, avisale enseguida a la persona que administra tu "
        "negocio o a soporte: alguien puede tener acceso a tu cuenta.",
    ),
    FACTOR_ELIMINADO: (
        "Se quitó un método de verificación de tu cuenta",
        "Se quitó el método de verificación en dos pasos de tu cuenta de Agendemos. "
        "Las sesiones que ya estaban abiertas no se pueden renovar,"
        " pero pueden seguir funcionando hasta una hora más. "
        "En tu próximo ingreso vas a configurar uno nuevo.\n\n"
        "Si no pediste este cambio, avisale enseguida a la persona que administra tu negocio o a soporte.",
    ),
    SUMADO_A_NEGOCIO: (
        "Te sumaron a un negocio en Agendemos",
        "Tu cuenta de Agendemos quedó como dueña de un negocio más. "
        "Entrá al panel con tu email y tu contraseña de siempre y vas a poder elegirlo. "
        "Si no recordás la contraseña o nunca la configuraste, usá la opción para recuperarla en la pantalla de "
        "ingreso.\n\n"
        "Si no esperabas este mensaje, avisale a soporte.",
    ),
}


async def enviar_aviso(correo: Any, destino: str, tipo: str) -> bool:
    """Manda el aviso `tipo` a `destino`. `True` si el proveedor lo aceptó; nunca lanza por un fallo de envío."""
    asunto, texto = _AVISOS[tipo]
    try:
        await correo.enviar(
            destino,
            asunto,
            texto,
            cabeceras=CABECERAS_TRANSACCIONAL,
            clave_idempotencia=f"aviso-{tipo}-{uuid.uuid4()}",
        )
    except ErrorEmail as e:
        _log.warning("aviso_seguridad_no_enviado", extra={"codigo_error": tipo, "estado": e.estado_http})
        return False
    return True


async def avisar_al_titular(correo: Any, cliente_auth: Any, access_token: str, tipo: str) -> bool:
    """Avisa al email de la cuenta dueña del token. Sin cliente de email, sin dirección o con el proveedor caído, deja
    el motivo en el log y devuelve `False`."""
    if correo is None:
        _log.warning("aviso_seguridad_sin_cliente_de_email", extra={"codigo_error": tipo})
        return False
    try:
        destino = await cliente_auth.email_de_la_cuenta(access_token)
    except ErrorSupabaseAuth:
        _log.warning("aviso_seguridad_sin_direccion", extra={"codigo_error": tipo})
        return False
    return await enviar_aviso(correo, destino, tipo)
