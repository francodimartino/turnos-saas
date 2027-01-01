"""Textos de los avisos al cliente que comparten más de una app (ARCHITECTURE.md §5.4.1).

El aviso de vencimiento lo encolan el job de vencimiento (en SQL, al vencer un turno por tiempo) y el bot y el
dashboard (al liberar un pendiente vencido sobre su horario); lo envían el servicio enviador y el envío inmediato del
bot y del dashboard. Quien envía arma el mensaje acá, así el texto y la plantilla no pueden divergir. El texto lleva
el turno (día, hora local y servicio) pero ningún dato del cliente.

También viven acá los textos de los demás avisos de turno (los que manda el dashboard al aprobar, rechazar,
cancelar o mover, y los de confirmación del bot): el servicio enviador (`enviador_app`, todos los canales) los
renderiza a partir del turno, sin depender de las apps que los encolaron (`mensaje_aviso_turno`). El job de
vencimiento no arma textos: solo encola. El asunto del email de cada plantilla sale de `asunto_aviso_turno`.

Los avisos del cambio de horario al cliente (aprobado, rechazado, vencido) y los avisos al negocio (reserva,
cancelación, movimiento y pedido de aprobación) se arman acá también, con los nombres de plantilla que admite el
CHECK de `notification_outbox`. Los textos fijos no llevan datos del cliente: solo servicio, profesional y horario.
La excepción es el aviso de rechazo,
que agrega el motivo que escribió el negocio (texto libre).
"""

import json
import unicodedata
from datetime import datetime
from typing import Any

from turnos_negocio.reasignacion import (
    ASUNTO_TURNO_REASIGNADO,
    PLANTILLA_TURNO_REASIGNADO,
    mensaje_reasignacion,
)
from turnos_negocio.zona import ZONA_HORARIA

PLANTILLA_VENCIMIENTO = "turno_vencido"

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def mensaje_vencimiento(inicio: datetime, servicio: str) -> str:
    """Texto del aviso de un turno `pending` vencido. Lleva turno y servicio, nunca datos del cliente."""
    local = inicio.astimezone(ZONA_HORARIA)
    cuando = f"{_DIAS[local.weekday()]} {local.day}/{local.month} a las {local:%H:%M}"
    return (
        f"Tu solicitud de turno de {servicio} para el {cuando} venció sin respuesta del negocio y fue cancelada. "
        "Podés volver a reservar cuando quieras."
    )


# --- Textos del dashboard y del bot al cancelar o mover (aprobar y rechazar, solo el dashboard) ----------------------
# Avisos al cliente por un turno cancelado o movido: los encolan el bot, el dashboard y la web de reservas.
PLANTILLA_TURNO_CANCELADO = "turno_cancelado"
PLANTILLA_TURNO_RECHAZADO = "turno_rechazado"
PLANTILLA_TURNO_MOVIDO = "turno_movido"
PLANTILLAS_DASHBOARD = {
    "turno_confirmado": "Tu turno de {servicio} del {cuando} fue confirmado.",
    "turno_rechazado": "Tu solicitud de turno de {servicio} del {cuando} fue rechazada por el negocio.",
    PLANTILLA_TURNO_CANCELADO: "Tu turno de {servicio} del {cuando} fue cancelado.",
    PLANTILLA_TURNO_MOVIDO: "Tu turno de {servicio} fue movido para el {cuando}.",
}

# --- Textos del cambio de horario (al cliente) ---------------------------------------------------------------------
# Con `aprobado` el horario del aviso es el nuevo; con `rechazado` y `vencido`, el que el turno conserva.
PLANTILLA_CAMBIO_HORARIO_APROBADO = "cambio_horario_aprobado"
PLANTILLA_CAMBIO_HORARIO_RECHAZADO = "cambio_horario_rechazado"
PLANTILLA_CAMBIO_HORARIO_VENCIDO = "cambio_horario_vencido"
# El cambio venció y el horario original ya había pasado: el turno se canceló. Lo encola el job de vencimiento (el
# origen es el sistema, no una acción de la persona), así que se entrega por todos los canales verificados. El aviso
# lleva el nombre del negocio y el horario original (`cuando`); sin nombre, "el negocio".
PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO = "cambio_horario_vencido_cancelado"
PLANTILLAS_CAMBIO_HORARIO = {
    PLANTILLA_CAMBIO_HORARIO_APROBADO: (
        "Tu cambio de horario de {servicio} fue aprobado: tu turno quedó para el {cuando}."
    ),
    PLANTILLA_CAMBIO_HORARIO_RECHAZADO: (
        "El negocio no aprobó el cambio de horario de tu turno de {servicio}: sigue para el {cuando}."
    ),
    PLANTILLA_CAMBIO_HORARIO_VENCIDO: (
        "Tu pedido de cambio de horario de {servicio} venció sin respuesta del negocio: "
        "tu turno sigue para el {cuando}."
    ),
    PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO: (
        "Tu pedido de cambio de horario de {servicio} en {negocio} venció sin respuesta y el horario original de tu "
        "turno ({cuando}) ya había pasado: el turno quedó cancelado."
    ),
}

# Sincronización del evento del turno con Google Calendar: va por el mismo outbox pero no es un aviso (no tiene texto).
PLANTILLA_SINCRONIZACION_CALENDARIO = "sincronizacion_calendar"

# --- Textos de los avisos al negocio -------------------------------------------------------------------------------
PLANTILLA_AVISO_NEGOCIO_RESERVA = "aviso_negocio_reserva"
PLANTILLA_AVISO_NEGOCIO_CANCELACION = "aviso_negocio_cancelacion"
PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO = "aviso_negocio_movimiento"
PLANTILLA_AVISO_NEGOCIO_APROBACION = "aviso_negocio_aprobacion"
PLANTILLA_AVISO_NEGOCIO_CAMBIO_VENCIDO_CANCELADO = "aviso_negocio_cambio_vencido_cancelado"
PLANTILLAS_AVISO_NEGOCIO = {
    PLANTILLA_AVISO_NEGOCIO_RESERVA: "Nueva reserva: {servicio} con {profesional}, {cuando}.",
    PLANTILLA_AVISO_NEGOCIO_CANCELACION: "Se canceló un turno de {servicio} con {profesional} del {cuando}.",
    PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO: "Se movió un turno de {servicio} con {profesional}: ahora es el {cuando}.",
    PLANTILLA_AVISO_NEGOCIO_APROBACION: (
        "Hay un turno de {servicio} con {profesional}, {cuando}, pendiente de tu aprobación."
    ),
    PLANTILLA_AVISO_NEGOCIO_CAMBIO_VENCIDO_CANCELADO: (
        "Se canceló un turno de {servicio} con {profesional} del {cuando}: el cambio de horario que pidió la persona "
        "venció sin respuesta y el horario original ya había pasado."
    ),
}

# --- Asuntos del email ---------------------------------------------------------------------------------------------
# Uno por plantilla de cliente y de negocio (un test lo compara con `plantillas_cliente()` y `plantillas_negocio()`).
# El asunto no lleva datos del cliente ni del turno: el detalle va en el cuerpo.
ASUNTOS_AVISO = {
    PLANTILLA_VENCIMIENTO: "Tu solicitud de turno venció",
    "turno_confirmado": "Tu turno fue confirmado",
    "turno_rechazado": "Tu solicitud de turno fue rechazada",
    "turno_cancelado": "Tu turno fue cancelado",
    "turno_movido": "Tu turno fue movido",
    PLANTILLA_CAMBIO_HORARIO_APROBADO: "Tu cambio de horario fue aprobado",
    PLANTILLA_CAMBIO_HORARIO_RECHAZADO: "Tu cambio de horario no fue aprobado",
    PLANTILLA_CAMBIO_HORARIO_VENCIDO: "Tu pedido de cambio de horario venció",
    PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO: "Tu turno fue cancelado: venció tu cambio de horario",
    PLANTILLA_TURNO_REASIGNADO: ASUNTO_TURNO_REASIGNADO,
    PLANTILLA_AVISO_NEGOCIO_RESERVA: "Nueva reserva",
    PLANTILLA_AVISO_NEGOCIO_CANCELACION: "Se canceló un turno",
    PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO: "Se movió un turno",
    PLANTILLA_AVISO_NEGOCIO_APROBACION: "Hay un turno pendiente de aprobación",
    PLANTILLA_AVISO_NEGOCIO_CAMBIO_VENCIDO_CANCELADO: "Se canceló un turno por un cambio de horario vencido",
    "reserva_confirmada": "Tu turno quedó confirmado",
    "reserva_pendiente": "Recibimos tu solicitud de turno",
}

# Largo máximo del nombre del negocio en el asunto (puntos suspensivos incluidos): un nombre enorme no puede inflar el
# encabezado del email ni llevarlo más allá de lo que admite el proveedor.
MAX_NOMBRE_NEGOCIO_ASUNTO = 60


def nombre_negocio_para_asunto(nombre: str | None) -> str:
    """El nombre del negocio listo para el asunto de un email, o "" si no queda nada útil.

    El asunto es un encabezado: un salto de línea permitiría inyectar otros encabezados (p. ej. un `Bcc`). Los saltos
    y demás caracteres de control (categoría `C` de Unicode, y los separadores de línea y de párrafo) se vuelven un
    espacio, salvo los de formato (ancho cero, reordenamiento bidireccional), que se quitan: no se ven y sirven para
    disfrazar un nombre. Los espacios repetidos se unen, y un nombre largo se corta con "…". Los emails de aviso
    son de texto plano (sin HTML), así que `<`, `&` y las comillas no se interpretan y se dejan como están.
    """
    if not nombre:
        return ""
    limpio = []
    for caracter in nombre:
        categoria = unicodedata.category(caracter)
        if categoria == "Cf":
            continue
        limpio.append(" " if categoria in ("Cc", "Zl", "Zp", "Cs", "Co", "Cn") else caracter)
    compacto = " ".join("".join(limpio).split())
    if len(compacto) <= MAX_NOMBRE_NEGOCIO_ASUNTO:
        return compacto
    return compacto[: MAX_NOMBRE_NEGOCIO_ASUNTO - 1].rstrip() + "…"


def asunto_con_negocio(asunto: str, negocio: str | None) -> str:
    """El `asunto` de un aviso seguido del nombre del negocio (`"Tu turno fue confirmado · Peluquería Sol"`).

    Sin nombre útil (ausente, vacío o solo caracteres invisibles) devuelve el asunto sin cambios."""
    nombre = nombre_negocio_para_asunto(negocio)
    return f"{asunto} · {nombre}" if nombre else asunto


# --- Textos del bot (confirmación de la reserva) ---------------------------------------------------------------------
PLANTILLA_RESERVA_CONFIRMADA = "reserva_confirmada"
PLANTILLA_RESERVA_PENDIENTE = "reserva_pendiente"
TEXTO_CONFIRMADO = "Listo, tu turno quedó confirmado."
TEXTO_PENDIENTE = (
    "Recibimos tu solicitud: tu turno queda pendiente de aprobación del negocio. "
    "Si no se aprueba antes del {limite}, se cancela solo."
)


def cuando_dashboard(inicio: datetime) -> str:
    """Fecha y hora numéricas en la zona del negocio (formato del dashboard)."""
    return inicio.astimezone(ZONA_HORARIA).strftime("%d/%m/%Y %H:%M")


def cuando_bot(momento: datetime) -> str:
    """Día, fecha y hora en la zona del negocio (formato del bot)."""
    local = momento.astimezone(ZONA_HORARIA)
    return f"{_DIAS[local.weekday()]} {local:%d/%m} a las {local:%H:%M}"


def asunto_aviso_turno(plantilla: str) -> str | None:
    """Asunto del email de `plantilla`, o `None` si no es un aviso de turno (p. ej. la sincronización de Calendar)."""
    return ASUNTOS_AVISO.get(plantilla)


def parametros_del_aviso(fila: Any) -> dict[str, Any]:
    """Los `params` de una fila del outbox como dict (la base los entrega como texto JSON o ya decodificados)."""
    crudo = fila["params"]
    datos = json.loads(crudo) if isinstance(crudo, str) else crudo
    return datos if isinstance(datos, dict) else {}


def inicio_del_aviso(fila: Any, destino: Any) -> datetime:
    """El inicio con que se encoló el aviso (un turno movido ya no empieza donde empezaba); si falta, el del turno
    (`destino["starts_at"]`, una fila de `resolve_outbox_delivery`)."""
    try:
        return datetime.fromisoformat(str(parametros_del_aviso(fila)["inicio"]))
    except (KeyError, ValueError):
        return destino["starts_at"]


def plantillas_conocidas() -> frozenset[str]:
    """Plantillas de turno que no son de cambio de horario ni del negocio: las del CHECK del outbox
    sin las de cambio."""
    return frozenset(
        {PLANTILLA_VENCIMIENTO, PLANTILLA_RESERVA_CONFIRMADA, PLANTILLA_RESERVA_PENDIENTE, *PLANTILLAS_DASHBOARD}
    ) | {PLANTILLA_TURNO_REASIGNADO}


def plantillas_cliente() -> frozenset[str]:
    """Todas las plantillas de aviso al cliente que admite la base (las de turno y las de cambio de horario)."""
    return plantillas_conocidas() | frozenset(PLANTILLAS_CAMBIO_HORARIO)


def plantillas_negocio() -> frozenset[str]:
    """Plantillas de aviso al negocio por un turno (la sincronización de Calendar no es un aviso: no está acá)."""
    return frozenset(PLANTILLAS_AVISO_NEGOCIO)


def con_motivo_de_rechazo(texto: str, motivo: str | None) -> str:
    """El aviso de rechazo seguido del motivo que escribió el negocio, si lo hay.

    Es texto plano en todos los canales (el email va sin HTML y Telegram sin `parse_mode`): nada del motivo se
    interpreta, así que no se transforma.
    """
    return f"{texto}\nMotivo del negocio: {motivo}" if motivo else texto


def mensaje_aviso_turno(
    plantilla: str,
    *,
    servicio: str,
    profesional: str | None,
    inicio: datetime,
    vence: datetime | None = None,
    negocio: str | None = None,
    motivo: str | None = None,
) -> str | None:
    """Texto del aviso de `plantilla` para un turno, o `None` si la plantilla no es de turnos.

    `inicio` es el del aviso (el que se encoló), `vence` el límite de aprobación de un turno pendiente y `negocio` el
    nombre del negocio (lo usa el aviso de un cambio vencido con el turno cancelado; sin él dice "el negocio").
    `motivo` es el del rechazo y solo lo lleva el aviso `turno_rechazado`.
    Reproduce los textos que mandan el dashboard y el bot en el envío inmediato y arma los del cambio de horario y
    los del negocio (en esos, un `profesional` ausente se dice "el profesional"); nunca lleva datos del cliente.
    """
    if plantilla == PLANTILLA_TURNO_REASIGNADO:
        return mensaje_reasignacion(inicio=inicio, profesional=profesional, negocio=negocio)
    if plantilla == PLANTILLA_VENCIMIENTO:
        return mensaje_vencimiento(inicio, servicio)
    if plantilla in PLANTILLAS_DASHBOARD:
        texto = PLANTILLAS_DASHBOARD[plantilla].format(servicio=servicio, cuando=cuando_dashboard(inicio))
        return con_motivo_de_rechazo(texto, motivo) if plantilla == PLANTILLA_TURNO_RECHAZADO else texto
    if plantilla in PLANTILLAS_CAMBIO_HORARIO:
        return PLANTILLAS_CAMBIO_HORARIO[plantilla].format(
            servicio=servicio, cuando=cuando_dashboard(inicio), negocio=negocio or "el negocio"
        )
    if plantilla in PLANTILLAS_AVISO_NEGOCIO:
        return PLANTILLAS_AVISO_NEGOCIO[plantilla].format(
            servicio=servicio, profesional=profesional or "el profesional", cuando=cuando_bot(inicio)
        )
    if plantilla in (PLANTILLA_RESERVA_CONFIRMADA, PLANTILLA_RESERVA_PENDIENTE):
        detalle = f"{servicio} con {profesional or 'el profesional'}, {cuando_bot(inicio)}."
        if plantilla == PLANTILLA_RESERVA_CONFIRMADA:
            return TEXTO_CONFIRMADO + "\n" + detalle
        return TEXTO_PENDIENTE.format(limite=cuando_bot(vence or inicio)) + "\n" + detalle
    return None
