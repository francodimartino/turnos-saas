"""Lógica y SQL de la gestión de turnos (`bookings`) y packs manuales desde el dashboard (ARCHITECTURE.md §7.1).

Todas las sentencias filtran `tenant_id = $1` de forma explícita (la RLS es la segunda barrera, no la única) y el
tenant sale siempre de la sesión verificada. `dashboard_service` no puede hacer DELETE en `bookings` ni
`booking_packs`: los turnos se cancelan. Las transiciones válidas de estado, el exclusion constraint de doble
reserva y la validación de packs (`origin='manual_grant'` o `payment_status='paid'`) las fuerza la base; acá solo se
adelanta el chequeo de estado para dar un 409 claro, y se deja la base como respaldo.
"""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from platform_calendar import EventoCalendario
from turnos_negocio import (
    PLANTILLAS_CAMBIO_HORARIO,
    PLANTILLAS_DASHBOARD,
    ZONA_HORARIA,
    con_motivo_de_rechazo,
)
from turnos_negocio.calendario import evento_de_turno, id_para_crear
from turnos_queries.bloqueo import SQL_BLOQUEAR_PROFESIONAL

ESTADOS = ("pending", "confirmed", "cancelled", "completed")

_COLUMNAS_PACK = (
    "id, tenant_id, end_customer_id, service_id, total_sessions, used_sessions, origin, payment_status, "
    "expires_at, created_at"
)

# El turno con todo lo que hace falta para operar sobre él. `for update of b` serializa dos cambios simultáneos
# del mismo turno (aprobar y cancelar a la vez). `professional_auth_user_id` es la cuenta vinculada al profesional.
SQL_TURNO = """
select b.id, b.tenant_id, b.end_customer_id, b.service_id, b.professional_id,
       lower(b.time_range) as start_at, upper(b.time_range) as end_at,
       b.status, b.deposit_status, b.booking_pack_id, b.pending_expires_at,
       coalesce(b.pending_expires_at <= now(), false) as vencido,
       b.google_calendar_event_id, b.calendar_id_traspaso,
       b.starts_at_propuesto, b.ends_at_propuesto, b.cambio_pendiente_expira_at,
       ec.name as customer_name, ec.phone as customer_phone, ec.deleted_at as customer_deleted_at,
       s.name as service_name, p.name as professional_name,
       tu.auth_user_id as professional_auth_user_id
from public.bookings b
join public.end_customers ec on ec.id = b.end_customer_id and ec.tenant_id = $1
join public.services s on s.id = b.service_id and s.tenant_id = $1
join public.professionals p on p.id = b.professional_id and p.tenant_id = $1
left join public.tenant_users tu on tu.id = p.tenant_user_id and tu.tenant_id = $1
where b.tenant_id = $1 and b.id = $2
for update of b
"""

# Los turnos futuros y vivos (`pending` o `confirmed`) de la ficha vigente con ese email, del más próximo al más lejano.
# $1 tenant, $2 email normalizado, $3 tope de filas a devolver. `total` cuenta todos, aunque se devuelvan menos.
# No toma locks: el bloqueo de cada turno lo hace `SQL_TURNO` ya dentro de la cancelación.
SQL_TURNOS_FUTUROS_DEL_EMAIL = """
select b.id, ec.id as end_customer_id, count(*) over () as total
from public.bookings b
join public.end_customers ec on ec.id = b.end_customer_id and ec.tenant_id = $1
where b.tenant_id = $1 and lower(ec.email) = $2 and ec.deleted_at is null
  and b.status in ('pending', 'confirmed') and lower(b.time_range) > now()
order by lower(b.time_range), b.id
limit $3
"""

# Quién atiende el turno, retenido hasta el COMMIT: una baja simultánea espera, o ya se ve acá. Se toma antes que la
# fila del turno, en el mismo orden que la baja (persona y después sus turnos).
SQL_BLOQUEAR_QUIEN_ATIENDE = """
select p.id, p.is_active
from public.professionals p
join public.bookings b on b.tenant_id = p.tenant_id and b.professional_id = p.id
where p.tenant_id = $1 and b.id = $2
for share of p
"""

# El trigger de la base valida la transición y limpia `pending_expires_at` al salir de 'pending'.
SQL_CAMBIAR_ESTADO = "update public.bookings set status = $3 where tenant_id = $1 and id = $2"

# Deja dicho que el turno cancelado lo rechazó el negocio (`bookings.cierre`; va después de `SQL_CAMBIAR_ESTADO`).
SQL_MARCAR_RECHAZADO = "update public.bookings set cierre = 'rechazado' where tenant_id = $1 and id = $2"

# El motivo del rechazo, en su tabla propia. No se escribe para una ficha anonimizada (el `for share` la retiene hasta
# el COMMIT, así que una anonimización concurrente espera y después lo borra).
SQL_GUARDAR_MOTIVO = """
insert into public.rechazos_turno (tenant_id, booking_id, motivo)
select b.tenant_id, b.id, $3
from public.bookings b
join public.end_customers ec on ec.tenant_id = b.tenant_id and ec.id = b.end_customer_id
where b.tenant_id = $1 and b.id = $2 and ec.deleted_at is null
for share of ec
"""


async def leer_bloqueado(conn: Any, tenant_id: Any, turno_id: Any) -> Any:
    """El turno de `SQL_TURNO`, bloqueado hasta el COMMIT, o `None` si no existe en el negocio.

    Si otro pedido lo pasó a otra persona mientras se esperaba el candado, Postgres reevalúa el turno nuevo contra el
    profesional viejo del join y no devuelve ninguna fila: una segunda lectura ya ve el estado vigente."""
    fila = await conn.fetchrow(SQL_TURNO, tenant_id, turno_id)
    return fila if fila is not None else await conn.fetchrow(SQL_TURNO, tenant_id, turno_id)


__all__ = ["SQL_BLOQUEAR_PROFESIONAL"]  # re-export: la misma sentencia de lock que usa el dominio al crear y mover

# El id solo se guarda si el turno sigue con el que se leyó ($4: nulo si no tenía): el enviador puede haber guardado el
# suyo mientras tanto, y un id viejo de Google que el turno ya tenía nunca se pisa a ciegas.
SQL_EVENTO_GUARDADO = "select google_calendar_event_id from public.bookings where tenant_id = $1 and id = $2"
SQL_GUARDAR_EVENTO = (
    "update public.bookings set google_calendar_event_id = $3 "
    "where tenant_id = $1 and id = $2 and google_calendar_event_id is not distinct from $4::text "
    "and professional_id = $5"
)

# $2 servicio, $3 profesional, $4 cliente. Sin fila: alguno no existe en este tenant.
SQL_DATOS_ALTA = """
select s.duration_minutes, s.name as service_name, s.is_active as service_active,
       p.is_active as professional_active,
       exists (
         select 1 from public.professional_services ps
         where ps.tenant_id = $1 and ps.professional_id = p.id and ps.service_id = s.id
       ) as ofrece,
       ec.name as customer_name, ec.deleted_at as customer_deleted_at
from public.services s
join public.professionals p on p.tenant_id = $1 and p.id = $3
join public.end_customers ec on ec.tenant_id = $1 and ec.id = $4
where s.tenant_id = $1 and s.id = $2
"""

# El alta y el movimiento de turnos (y el consumo de la sesión del pack) viven en `turnos_dominio`, compartidos
# con el bot: acá no hay INSERT de `bookings` ni UPDATE de su rango.

SQL_CLIENTES_ELIMINADOS = """
select id, deleted_at from public.end_customers
where tenant_id = $1 and id = any($2::uuid[]) and deleted_at is not null
"""

# Lo que el panel muestra de cada turno además de sus datos: $2 es la lista de ids de la página.
SQL_SEGUIMIENTO = """
select b.id,
       exists (select 1 from public.envios_manuales e
               where e.tenant_id = $1 and e.booking_id = b.id and e.tipo = 'recordatorio') as recordatorio_enviado,
       exists (select 1 from public.confirmaciones_turno c
               where c.tenant_id = $1 and c.booking_id = b.id) as cliente_confirmo
from public.bookings b
where b.tenant_id = $1 and b.id = any($2::uuid[])
"""

# Si el turno todavía tiene un enlace privado que sirve (ARCHITECTURE.md §2.12). Solo un sí o no: nunca el token ni
# su huella.
SQL_ENLACE_EN_USO = """
select exists (
  select 1 from public.enlaces_turno e
  join public.bookings b on b.tenant_id = e.tenant_id and b.id = e.booking_id
  where e.tenant_id = $1 and e.booking_id = $2 and e.revocado_at is null and e.vence_at > now()
    and b.status in ('pending', 'confirmed') and lower(b.time_range) > now()
)
"""

# Las notas internas de la ficha, solo para el detalle del turno: los listados no las traen.
SQL_NOTAS = "select notas from public.end_customers where tenant_id = $1 and id = $2"

SQL_CLIENTE_PACK = "select id, deleted_at from public.end_customers where tenant_id = $1 and id = $2"

SQL_INSERTAR_PACK = f"""
insert into public.booking_packs
  (tenant_id, end_customer_id, service_id, total_sessions, origin, payment_status, expires_at)
values ($1, $2, $3, $4, 'manual_grant', 'not_required', $5)
returning {_COLUMNAS_PACK}
"""

_PLANTILLAS = {**PLANTILLAS_DASHBOARD, **PLANTILLAS_CAMBIO_HORARIO}  # los textos del envío inmediato

_OCULTOS = {
    "tenant_id",
    "vencido",
    "customer_deleted_at",
    "professional_auth_user_id",
}


def cuando(inicio: datetime, zona: ZoneInfo = ZONA_HORARIA) -> str:
    """Fecha y hora legibles en la zona del negocio (America/Argentina/Buenos_Aires)."""
    return inicio.astimezone(zona).strftime("%d/%m/%Y %H:%M")


def texto_aviso(plantilla: str, fila: Any, inicio: datetime, motivo: str | None = None) -> str:
    """Texto del aviso al cliente. Lleva servicio y horario, nunca el nombre ni el teléfono del cliente."""
    texto = _PLANTILLAS[plantilla].format(servicio=fila["service_name"], cuando=cuando(inicio))
    return con_motivo_de_rechazo(texto, motivo)


def evento_para_calendario(fila: Any, inicio: datetime, fin: datetime) -> EventoCalendario:
    """Evento del turno: servicio y nombre del cliente, sin teléfono. Un cliente anonimizado no tiene datos."""
    return evento_de_turno(
        servicio=fila["service_name"],
        cliente_nombre=fila["customer_name"],
        cliente_anonimizado=fila["customer_deleted_at"] is not None,
        inicio=inicio,
        fin=fin,
        id_externo=fila["google_calendar_event_id"],
        id_a_crear=id_para_crear(
            fila["id"], fila.get("calendar_id_traspaso")
        ),  # el mismo id que usan el bot y el enviador: crear dos veces no duplica
    )


def presentar_turno(fila: Any, anonimizado: bool) -> dict[str, Any]:
    """Fila de turno -> respuesta. `sin_cliente_identificable` viene de `end_customers.deleted_at` (§3.5)."""
    salida = {k: v for k, v in dict(fila).items() if k not in _OCULTOS}
    salida["sin_cliente_identificable"] = anonimizado
    return salida


def presentar_pack(fila: Any) -> dict[str, Any]:
    return {k: v for k, v in dict(fila).items() if k != "tenant_id"}
