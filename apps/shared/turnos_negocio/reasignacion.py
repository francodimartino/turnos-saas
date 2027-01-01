"""El aviso al cliente cuyo turno pasó a otra persona del negocio, por email y por Telegram. Nunca dice por qué.

Son texto plano. Todo lo que escribió una persona entra limpio, en una línea y acotado (`turnos_negocio.texto`).
"""

from datetime import datetime

from turnos_negocio.texto import nombre_negocio_para_asunto as _acotado
from turnos_negocio.texto import saludo
from turnos_negocio.zona import ZONA_HORARIA

PLANTILLA_TURNO_REASIGNADO = "turno_reasignado"
# Sin los datos del turno (quien manda sin ellos): el asunto normal es `asunto_reasignacion`.
ASUNTO_TURNO_REASIGNADO = "Tu turno ahora es con otra persona"
MAX_NOMBRE_EN_SALUDO = 40

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def _local(inicio: datetime) -> datetime:
    return inicio.astimezone(ZONA_HORARIA)


def _dia(inicio: datetime) -> str:
    """ "martes 5", en la zona del negocio."""
    local = _local(inicio)
    return f"{_DIAS[local.weekday()]} {local.day}"


def asunto_reasignacion(*, inicio: datetime, profesional: str | None, negocio: str | None = None) -> str:
    """El asunto del email. Es un encabezado: los nombres van sin saltos de línea y acotados."""
    local = _acotado(negocio)
    frase = f"tu turno del {_dia(inicio)} ahora es con {_acotado(profesional) or 'otra persona'}"
    return f"{local}: {frase}" if local else frase[0].upper() + frase[1:]


def _ya_no_atiende(anterior: str | None, anterior_activo: bool, negocio: str | None) -> str | None:
    nombre = _acotado(anterior)
    if not nombre or anterior_activo:  # "ya no atiende" solo si dejó de atender
        return None
    return f"{nombre} ya no atiende en {_acotado(negocio) or 'el local'}."


def mensaje_reasignacion(
    *,
    inicio: datetime,
    profesional: str | None,
    servicio: str | None = None,
    cliente: str | None = None,
    anterior: str | None = None,
    anterior_activo: bool = True,
    negocio: str | None = None,
    enlace: str | None = None,
    en_plazo: bool = True,
) -> str:
    """El texto del aviso por Telegram. `en_plazo`: todavía se puede cambiar online. Sin dirección pública no hay
    enlace y se pide hablar con el negocio."""
    del_servicio = _acotado(servicio)
    partes = [saludo(cliente, MAX_NOMBRE_EN_SALUDO), _ya_no_atiende(anterior, anterior_activo, negocio)]
    partes.append(
        f"Tu turno del {_dia(inicio)} a las {_local(inicio):%H:%M}"
        + (f" ({del_servicio})" if del_servicio else "")
        + f" ahora es con {_acotado(profesional) or 'otra persona'}."
    )
    if not en_plazo:
        partes.append("Si no te sirve, escribile al local.")
    elif enlace:
        partes.append(f"Si preferís otra cosa, podés cambiarlo o cancelarlo acá: {enlace}")
    else:
        partes.append("Si preferís otra cosa, comunicate con el local.")
    texto = " ".join(p for p in partes if p)
    # fuera de plazo el enlace sirve para ver el turno
    return f"{texto}\nVer mi turno: {enlace}" if enlace and not en_plazo else texto


def email_reasignacion(
    *,
    inicio: datetime,
    profesional: str | None,
    servicio: str | None = None,
    cliente: str | None = None,
    anterior: str | None = None,
    anterior_activo: bool = True,
    negocio: str | None = None,
    enlace: str | None = None,
    en_plazo: bool = True,
) -> str:
    """El cuerpo del email, con el enlace al turno al final."""
    local = _local(inicio)
    del_servicio = _acotado(servicio)
    turno = (
        f"Tu turno del {_dia(inicio)} de {_MESES[local.month - 1]} a las {local:%H:%M} ahora es con "
        f"{_acotado(profesional) or 'otra persona'}. "
        + (f"El servicio ({del_servicio}), el día" if del_servicio else "El día")
        + " y la hora no cambian."
    )
    ya_no = _ya_no_atiende(anterior, anterior_activo, negocio)
    if not en_plazo:
        cierre = "Si no te sirve, escribile al local."
    elif enlace:
        cierre = "Si preferís otra cosa, podés cambiarlo o cancelarlo."
    else:
        cierre = "Si preferís otra cosa, comunicate con el local."
    lineas = [saludo(cliente, MAX_NOMBRE_EN_SALUDO), f"{ya_no} {turno}" if ya_no else turno, cierre]
    if enlace:
        lineas.append(f"Ver mi turno: {enlace}")
    return "\n".join(lineas)
