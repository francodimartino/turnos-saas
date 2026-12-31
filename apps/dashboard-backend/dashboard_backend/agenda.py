"""La agenda de un día del negocio y sus huecos ofrecibles a la lista de espera (ARCHITECTURE.md §7.1): sin FastAPI.

El día es el del calendario de la zona del negocio. Las ventanas y los espacios libres salen de `turnos_dominio`, con
las mismas reglas que los horarios reservables (turnos no cancelados, pendientes sin vencer, cambios de horario
pendientes y bloqueos). Un espacio libre es **ofrecible** si de lo que todavía se puede reservar (desde ahora más la
anticipación mínima y hasta la anticipación máxima) quedan `MINIMO_OFRECIBLE` o más y hay al menos una persona en
lista de espera compatible (`inicio_para`). Siempre son cuatro a seis consultas, sin importar cuántos profesionales,
turnos o pedidos haya.
"""

import uuid
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from turnos_dominio.consulta import SQL_OCUPADOS, SQL_REGLAS, ocupados_por_profesional
from turnos_dominio.huecos import ReglaSemanal, Ventana, espacios_libres, inicios_en
from turnos_dominio.limites import (
    ANTICIPACION_MAXIMA_DIAS,
    ANTICIPACION_MINIMA_MINUTOS,
    interpretar,
    ultimo_dia_reservable,
)
from turnos_dominio.lista_espera import profesional_compatible
from turnos_negocio import ZONA_HORARIA

MINIMO_OFRECIBLE = timedelta(minutes=45)

SQL_PROFESIONALES = """
select id, name from public.professionals
where tenant_id = $1 and is_active
order by name, id
"""

# Los turnos en pie del día (para la apertura y el cierre): el mismo criterio de ocupación que `SQL_OCUPADOS`.
SQL_TURNOS_DEL_DIA = """
select lower(time_range) as inicio, upper(time_range) as fin
from public.bookings
where tenant_id = $1 and status <> 'cancelled'
  and not (status = 'pending' and pending_expires_at <= now())
  and time_range && tstzrange($2, $3)
"""

# Los pedidos activos del día, con lo que dura su servicio y quiénes lo hacen.
SQL_PEDIDOS_DEL_DIA = """
select l.id, l.end_customer_id, l.professional_id, l.hora_desde, l.hora_hasta, s.duration_minutes,
       array(select ps.professional_id from public.professional_services ps
             where ps.tenant_id = $1 and ps.service_id = l.service_id) as profesionales
from public.lista_espera l
join public.services s on s.id = l.service_id and s.tenant_id = $1 and s.is_active
join public.end_customers ec on ec.id = l.end_customer_id and ec.tenant_id = $1 and ec.deleted_at is null
where l.tenant_id = $1 and l.dia = $2 and l.estado = 'activo'
order by l.created_at, l.id
"""

SQL_AJUSTES = """
select settings ->> 'booking_min_notice_minutes' as anticipacion,
       settings ->> 'booking_max_advance_days' as maxima
from public.tenants where id = $1
"""


def inicio_para(
    pedido: Mapping[str, Any], profesional_id: uuid.UUID, libre: Ventana, desde: datetime
) -> datetime | None:
    """El primer comienzo de `libre` que le sirve a ese pedido (no antes de `desde`), o `None` si no es compatible.

    Compatible: el pedido es de ese profesional o de cualquiera, el profesional hace el servicio, el turno entra
    entero en el espacio y su comienzo (en la zona del negocio) cae en la franja pedida.
    """
    if not profesional_compatible(pedido["professional_id"], profesional_id):
        return None
    if profesional_id not in pedido["profesionales"]:
        return None
    for inicio in inicios_en(libre, pedido["duration_minutes"], no_antes_de=desde):
        if pedido["hora_desde"] <= inicio.time() < pedido["hora_hasta"]:
            return inicio
    return None


def fin_del_turno(inicio: datetime, duracion_minutos: int) -> datetime:
    return inicio + timedelta(minutes=duracion_minutos)


def _hueco(libre: Ventana, profesional_id: uuid.UUID, pedidos: Iterable[Any], desde: datetime | None) -> dict[str, Any]:
    """Un espacio libre con sus datos de hueco. `desde` en `None`: el día no admite reservas."""
    personas: set[uuid.UUID] = set()
    queda = timedelta(0)
    if desde is not None:
        personas = {p["end_customer_id"] for p in pedidos if inicio_para(p, profesional_id, libre, desde) is not None}
        queda = libre.fin - max(libre.inicio, desde)
    return {
        "start_at": libre.inicio,
        "end_at": libre.fin,
        "ofrecible": bool(personas) and queda >= MINIMO_OFRECIBLE,
        "personas_en_espera": len(personas),
    }


def _intervalo(ventana: Ventana) -> dict[str, datetime]:
    return {"start_at": ventana.inicio, "end_at": ventana.fin}


async def reservable_desde(conn: Any, tenant_id: uuid.UUID, dia: date, ahora: datetime) -> datetime | None:
    """Desde qué instante se puede reservar ese día (ahora más la anticipación mínima del negocio), o `None` si el día
    pasa la anticipación máxima."""
    ajustes = await conn.fetchrow(SQL_AJUSTES, tenant_id)
    maxima = interpretar(ajustes["maxima"], ANTICIPACION_MAXIMA_DIAS)
    if dia > ultimo_dia_reservable(ahora.astimezone(ZONA_HORARIA).date(), maxima):
        return None
    return ahora + timedelta(minutes=interpretar(ajustes["anticipacion"], ANTICIPACION_MINIMA_MINUTOS))


async def ver_agenda(conn: Any, tenant_id: uuid.UUID, dia: date, ahora: datetime) -> dict[str, Any]:
    """La agenda del día: apertura, cierre y, por profesional activo, sus ventanas y espacios libres."""
    inicio_dia = datetime.combine(dia, time(0), tzinfo=ZONA_HORARIA)
    rango = Ventana(inicio_dia, datetime.combine(dia + timedelta(days=1), time(0), tzinfo=ZONA_HORARIA))

    profesionales = await conn.fetch(SQL_PROFESIONALES, tenant_id)
    ids = [p["id"] for p in profesionales]
    reglas: dict[uuid.UUID, list[ReglaSemanal]] = {i: [] for i in ids}
    ocupados: dict[uuid.UUID, list[Ventana]] = {i: [] for i in ids}
    if ids:
        for f in await conn.fetch(SQL_REGLAS, ids):
            reglas[f["professional_id"]].append(ReglaSemanal(f["day_of_week"], f["start_time"], f["end_time"]))
        filas = await conn.fetch(SQL_OCUPADOS, ids, rango.inicio, rango.fin, None)
        ocupados = ocupados_por_profesional(filas, ids)
    turnos = await conn.fetch(SQL_TURNOS_DEL_DIA, tenant_id, rango.inicio, rango.fin)
    pedidos = await conn.fetch(SQL_PEDIDOS_DEL_DIA, tenant_id, dia)

    desde = await reservable_desde(conn, tenant_id, dia, ahora) if pedidos else None

    ventanas = {i: espacios_libres(reglas[i], [], rango) for i in ids}
    bordes = [(v.inicio, v.fin) for lista in ventanas.values() for v in lista]
    sin_horarios = not bordes
    bordes += [
        (max(t["inicio"], rango.inicio).astimezone(ZONA_HORARIA), min(t["fin"], rango.fin).astimezone(ZONA_HORARIA))
        for t in turnos
    ]
    return {
        "dia": dia,
        "zona_horaria": ZONA_HORARIA.key,
        "sin_horarios": sin_horarios,
        "apertura": min((b[0] for b in bordes), default=None),
        "cierre": max((b[1] for b in bordes), default=None),
        "profesionales": [
            {
                "professional_id": p["id"],
                "professional_name": p["name"],
                "ventanas": [_intervalo(v) for v in ventanas[p["id"]]],
                "libres": [
                    _hueco(libre, p["id"], pedidos, desde)
                    for libre in espacios_libres(reglas[p["id"]], ocupados[p["id"]], rango)
                ],
            }
            for p in profesionales
        ],
    }
