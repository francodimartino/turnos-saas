"""Lectura de la base para el cálculo de huecos. Corre como `bot_service` dentro de `tenant_tx`.

La conexión debe venir de `platform_tenancy.tenant_tx`: la RLS limita todo al tenant del contexto.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from turnos_negocio import ZONA_HORARIA

from turnos_dominio.huecos import UTC, ReglaSemanal, Ventana, huecos_libres

# Cuáles de los profesionales pedidos hacen el servicio y están activos (y cuánto dura).
SQL_PROFESIONALES_DEL_SERVICIO = """
select p.id as profesional_id, s.duration_minutes
from public.services s
join public.professional_services ps on ps.service_id = s.id
join public.professionals p on p.id = ps.professional_id
where s.id = $1 and p.id = any($2::uuid[]) and s.is_active and p.is_active
"""

SQL_REGLAS = (
    "select professional_id, day_of_week, start_time, end_time from public.availability_rules "
    "where professional_id = any($1::uuid[])"
)

# Mismo criterio que bookings_sin_doble_booking: todo status distinto de 'cancelled' ocupa el turno, salvo un
# 'pending' ya vencido (pending_expires_at <= now()): ese no se ofrece como ocupado porque reservar sobre él lo
# libera (release_expired_pending_overlaps, ver turnos_bot.reserva.repositorio). Los pending vigentes y los
# confirmed siguen ocupando. También ocupa el horario propuesto de un cambio de horario pendiente
# de aprobación de un confirmed (la base rechaza reservar encima, trigger bookings_validar_cambio_pendiente), salvo
# que ya haya vencido (cambio_pendiente_expira_at <= now()): igual que el pending vencido, deja de ocupar.
# `$4` (si no es nulo) es un turno que no cuenta como ocupado, ni por su horario ni por su cambio pendiente.
# Los bloqueos con professional_id null
# son de todo el local, restringidos al tenant del profesional.
SQL_OCUPADOS = """
select professional_id, lower(time_range) as inicio, upper(time_range) as fin
from public.bookings
where professional_id = any($1::uuid[]) and status <> 'cancelled'
  and not (status = 'pending' and pending_expires_at <= now())
  and ($4::uuid is null or id <> $4::uuid)
  and time_range && tstzrange($2, $3)
union all
select professional_id, starts_at_propuesto, ends_at_propuesto
from public.bookings
where professional_id = any($1::uuid[]) and status = 'confirmed'
  and starts_at_propuesto is not null and cambio_pendiente_expira_at > now()
  and ($4::uuid is null or id <> $4::uuid)
  and tstzrange(starts_at_propuesto, ends_at_propuesto) && tstzrange($2, $3)
union all
select professional_id, lower(time_range), upper(time_range)
from public.availability_blocks
where (professional_id = any($1::uuid[])
       or (professional_id is null
           and tenant_id in (select tenant_id from public.professionals where id = any($1::uuid[]))))
  and time_range && tstzrange($2, $3)
"""

# Un rango sin cota (lower/upper null) ocupa hasta el infinito en esa dirección.
_MINIMO = datetime.min.replace(tzinfo=UTC)
_MAXIMO = datetime.max.replace(tzinfo=UTC)


def ocupados_por_profesional(filas: Sequence[Any], ids: Sequence[Any]) -> dict[Any, list[Ventana]]:
    """Las filas de `SQL_OCUPADOS` repartidas entre `ids`; un bloqueo sin profesional es de todo el local."""
    ocupados: dict[Any, list[Ventana]] = {p: [] for p in ids}
    for f in filas:
        ventana = Ventana(f["inicio"] or _MINIMO, f["fin"] or _MAXIMO)
        dueno = f["professional_id"]
        for p in ids if dueno is None else (dueno,):
            ocupados[p].append(ventana)
    return ocupados


async def calcular_huecos_por_profesional(
    conn: Any,
    profesional_ids: Sequence[Any],
    servicio_id: Any,
    rango: Ventana,
    *,
    paso_minutos: int = 15,
    zona: ZoneInfo = ZONA_HORARIA,
    no_antes_de: datetime | None = None,
    excluir_turno: Any = None,
    duracion_minutos: int | None = None,
) -> dict[Any, list[Ventana]]:
    """Huecos libres de cada profesional para el servicio dentro de `rango`, con tres consultas en total.

    Solo aparecen como clave los profesionales que existen, están activos, hacen el servicio y son visibles para el
    tenant del contexto. Los parámetros son los de `calcular_huecos`.
    """
    if duracion_minutos is not None and duracion_minutos <= 0:
        raise ValueError("duracion_minutos debe ser mayor que 0")
    pares = await conn.fetch(SQL_PROFESIONALES_DEL_SERVICIO, servicio_id, list(profesional_ids))
    if not pares:
        return {}
    duraciones = {f["profesional_id"]: duracion_minutos or f["duration_minutes"] for f in pares}
    ids = list(duraciones)
    reglas: dict[Any, list[ReglaSemanal]] = {p: [] for p in ids}
    for f in await conn.fetch(SQL_REGLAS, ids):
        reglas[f["professional_id"]].append(ReglaSemanal(f["day_of_week"], f["start_time"], f["end_time"]))
    filas = await conn.fetch(SQL_OCUPADOS, ids, rango.inicio, rango.fin, excluir_turno)
    ocupados = ocupados_por_profesional(filas, ids)
    return {
        p: huecos_libres(
            reglas[p], ocupados[p], duraciones[p], rango, paso_minutos=paso_minutos, zona=zona, no_antes_de=no_antes_de
        )
        for p in ids
    }


async def calcular_huecos(
    conn: Any,
    profesional_id: Any,
    servicio_id: Any,
    rango: Ventana,
    *,
    paso_minutos: int = 15,
    zona: ZoneInfo = ZONA_HORARIA,
    no_antes_de: datetime | None = None,
    excluir_turno: Any = None,
    duracion_minutos: int | None = None,
) -> list[Ventana]:
    """Huecos libres del profesional para el servicio dentro de `rango`.

    Devuelve `[]` si el profesional o el servicio no existen o están inactivos, si el profesional no
    ofrece el servicio (`professional_services`) o si no es visible para el tenant del contexto.
    `no_antes_de` descarta los huecos que empiezan antes de ese instante (anticipación mínima de la reserva).
    `excluir_turno` es el id de un turno que no cuenta como ocupado (ni su horario ni su cambio pendiente): el que se
    está moviendo, para poder correrlo a un horario que se solape con el actual. Sin él, nada cambia.
    `duracion_minutos` es la duración de cada hueco; sin ella, la del servicio. Mover un turno conserva la que ya tiene,
    que puede no ser la actual del servicio (el negocio la pudo cambiar después de reservar): pasarla hace que el hueco
    ofrecido sea el intervalo que de verdad se va a escribir. El profesional y el servicio tienen que seguir activos y
    asociados igual.
    """
    por_profesional = await calcular_huecos_por_profesional(
        conn,
        [profesional_id],
        servicio_id,
        rango,
        paso_minutos=paso_minutos,
        zona=zona,
        no_antes_de=no_antes_de,
        excluir_turno=excluir_turno,
        duracion_minutos=duracion_minutos,
    )
    return next(iter(por_profesional.values()), [])


def unir_huecos(por_profesional: Mapping[Any, list[Ventana]]) -> list[Ventana]:
    """Los horarios en que hay al menos un profesional libre, sin repetir y en orden."""
    return sorted({v for ventanas in por_profesional.values() for v in ventanas}, key=lambda v: (v.inicio, v.fin))


async def horario_libre(
    conn: Any,
    *,
    profesional_id: Any,
    servicio_id: Any,
    inicio: datetime,
    duracion_minutos: int,
    no_antes_de: datetime | None = None,
    excluir_turno: Any = None,
) -> bool:
    """Si `inicio` es uno de los horarios que `calcular_huecos` ofrece para un turno de `duracion_minutos`.

    Es la comprobación de confirmar: dentro de la agenda del profesional y de la grilla, fuera de turnos y bloqueos,
    con profesional y servicio activos y asociados, y con la anticipación que fije `no_antes_de`. Todo el intervalo
    `[inicio, inicio + duracion)` tiene que caber: la duración es la del turno que se va a escribir (al mover, la que
    ya tiene, no la actual del servicio). `excluir_turno` es el turno que se está moviendo: no cuenta como ocupado.
    Lo que el listado de horarios no ofrecería, no se acepta al confirmar: reservar y mover (web y bot) la comparten.
    """
    libres = await calcular_huecos(
        conn,
        profesional_id,
        servicio_id,
        Ventana(inicio, inicio + timedelta(minutes=duracion_minutos)),
        no_antes_de=no_antes_de,
        excluir_turno=excluir_turno,
        duracion_minutos=duracion_minutos,
    )
    return any(h.inicio == inicio for h in libres)
