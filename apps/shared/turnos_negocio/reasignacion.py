"""El aviso al cliente cuyo turno pasó a otra persona del negocio. Nunca dice por qué."""

from datetime import datetime

from turnos_negocio.zona import ZONA_HORARIA

PLANTILLA_TURNO_REASIGNADO = "turno_reasignado"
ASUNTO_TURNO_REASIGNADO = "Tu turno ahora es con otra persona"

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def _del_dia(inicio: datetime) -> str:
    """ "del martes 5 a las 15" (o "a las 15:30"), en la zona del negocio."""
    local = inicio.astimezone(ZONA_HORARIA)
    hora = f"{local.hour}" if local.minute == 0 else f"{local.hour}:{local.minute:02d}"
    return f"del {_DIAS[local.weekday()]} {local.day} a las {hora}"


def mensaje_reasignacion(
    *,
    inicio: datetime,
    profesional: str | None,
    anterior: str | None = None,
    anterior_activo: bool = True,
    negocio: str | None = None,
    enlace: str | None = None,
) -> str:
    """El texto del aviso. "Ya no atiende" solo si la persona anterior dejó de atender; sin dirección pública no hay
    enlace y se pide hablar con el negocio."""
    partes = []
    if anterior and not anterior_activo:
        partes.append(f"{anterior} ya no atiende en {negocio or 'el local'}.")
    partes.append(f"Tu turno {_del_dia(inicio)} ahora es con {profesional or 'otra persona'}.")
    if enlace:
        partes.append(f"Si preferís otra cosa, podés cambiarlo o cancelarlo acá: {enlace}")
    else:
        partes.append("Si preferís otra cosa, comunicate con el local.")
    return " ".join(partes)
