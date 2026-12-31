"""Reglas puras de la pantalla Hoy (ARCHITECTURE.md §7.1): la ocupación media hora a media hora y el titular del día.

Sin base ni FastAPI. Todo se mide en minutos desde la medianoche del día en la zona del negocio.

- **Disponible** de un profesional: su horario sin lo bloqueado. **Reservado:** lo que sus turnos ocupan de ese horario.
  Un turno fuera de horario se ve en la onda, pero no cuenta en la ocupación.
- **Media hora:** ocupados son los profesionales con algún turno en ella; activos, los que tienen disponible o turno.
  El nivel es `alta` desde dos tercios; sin activos no hay nivel.
- **Mitades:** se cortan en el medio del horario del local (primera apertura y último cierre de las reglas). Una mitad
  está llena desde dos tercios de ocupación; si una no tiene nada disponible, vale lo que diga la otra.
- **{hora}:** la media hora en que empieza el tramo del nivel que anuncia el titular para la segunda mitad.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

ALTA, BAJA = "alta", "baja"
MEDIA_HORA = 30
_DIA = 24 * 60

Intervalo = tuple[datetime, datetime]


@dataclass(frozen=True)
class Jornada:
    """Un profesional en el día, como conjuntos de minutos."""

    atencion: set[int]
    disponible: set[int]
    ocupado: set[int]


@dataclass(frozen=True)
class MediaHora:
    inicio: int
    fin: int
    ocupados: int
    activos: int
    nivel: str | None


@dataclass(frozen=True)
class Titular:
    situacion: str
    linea1: str
    linea2: str
    hora: int | None = None


def minutos(inicio_dia: datetime, intervalos: Iterable[Intervalo]) -> set[int]:
    """Los minutos del día que cubren los intervalos, recortados de 00:00 a 24:00."""
    cubiertos: set[int] = set()
    for desde, hasta in intervalos:
        primero = int((desde - inicio_dia).total_seconds() // 60)
        ultimo = int((hasta - inicio_dia).total_seconds() // 60)
        cubiertos.update(range(max(primero, 0), min(ultimo, _DIA)))
    return cubiertos


def jornada(
    inicio_dia: datetime,
    *,
    ventanas: Iterable[Intervalo],
    libres: Iterable[Intervalo],
    turnos: Iterable[Intervalo],
    propuestos: Iterable[Intervalo],
) -> Jornada:
    """`libres` son las `ventanas` sin turnos, bloqueos ni horarios propuestos por un cambio pendiente: lo disponible
    es eso más lo que los turnos y las propuestas ocupan del horario."""
    atencion = minutos(inicio_dia, ventanas)
    ocupado = minutos(inicio_dia, turnos)
    disponible = minutos(inicio_dia, libres) | (atencion & (ocupado | minutos(inicio_dia, propuestos)))
    return Jornada(atencion, disponible, ocupado)


def medias_horas(jornadas: Sequence[Jornada], apertura: int, cierre: int) -> list[MediaHora]:
    """Una por cada media hora que toque [apertura, cierre)."""
    medias: list[MediaHora] = []
    for inicio in range(apertura - apertura % MEDIA_HORA, cierre, MEDIA_HORA):
        tramo = range(inicio, inicio + MEDIA_HORA)
        ocupados = sum(1 for j in jornadas if not j.ocupado.isdisjoint(tramo))
        activos = sum(1 for j in jornadas if not (j.ocupado.isdisjoint(tramo) and j.disponible.isdisjoint(tramo)))
        nivel = None if not activos else ALTA if ocupados * 3 >= activos * 2 else BAJA
        medias.append(MediaHora(inicio, inicio + MEDIA_HORA, ocupados, activos, nivel))
    return medias


def hora_de_12(minuto: int) -> str:
    """ "las 2", "las 9:30", "la 1"."""
    horas, resto = divmod(minuto, 60)
    horas = horas % 12 or 12
    articulo = "la" if horas == 1 else "las"
    return f"{articulo} {horas}" + (f":{resto:02d}" if resto else "")


def _ocupacion(jornadas: Sequence[Jornada], desde: int, hasta: int) -> tuple[int, int]:
    """(reservados, disponibles) en minutos de [desde, hasta), sumando profesionales."""
    tramo = set(range(desde, hasta))
    disponibles = sum(len(j.disponible & tramo) for j in jornadas)
    reservados = sum(len(j.ocupado & j.disponible & j.atencion & tramo) for j in jornadas)
    return reservados, disponibles


def _llena(ocupacion: tuple[int, int]) -> bool:
    reservados, disponibles = ocupacion
    return reservados * 3 >= disponibles * 2


def _empieza_el_tramo(medias: Sequence[MediaHora], mitad: int, nivel: str) -> int:
    """Dónde empieza el tramo de `nivel` que llega a la mitad o, si ahí todavía no empezó, el primero después."""
    con_nivel = [m for m in medias if m.nivel is not None]
    desde_la_mitad = next((i for i, m in enumerate(con_nivel) if m.inicio >= mitad), len(con_nivel))
    if desde_la_mitad < len(con_nivel) and con_nivel[desde_la_mitad].nivel == nivel:
        i = desde_la_mitad
        while i and con_nivel[i - 1].nivel == nivel:
            i -= 1
        if i:
            return con_nivel[i].inicio
    else:
        for media in con_nivel[desde_la_mitad:]:
            if media.nivel == nivel:
                return media.inicio
    return mitad - mitad % MEDIA_HORA


def titular(jornadas: Sequence[Jornada], turnos: int, *, cerrado: bool = False) -> Titular:
    """Los siete textos, evaluados en este orden: sin turnos (con el local abierto o cerrado), todo lleno, todo flojo,
    mitades distintas, parejo. Cerrado y con turnos se titula como cualquier día."""
    if not turnos:
        if cerrado:
            return Titular("cerrado", "Hoy no abrís.", "A descansar.")
        return Titular("sin_turnos", "Agenda en blanco.", "Todavía no entró nadie.")
    parejo = Titular("parejo", f"Hoy tenés {turnos} {'turno' if turnos == 1 else 'turnos'}.", "Vas bien.")
    atencion: set[int] = set().union(*(j.atencion for j in jornadas))
    if not atencion:
        return parejo
    apertura, cierre = min(atencion), max(atencion) + 1
    mitad = (apertura + cierre) // 2
    manana, tarde = _ocupacion(jornadas, apertura, mitad), _ocupacion(jornadas, mitad, cierre)
    reservados, disponibles = manana[0] + tarde[0], manana[1] + tarde[1]
    if not disponibles:
        return parejo
    manana_llena = _llena(manana if manana[1] else tarde)
    tarde_llena = _llena(tarde if tarde[1] else manana)
    if manana_llena and tarde_llena:
        return Titular("todo_lleno", "Hoy no entra", "ni un alfiler.")
    if reservados * 3 < disponibles:
        return Titular("todo_flojo", "Día tranqui.", "Hay lugar para llenar.")
    if manana_llena == tarde_llena:
        return parejo
    hora = _empieza_el_tramo(medias_horas(jornadas, apertura, cierre), mitad, ALTA if tarde_llena else BAJA)
    if tarde_llena:
        return Titular("tranqui_a_full", f"Tranqui hasta {hora_de_12(hora)}.", "Después, a full.", hora)
    return Titular("a_full_a_tranqui", f"A full hasta {hora_de_12(hora)}.", "Después, aflojás.", hora)
