"""Visor de notificaciones con problemas y de limpiezas de Google Calendar fallidas (ARCHITECTURE.md §2.11.7).

Notificaciones con problemas: `status='failed'` (agotó los reintentos) o `pending` hace más de 1 hora (un
reintento perdido por un redeploy, §6.4: los reintentos normales terminan en ~30 segundos). Metadatos
operativos únicamente: `last_error` no lleva el texto enviado (§2.10).

Limpiezas de Calendar: las pendientes salen una POR EVENTO Y CONEXIÓN (el mismo id puede estar en dos
calendarios), según `list_calendar_scrubs_pending`, la misma regla con la que se descartan; cada una muestra su fila de
fallo más nueva, `metadata.integration_id` (nulo si no se conoce la conexión) y en `metadata.intentos` sus fallos sin
resolver. Las cerradas salen una por evento sin nada pendiente, con la fila más nueva en `audit_log` (por `chain_seq`):
`calendar_scrub_resolved` = resuelta, `calendar_scrub_discarded` = descartada a mano por un platform admin. Las
pendientes van primero, así que el tope de filas nunca las deja afuera por culpa de las resueltas.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from platform_tenancy import admin_tx

from platform_admin.auditoria import EntradaAudit, entrada_audit, validar_paginacion
from platform_admin.errores import DatosInvalidos, LimpiezaNoPendiente

UTC = timezone.utc  # noqa: UP017  (datetime.UTC existe desde 3.11)
ACCION_SCRUB_FALLIDO = "calendar_scrub_failed"
ACCION_SCRUB_REINTENTO_FALLIDO = "calendar_scrub_retry_failed"
ACCION_SCRUB_RESUELTO = "calendar_scrub_resolved"
ACCION_SCRUB_DESCARTADO = "calendar_scrub_discarded"
ACCIONES_SCRUB = (
    ACCION_SCRUB_FALLIDO,
    ACCION_SCRUB_REINTENTO_FALLIDO,
    ACCION_SCRUB_RESUELTO,
    ACCION_SCRUB_DESCARTADO,
)
UMBRAL_PENDING = timedelta(hours=1)
_LIMITE_POR_DEFECTO = 200
_LARGO_MAXIMO_EVENTO = 1024
_NO_DATA_FOUND = "P0002"
_INVALID_PARAMETER_VALUE = "22023"
# Los canales que admite `notifications_log.channel` (check de la base); un valor distinto no es un filtro válido.
CANALES = ("telegram", "whatsapp", "email")

# Requiere `notifications_log.created_at`: sin una marca de creación no se puede saber hace cuánto está pending.
_SQL_NOTIFICACIONES = (
    "select id, tenant_id, end_customer_id, channel, template, status, retry_count, last_error, created_at, sent_at "
    "from public.notifications_log "
    "where (status = 'failed' or (status = 'pending' and created_at < $1)) "
    "and ($3::text is null or channel = $3) "
    "order by created_at desc, id desc limit $2"
)
_SQL_SCRUBS = (
    "with f as ("
    " select a.*, coalesce(a.metadata ->> 'event_id', a.id::text) as k"
    "   from public.audit_log a where a.action = any($1::text[])"
    "), cola as ("
    " select * from public.list_calendar_scrubs_pending(1000)"
    "), pend as ("
    # una fila por evento y conexión pendientes: la de fallo más nueva de esa conexión (o sin conexión anotada)
    " select distinct on (p.tenant_id, p.event_id, p.integration_id)"
    "   md5(concat_ws('/', p.tenant_id, p.event_id, p.integration_id))::uuid as id, f.tenant_id, f.actor_type,"
    "   f.actor_id, f.action, f.entity, f.entity_id, coalesce(f.metadata, '{}'::jsonb)"
    "   || jsonb_build_object('intentos', intentos, 'integration_id', p.integration_id) as metadata, f.created_at, f.k"
    "   from cola p"
    "   join lateral ("
    "     select f.*, count(*) over () as intentos from f"
    "      where f.tenant_id = p.tenant_id and f.k = p.event_id and f.created_at >= p.first_failed_at"
    "        and f.action in ('calendar_scrub_failed', 'calendar_scrub_retry_failed')"
    "        and coalesce(f.metadata ->> 'integration_id', p.integration_id::text, '')"
    "            = coalesce(p.integration_id::text, '')"
    "   ) f on true"
    "  order by p.tenant_id, p.event_id, p.integration_id, f.chain_seq desc"
    "), g as ("
    " select f.*,"
    "   row_number() over (partition by f.tenant_id, f.k order by f.chain_seq desc) as rn,"
    "   max(f.chain_seq) filter (where f.action in ('calendar_scrub_resolved', 'calendar_scrub_discarded'))"
    "     over (partition by f.tenant_id, f.k) as seq_ok"
    "   from f"
    "), h as ("
    " select g.*, count(*) filter (where g.action in ('calendar_scrub_failed', 'calendar_scrub_retry_failed')"
    "   and g.chain_seq > coalesce(g.seq_ok, 0))"
    "   over (partition by g.tenant_id, g.k) as intentos"
    "   from g"
    ") "
    "select * from ("
    " select id, tenant_id, actor_type, actor_id, action, entity, entity_id, metadata, created_at from pend"
    " union all"
    " select id, tenant_id, actor_type, actor_id, action, entity, entity_id,"
    "   coalesce(metadata, '{}'::jsonb) || jsonb_build_object('intentos', intentos), created_at"
    "   from h where rn = 1"
    "    and not exists (select 1 from pend where pend.tenant_id = h.tenant_id and pend.k = h.k)"
    # una conexión anotada que todavía no falló no tiene fila propia, pero el evento tampoco está cerrado
    "    and not (h.action in ('calendar_scrub_resolved', 'calendar_scrub_discarded') and exists (select 1 from cola"
    "      where cola.tenant_id = h.tenant_id and cola.event_id = h.k))"
    ") t "
    "order by (action in ('calendar_scrub_resolved', 'calendar_scrub_discarded')), created_at desc, id desc limit $2"
)


@dataclass(frozen=True)
class NotificacionConProblema:
    id: uuid.UUID
    tenant_id: uuid.UUID
    end_customer_id: uuid.UUID
    channel: str
    template: str | None
    status: str
    retry_count: int
    last_error: str | None
    created_at: datetime
    sent_at: datetime | None


@dataclass(frozen=True)
class ProblemasNotificaciones:
    notificaciones: list[NotificacionConProblema]
    limpiezas_calendar: list[EntradaAudit]


def _notificacion(fila: Any) -> NotificacionConProblema:
    return NotificacionConProblema(**{c: fila[c] for c in NotificacionConProblema.__dataclass_fields__})


def _validar_canal(canal: Any) -> str | None:
    if canal is not None and (not isinstance(canal, str) or canal not in CANALES):
        raise DatosInvalidos(f"canal inválido: los canales son {', '.join(CANALES)}")
    return canal


def _validar_conexion(integration_id: Any) -> uuid.UUID | None:
    if integration_id is None or isinstance(integration_id, uuid.UUID):
        return integration_id
    try:
        return uuid.UUID(integration_id)
    except (AttributeError, TypeError, ValueError):
        raise DatosInvalidos("integration_id inválido") from None


async def _notificaciones(
    conn: Any, ahora: datetime | None, limit: int, canal: str | None
) -> list[NotificacionConProblema]:
    umbral = (ahora or datetime.now(UTC)) - UMBRAL_PENDING
    return [_notificacion(f) for f in await conn.fetch(_SQL_NOTIFICACIONES, umbral, limit, canal)]


async def _limpiezas(conn: Any, limit: int) -> list[EntradaAudit]:
    return [entrada_audit(f) for f in await conn.fetch(_SQL_SCRUBS, list(ACCIONES_SCRUB), limit)]


async def listar_notificaciones_con_problemas(
    pool: Any,
    *,
    actor_id: Any = None,
    ahora: datetime | None = None,
    limit: int = _LIMITE_POR_DEFECTO,
    canal: str | None = None,
) -> list[NotificacionConProblema]:
    """`failed` o `pending` con más de 1 hora, de todos los tenants, de la más nueva a la más vieja.

    `canal` (telegram, whatsapp o email) filtra por el canal de la notificación; otro valor es `DatosInvalidos`.
    """
    validar_paginacion(limit, 0)
    canal = _validar_canal(canal)
    async with admin_tx(pool, actor_id) as conn:
        return await _notificaciones(conn, ahora, limit, canal)


async def listar_limpiezas_calendar_fallidas(
    pool: Any, *, actor_id: Any = None, limit: int = _LIMITE_POR_DEFECTO
) -> list[EntradaAudit]:
    """Limpiezas de Calendar de todos los tenants: las pendientes (una por evento y conexión) primero."""
    validar_paginacion(limit, 0)
    async with admin_tx(pool, actor_id) as conn:
        return await _limpiezas(conn, limit)


async def visor_problemas_notificaciones(
    pool: Any,
    *,
    actor_id: Any = None,
    ahora: datetime | None = None,
    limit: int = _LIMITE_POR_DEFECTO,
    canal: str | None = None,
) -> ProblemasNotificaciones:
    """El visor completo de §2.11.7: ambas listas en una sola transacción (misma foto de la base).

    `canal` filtra solo las notificaciones; las limpiezas de Calendar no tienen canal.
    """
    validar_paginacion(limit, 0)
    canal = _validar_canal(canal)
    async with admin_tx(pool, actor_id) as conn:
        return ProblemasNotificaciones(
            notificaciones=await _notificaciones(conn, ahora, limit, canal),
            limpiezas_calendar=await _limpiezas(conn, limit),
        )


async def descartar_limpieza_calendar(
    pool: Any,
    tenant_id: Any,
    event_id: Any,
    motivo: Any,
    *,
    actor_id: Any = None,
    integration_id: Any = None,
    por_conexion: bool = False,
) -> None:
    """Descarta una limpieza de Calendar pendiente con `discard_calendar_scrub` (la base la registra en `audit_log`).

    El motivo es obligatorio (la base lo recorta a 200 caracteres; no debe llevar datos personales). Con
    `por_conexion` se descarta solo la de `integration_id` (nulo: la que no tiene conexión conocida); sin él, todas las
    del evento. Si no está pendiente para ese tenant: `LimpiezaNoPendiente`. Un valor inválido no toca la base.
    """
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > _LARGO_MAXIMO_EVENTO:
        raise DatosInvalidos("event_id es obligatorio (texto de hasta 1024 caracteres)")
    if not isinstance(motivo, str) or not motivo.strip():
        raise DatosInvalidos("motivo es obligatorio")
    conexion = _validar_conexion(integration_id)
    try:
        async with admin_tx(pool, actor_id) as conn:
            await conn.fetchval(
                "select public.discard_calendar_scrub($1, $2, $3, $4, $5)",
                tenant_id,
                event_id,
                motivo.strip(),
                conexion,
                por_conexion,
            )
    except Exception as exc:
        estado = getattr(exc, "sqlstate", None)
        if estado == _NO_DATA_FOUND:
            raise LimpiezaNoPendiente("La limpieza no existe o ya no está pendiente") from None
        if estado == _INVALID_PARAMETER_VALUE:
            raise DatosInvalidos("tenant_id, event_id y motivo son obligatorios") from None
        raise
