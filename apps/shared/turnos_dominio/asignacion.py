"""Turnos sin profesional elegido ("cualquiera") y horarios cercanos a uno ocupado: la regla, una sola para todos.

  candidatos_para_asignar  quiénes están libres en un horario, en el orden en que hay que intentar darles el turno
  buscar_alternativas      hasta tres horarios libres cercanos a uno que se pidió y no está

Regla de reparto (`ordenar_por_carga`): entre los libres, va primero quien tiene menos turnos no cancelados ese día, en
la zona del negocio (un pendiente ya vencido no cuenta, como tampoco ocupa); el empate se resuelve por id, así que la
misma agenda da siempre el mismo resultado.

La garantía contra la doble reserva sigue siendo la exclusión de superposición de `bookings`: quien escribe intenta con
los candidatos en orden y, si el alta de uno choca (`crear_turno` devuelve `None`), sigue con el siguiente. El lock por
(negocio, día) de `candidatos_para_asignar` hace que dos repartos simultáneos pasen de a uno, así el segundo cuenta el
turno del primero.

Sin FastAPI ni ningún canal. `conn` es la de la transacción del negocio; las consultas no dependen de cuántos
profesionales haya (ARCHITECTURE.md §7.1).
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from turnos_negocio import ZONA_HORARIA

from turnos_dominio.consulta import calcular_huecos_por_profesional
from turnos_dominio.huecos import Ventana

MAX_ALTERNATIVAS = 3

SQL_BLOQUEAR_DIA = (
    "select pg_advisory_xact_lock(hashtextextended('turnos_asignacion:' || $1::text || ':' || $2::text, 0))"
)

# Turnos que cuentan para el reparto, por profesional y día del calendario del negocio (`$5`), entre `$3` y `$4`.
SQL_CARGA = """
select professional_id, (lower(time_range) at time zone $5)::date as dia, count(*) as turnos
from public.bookings
where tenant_id = $1 and professional_id = any($2::uuid[]) and status <> 'cancelled'
  and not (status = 'pending' and pending_expires_at <= now())
  and time_range && tstzrange($3, $4) and lower(time_range) >= $3 and lower(time_range) < $4
group by 1, 2
"""


@dataclass(frozen=True)
class Alternativa:
    """Un horario libre que se puede ofrecer en lugar del pedido, con quién lo atendería."""

    inicio: datetime
    fin: datetime
    profesional_id: uuid.UUID


@dataclass(frozen=True)
class Alternativas:
    """Los horarios que se ofrecen. `de_otros`: se había elegido un profesional, no tiene ningún horario libre y los que
    van son de otros: quien los muestra lo tiene que decir, para que la persona elija."""

    horarios: tuple[Alternativa, ...] = ()
    de_otros: bool = False


def ordenar_por_carga(libres: Iterable[uuid.UUID], carga: Mapping[uuid.UUID, int]) -> list[uuid.UUID]:
    """Los profesionales libres, del que tiene menos turnos al que tiene más; el empate, por id."""
    return sorted(libres, key=lambda p: (carga.get(p, 0), str(p)))


def _medianoche(dia: date) -> datetime:
    return datetime.combine(dia, time.min, tzinfo=ZONA_HORARIA)


def _dia_de(instante: datetime) -> date:
    return instante.astimezone(ZONA_HORARIA).date()


async def _carga_por_dia(
    conn: Any, tenant_id: uuid.UUID, profesionales: Sequence[uuid.UUID], dias: Iterable[date]
) -> dict[date, dict[uuid.UUID, int]]:
    ordenados = sorted(dias)
    filas = await conn.fetch(
        SQL_CARGA,
        tenant_id,
        list(profesionales),
        _medianoche(ordenados[0]),
        _medianoche(ordenados[-1] + timedelta(days=1)),
        str(ZONA_HORARIA),
    )
    carga: dict[date, dict[uuid.UUID, int]] = {}
    for f in filas:
        carga.setdefault(f["dia"], {})[f["professional_id"]] = f["turnos"]
    return carga


async def candidatos_para_asignar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    servicio_id: uuid.UUID,
    profesionales: Sequence[uuid.UUID],
    inicio: datetime,
    duracion_minutos: int,
    no_antes_de: datetime | None = None,
) -> list[uuid.UUID]:
    """De `profesionales`, los que tienen libre `[inicio, inicio + duracion)`, en el orden de la regla de reparto.

    Toma el lock por (negocio, día) hasta el fin de la transacción: hay que llamarla antes de escribir y de tomar
    cualquier lock del alta. `profesionales` son los que el canal acepta (la web, solo los reservables por ella).
    """
    dia = _dia_de(inicio)
    await conn.execute(SQL_BLOQUEAR_DIA, str(tenant_id), dia.isoformat())
    huecos = await calcular_huecos_por_profesional(
        conn,
        profesionales,
        servicio_id,
        Ventana(inicio, inicio + timedelta(minutes=duracion_minutos)),
        no_antes_de=no_antes_de,
        duracion_minutos=duracion_minutos,
    )
    libres = [p for p, ventanas in huecos.items() if any(v.inicio == inicio for v in ventanas)]
    if not libres:
        return []
    carga = await _carga_por_dia(conn, tenant_id, libres, [dia])
    return ordenar_por_carga(libres, carga.get(dia, {}))


def _tramos(desde: date, hasta: date) -> Iterable[tuple[date, date]]:
    """`[desde, hasta]` partido en tramos que se duplican (1, 7, 14, 28... días): casi siempre alcanza con el primero o
    el segundo, sin calcular meses de agenda de entrada."""
    dias = 1
    while desde <= hasta:
        fin = min(desde + timedelta(days=dias - 1), hasta)
        yield desde, fin
        desde = fin + timedelta(days=1)
        dias = 7 if dias == 1 else dias * 2


async def _mas_cercanos(
    conn: Any,
    profesionales: Sequence[uuid.UUID],
    servicio_id: uuid.UUID,
    deseado: datetime,
    ultimo_dia: date,
    *,
    no_antes_de: datetime,
    excluir_turno: uuid.UUID | None,
    excluir_inicio: datetime | None,
    duracion_minutos: int | None,
    maximo: int,
) -> list[tuple[Ventana, list[uuid.UUID]]]:
    """Los `maximo` horarios en que alguno de `profesionales` está libre, con quiénes: por día desde el pedido y, dentro
    de cada día, por cercanía a la hora pedida (a igual distancia, el más temprano)."""
    if not profesionales:
        return []

    def orden(ventana: Ventana) -> tuple:
        return (_dia_de(ventana.inicio), abs(ventana.inicio - deseado), ventana.inicio)

    elegidos: list[tuple[Ventana, list[uuid.UUID]]] = []
    for desde, hasta in _tramos(_dia_de(deseado), ultimo_dia):
        huecos = await calcular_huecos_por_profesional(
            conn,
            profesionales,
            servicio_id,
            Ventana(_medianoche(desde), _medianoche(hasta + timedelta(days=1))),
            no_antes_de=no_antes_de,
            excluir_turno=excluir_turno,
            duracion_minutos=duracion_minutos,
        )
        libres: dict[Ventana, list[uuid.UUID]] = {}
        for profesional, ventanas in huecos.items():
            for ventana in ventanas:
                if ventana.inicio != excluir_inicio:
                    libres.setdefault(ventana, []).append(profesional)
        elegidos += [(v, libres[v]) for v in sorted(libres, key=orden)[: maximo - len(elegidos)]]
        if len(elegidos) == maximo:
            break
    return elegidos


async def buscar_alternativas(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    servicio_id: uuid.UUID,
    profesionales: Sequence[uuid.UUID],
    deseado: datetime,
    no_antes_de: datetime,
    ultimo_dia: date,
    preferido: uuid.UUID | None = None,
    excluir_turno: uuid.UUID | None = None,
    excluir_inicio: datetime | None = None,
    duracion_minutos: int | None = None,
    maximo: int = MAX_ALTERNATIVAS,
) -> Alternativas:
    """Hasta `maximo` horarios libres del servicio cercanos a `deseado`, uno por horario.

    Primero los del mismo día, por cercanía a la hora pedida, y después los de los días siguientes en orden, hasta
    `ultimo_dia` (el último reservable) y nunca antes de `no_antes_de` (anticipación mínima).

    `preferido` es el profesional que la persona eligió y se respeta: se ofrecen solo sus horarios, aunque sean menos de
    `maximo`. Recién si no tiene ninguno en todo ese rango se ofrecen los de los otros, con `de_otros` verdadero. Sin
    `preferido` ("cualquiera") se combinan todos y cada horario va a quien corresponda por la regla de reparto de ese
    día. `excluir_turno`, `excluir_inicio` y `duracion_minutos` son para mover un turno: él no cuenta como ocupado, su
    horario actual no se ofrece y el horario nuevo dura lo que dura él.
    """
    filtros: dict[str, Any] = {
        "no_antes_de": no_antes_de,
        "excluir_turno": excluir_turno,
        "excluir_inicio": excluir_inicio,
        "duracion_minutos": duracion_minutos,
        "maximo": maximo,
    }
    if preferido is not None:
        propios = await _mas_cercanos(conn, [preferido], servicio_id, deseado, ultimo_dia, **filtros)
        if propios:
            return Alternativas(tuple(Alternativa(v.inicio, v.fin, preferido) for v, _ in propios))
        profesionales = [p for p in profesionales if p != preferido]
    elegidos = await _mas_cercanos(conn, profesionales, servicio_id, deseado, ultimo_dia, **filtros)
    if not elegidos:
        return Alternativas()
    carga = await _carga_por_dia(
        conn,
        tenant_id,
        sorted({p for _, libres in elegidos for p in libres}, key=str),
        {_dia_de(v.inicio) for v, _ in elegidos},
    )
    return Alternativas(
        tuple(
            Alternativa(v.inicio, v.fin, ordenar_por_carga(libres, carga.get(_dia_de(v.inicio), {}))[0])
            for v, libres in elegidos
        ),
        de_otros=preferido is not None,
    )
