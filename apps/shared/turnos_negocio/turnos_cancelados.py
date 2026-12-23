"""Aviso agrupado de cancelación: un solo mensaje al cliente con la lista de sus turnos cancelados.

Cuando un pedido cancela varios turnos de una misma persona, ella recibe un único aviso (por cada canal verificado)
en lugar de uno por turno. Sigue siendo la plantilla `turno_cancelado` del outbox: lo que cambia es que los `params`
llevan la lista de turnos. Con un solo turno el aviso es el individual de siempre.

Formato compacto de los `params` (el tope de la tabla es de 4000 caracteres y el pedido en bloque llega a 50 turnos):

- `servicios`: nombres de servicio sin repetir, cada uno acotado a `MAX_CARACTERES_SERVICIO`.
- `turnos`: pares `[inicio en segundos desde 1970 (UTC), posición del servicio en `servicios`]`.

El texto es plano en todos los canales (email y Telegram no interpretan marcado), así que "escapar" es quitar lo que
no es texto visible: los caracteres de control y de formato del nombre del servicio, que podrían partir una línea o
disfrazar el texto. Nada del cliente (nombre, teléfono, email) entra al aviso ni a los `params`.

Todo dato inválido lanza `TurnosCanceladosInvalidos` con su `codigo`; nunca otra excepción.
"""

import json
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from turnos_negocio.zona import ZONA_HORARIA

MAX_TURNOS_AGRUPADOS = 50  # el tope de turnos que cancela un pedido en bloque
MAX_CARACTERES_SERVICIO = 40
MAX_CARACTERES_PARAMS = 4000  # el CHECK de `notification_outbox.params`
LIMITE_MENSAJE = 4096  # el menor de los canales (Telegram); el email admite más
ASUNTO_TURNOS_CANCELADOS = "Tus turnos fueron cancelados"
_RESERVA_PARAMS_BASE = 200  # lo que ocupan `booking_id`, `inicio` y las claves, con holgura
_UTC = timezone.utc  # noqa: UP017


class TurnosCanceladosInvalidos(ValueError):
    """La lista de turnos del aviso no es válida. `codigo` identifica el motivo."""

    codigo = "turnos_cancelados_invalidos"


class SinTurnosCancelados(TurnosCanceladosInvalidos):
    codigo = "sin_turnos"


class DemasiadosTurnosCancelados(TurnosCanceladosInvalidos):
    codigo = "demasiados_turnos"


class TurnoCanceladoSinZona(TurnosCanceladosInvalidos):
    codigo = "inicio_sin_zona"


class ServicioDeTurnoInvalido(TurnosCanceladosInvalidos):
    codigo = "servicio_invalido"


class ParamsDeTurnosDemasiadoGrandes(TurnosCanceladosInvalidos):
    codigo = "params_demasiado_grandes"


class LimiteDeMensajeInvalido(TurnosCanceladosInvalidos):
    codigo = "limite_invalido"


@dataclass(frozen=True)
class TurnoCancelado:
    """Un turno de la lista: cuándo era (con zona horaria) y de qué servicio."""

    inicio: datetime
    servicio: str


def servicio_para_aviso(servicio: object) -> str:
    """El nombre del servicio listo para una línea del aviso: sin saltos ni caracteres de control o de formato, con
    los espacios unidos y acotado a `MAX_CARACTERES_SERVICIO` (con "…" si se recorta)."""
    if not isinstance(servicio, str):
        raise ServicioDeTurnoInvalido("el servicio del turno debe ser un texto")
    limpio = []
    for caracter in servicio:
        categoria = unicodedata.category(caracter)
        if categoria == "Cf":
            continue
        limpio.append(" " if categoria in ("Cc", "Zl", "Zp", "Cs", "Co", "Cn") else caracter)
    compacto = " ".join("".join(limpio).split())
    if not compacto:
        raise ServicioDeTurnoInvalido("el servicio del turno quedó vacío")
    if len(compacto) <= MAX_CARACTERES_SERVICIO:
        return compacto
    return compacto[: MAX_CARACTERES_SERVICIO - 1].rstrip() + "…"


def normalizar_turnos(turnos: Iterable[TurnoCancelado]) -> tuple[TurnoCancelado, ...]:
    """Los turnos ordenados por inicio y servicio, con el servicio limpio y el inicio en UTC a la precisión del segundo.

    Dos turnos distintos con el mismo inicio y el mismo servicio (dos personas, o dos profesionales) cuentan como dos:
    el aviso dice cuántos turnos se cancelaron. Lanza `SinTurnosCancelados` si no hay ninguno y
    `DemasiadosTurnosCancelados` si pasan de `MAX_TURNOS_AGRUPADOS`.
    """
    lista: list[tuple[int, str]] = []
    for turno in turnos:
        inicio = turno.inicio
        if not isinstance(inicio, datetime) or inicio.tzinfo is None or inicio.utcoffset() is None:
            raise TurnoCanceladoSinZona("el inicio de cada turno del aviso debe llevar zona horaria")
        lista.append((int(inicio.timestamp()), servicio_para_aviso(turno.servicio)))
    if not lista:
        raise SinTurnosCancelados("el aviso agrupado necesita al menos un turno")
    if len(lista) > MAX_TURNOS_AGRUPADOS:
        raise DemasiadosTurnosCancelados(f"el aviso agrupado admite hasta {MAX_TURNOS_AGRUPADOS} turnos")
    return tuple(TurnoCancelado(datetime.fromtimestamp(seg, _UTC), servicio) for seg, servicio in sorted(lista))


def params_de_turnos_cancelados(turnos: Iterable[TurnoCancelado]) -> dict[str, Any]:
    """Los campos `servicios` y `turnos` que se suman a los `params` del aviso (formato compacto del módulo).

    Lanza `ParamsDeTurnosDemasiadoGrandes` si, con los demás campos, no entrarían en el tope de la tabla."""
    ordenados = normalizar_turnos(turnos)
    servicios: list[str] = []
    pares: list[list[int]] = []
    for turno in ordenados:
        if turno.servicio not in servicios:
            servicios.append(turno.servicio)
        pares.append([int(turno.inicio.timestamp()), servicios.index(turno.servicio)])
    campos = {"servicios": servicios, "turnos": pares}
    if len(json.dumps(campos, ensure_ascii=False)) + _RESERVA_PARAMS_BASE > MAX_CARACTERES_PARAMS:
        raise ParamsDeTurnosDemasiadoGrandes("la lista de turnos no entra en los params del aviso")
    return campos


def turnos_de_params(
    servicios: Sequence[str] | None, turnos: Sequence[Sequence[int]] | None
) -> tuple[TurnoCancelado, ...] | None:
    """La lista de turnos de los `params` de un aviso, o `None` si el aviso no es agrupado (sin `turnos`).

    Un `servicios` ausente o una posición fuera de lista lanzan `TurnosCanceladosInvalidos`."""
    if turnos is None:
        return None
    if servicios is None or not turnos:
        raise SinTurnosCancelados("el aviso agrupado no trae turnos")
    lista: list[TurnoCancelado] = []
    for par in turnos:
        if len(par) != 2:
            raise TurnosCanceladosInvalidos("cada turno del aviso lleva su inicio y su servicio")
        segundos, posicion = par
        if not 0 <= posicion < len(servicios):
            raise ServicioDeTurnoInvalido("el servicio de un turno no está en la lista")
        try:
            inicio = datetime.fromtimestamp(segundos, _UTC)
        except (OverflowError, OSError, ValueError):
            raise TurnosCanceladosInvalidos("el inicio de un turno del aviso no es una fecha") from None
        lista.append(TurnoCancelado(inicio, servicios[posicion]))
    return normalizar_turnos(lista)


def _cuando(inicio: datetime) -> str:
    return inicio.astimezone(ZONA_HORARIA).strftime("%d/%m/%Y %H:%M")


def mensaje_turnos_cancelados(turnos: Iterable[TurnoCancelado], *, limite: int = LIMITE_MENSAJE) -> str:
    """Texto del aviso de cancelación de uno o más turnos de una persona, en español.

    Con uno solo es el aviso individual de siempre. Con varios, un encabezado con la cantidad y una línea por turno
    (fecha, hora y servicio), del más próximo al más lejano. Si la lista no entra en `limite` caracteres, se cortan las
    líneas que sobran y el último renglón lo dice ("y N más"): nunca se recorta en silencio. El texto es plano.
    """
    if not isinstance(limite, int) or isinstance(limite, bool) or limite < 200:
        raise LimiteDeMensajeInvalido("el límite del mensaje debe ser un entero de al menos 200 caracteres")
    ordenados = normalizar_turnos(turnos)
    if len(ordenados) == 1:
        unico = ordenados[0]
        return f"Tu turno de {unico.servicio} del {_cuando(unico.inicio)} fue cancelado."
    encabezado = f"Se cancelaron tus {len(ordenados)} turnos:"
    lineas = [f"- {_cuando(t.inicio)}: {t.servicio}" for t in ordenados]
    for incluidas in range(len(lineas), -1, -1):
        resto = len(lineas) - incluidas
        cuerpo = list(lineas[:incluidas])
        if resto:
            cuerpo.append(f"... y {resto} más que no entran en este mensaje. Consultá con el negocio.")
        texto = "\n".join([encabezado, *cuerpo])
        if len(texto) <= limite:
            return texto
    return encabezado  # inalcanzable con un límite de al menos 200 caracteres
