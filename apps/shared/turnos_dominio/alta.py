"""Alta y movimiento de turnos: la escritura de `bookings` que comparten todos los canales.

Tres escrituras, pensadas para el bot, la web de reservas y el panel del dueño (las dos últimas son un solo UPDATE):

- `crear_turno(conn, ...)`: un solo INSERT de `bookings`. Lo que decide cada canal entra como parámetro
  explícito y nada se asume:
    * `estado` y `pending_expires_at`: `confirmed` sin vencimiento, o `pending` con él (el bot en modo
      aprobación). El dominio solo valida que sean coherentes.
    * `booking_pack_id`: el pack del que consume el turno (el panel); el bot no lo usa.
    * `limites` (regla opcional): con `LimitesReserva` revalida, en la misma transacción que inserta,
      la anticipación mínima, el tope de turnos futuros activos del cliente y las reservas de la última hora.
      El bot la activa; el staff no la pasa y no se aplica ninguna.
    * `liberar_vencidos` (regla opcional): antes de insertar cancela los `pending` vencidos que se solapan
      (`release_expired_pending_overlaps`, solo permitida al rol del bot); los liberados vuelven en
      `TurnoCreado.liberados` para que el canal avise después del commit.
- `mover_turno(conn, ...)`: un solo UPDATE de `time_range` del mismo turno.
- `aplicar_cambio_pendiente(conn, ...)`: un solo UPDATE que hace del horario propuesto el `time_range` del turno
  (la aprobación de un cambio de horario). Quien la llama (`turnos_dominio.cambios`) ya tomó el lock y abrió el
  savepoint; es la otra escritura de `time_range`, por eso vive acá.

Contrato común: `conn` viene de `platform_tenancy.tenant_tx` (la transacción la abre el canal, el dominio no
la abre ni la cierra). Orden fijo: savepoint, locks por cuenta del canal (si llega) y por cliente (solo con
`limites`), lock por (tenant, profesional), límites, liberación, escritura. Todo corre dentro de un savepoint: un
choque con el exclusion constraint (23P01) o un deadlock/serialización residual (40P01/40001) no aborta la
transacción del canal y se devuelve como resultado (`None` en el alta, `"choque"` al mover), no como excepción.
Cualquier otro error se propaga tras volver al savepoint. Un límite excedido levanta `ReservaRechazada` sin insertar.

Las sentencias filtran por `tenant_id` explícito además de la RLS. No hay lógica de canal acá: qué estado
inicial, qué límites y qué se hace con los liberados lo decide quien llama. Los avisos (outbox, mensajes)
tampoco viven acá: el canal encola el del cliente liberado en la misma transacción después de que el alta
devuelve el turno (`turnos_dominio.avisos`).
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from turnos_queries.bloqueo import bloquear_profesional

from turnos_dominio import limites as lim
from turnos_dominio.limites import LimitesReserva, ReservaRechazada

UTC = timezone.utc  # noqa: UP017

# SQLSTATE de `exclusion_violation`: lo levanta `bookings_sin_doble_booking`.
SQLSTATE_EXCLUSION = "23P01"
# Deadlock y fallo de serialización: con el lock por profesional no deberían darse; si pasan, es otra reserva
# compitiendo por el mismo horario y se trata igual que un choque.
SQLSTATES_CONCURRENCIA = ("40P01", "40001")

EstadoInicial = Literal["confirmed", "pending"]
ResultadoMovimiento = Literal["movido", "choque", "no_existe"]

# Lock por (tenant, cliente final): serializa las reservas de un mismo cliente entre profesionales distintos, que
# el lock por profesional no cubre. Orden fijo (cliente, después profesional); quien no pasa `limites` solo
# toma el del profesional, así que no hay ciclo posible.
SQL_BLOQUEAR_CLIENTE = (
    "select pg_advisory_xact_lock(hashtextextended('turnos_cliente:' || $1::text || ':' || $2::text, 0))"
)

# Turnos futuros activos del cliente (pending o confirmed) y reservas que creó en la última hora (cualquier
# estado: cancelar y volver a reservar no esquiva el límite por hora).
SQL_CONTAR_RESERVAS = """
select
  count(*) filter (where status in ('pending', 'confirmed') and lower(time_range) > $3),
  count(*) filter (where created_at > $4)
from public.bookings
where tenant_id = $1 and end_customer_id = $2
"""

# Igual, pero sumando los turnos de todas las fichas del negocio que comparten el buzón de fondo del cliente
# (`end_customers.email_alias`: sin la +etiqueta y, en gmail.com, sin puntos). La ficha propia cuenta siempre.
SQL_CONTAR_RESERVAS_POR_BUZON = """
select
  count(*) filter (where b.status in ('pending', 'confirmed') and lower(b.time_range) > $3),
  count(*) filter (where b.created_at > $4)
from public.bookings b
join public.end_customers e on e.tenant_id = b.tenant_id and e.id = b.end_customer_id
where b.tenant_id = $1 and e.tenant_id = $1
  and (b.end_customer_id = $2
       or e.email_alias = (select p.email_alias from public.end_customers p where p.tenant_id = $1 and p.id = $2))
"""

# Lock por (tenant, buzón de fondo): las fichas de un mismo buzón se serializan al contar. Va entre el del cliente y el
# del profesional (siempre en ese orden). Sin email en la ficha el alias es nulo y el lock no hace nada.
SQL_BLOQUEAR_BUZON = (
    "select pg_advisory_xact_lock(hashtextextended('turnos_buzon:' || $1::uuid::text || ':' || "
    "(select email_alias from public.end_customers where tenant_id = $1 and id = $2), 0))"
)

# Lock por (tenant, cuenta del canal): quien borra sus datos y empieza de cero cambia de ficha, así que el lock por
# cliente no alcanza. Va antes que el del cliente.
SQL_BLOQUEAR_CUENTA = (
    "select pg_advisory_xact_lock(hashtextextended('turnos_cuenta:' || $1::text || ':' || $2::text || ':' || "
    "$3::text, 0))"
)

# Turnos de las fichas borradas de esa cuenta en el negocio del contexto: la base calcula el seudónimo y devuelve solo
# las dos cantidades.
SQL_CONTAR_RESERVAS_DE_FICHAS_BORRADAS = (
    "select activos, por_hora from public.contar_reservas_de_fichas_borradas($1, $2, $3, $4)"
)

SQL_INSERTAR_TURNO = """
insert into public.bookings
  (tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at,
   booking_pack_id)
values ($1, $2, $3, $4, tstzrange($5::timestamptz, $6::timestamptz, '[)'), $7, $8::timestamptz, $9)
returning id, status, pending_expires_at
"""

# Igual, con el id del turno elegido por quien llama (lo necesita el canal que registra el turno en otra tabla en la
# misma transacción antes de insertarlo, como la clave de idempotencia de las reservas web).
SQL_INSERTAR_TURNO_CON_ID = """
insert into public.bookings
  (tenant_id, end_customer_id, service_id, professional_id, time_range, status, pending_expires_at,
   booking_pack_id, id)
values ($1, $2, $3, $4, tstzrange($5::timestamptz, $6::timestamptz, '[)'), $7, $8::timestamptz, $9, $10)
returning id, status, pending_expires_at
"""

# Mover = actualizar el rango del mismo turno; un choque lo rechaza el exclusion constraint (23P01).
SQL_MOVER_TURNO = (
    "update public.bookings set time_range = tstzrange($3::timestamptz, $4::timestamptz, '[)') "
    "where tenant_id = $1 and id = $2 returning id"
)

# Aprobar un cambio de horario pendiente: el horario propuesto pasa a ser el del turno y la propuesta se limpia.
# Es la otra escritura de `time_range`, por eso vive acá. Un cambio vencido lo rechaza el trigger de la base (23514).
SQL_APLICAR_CAMBIO_PENDIENTE = (
    "update public.bookings set time_range = tstzrange(starts_at_propuesto, ends_at_propuesto, '[)'), "
    "starts_at_propuesto = null, ends_at_propuesto = null, cambio_pendiente_expira_at = null "
    "where tenant_id = $1 and id = $2 and status = 'confirmed' and starts_at_propuesto is not null returning id"
)

# Consume una sesión solo si el pack es de ese cliente y servicio, no venció y le quedan sesiones. Que sea
# `manual_grant` o esté pagado lo valida el trigger de `bookings` al insertar; si el insert falla, el rollback al
# savepoint devuelve la sesión.
SQL_CONSUMIR_PACK = """
update public.booking_packs
set used_sessions = used_sessions + 1
where tenant_id = $1 and id = $2 and end_customer_id = $3 and service_id = $4
  and used_sessions < total_sessions and (expires_at is null or expires_at > now())
returning id
"""

# Libera los pending ya vencidos que solapan con el rango (solo bot_service; toma el mismo lock por profesional,
# re-entrante). Devuelve a quién hay que avisar.
SQL_LIBERAR_VENCIDOS = (
    "select * from public.release_expired_pending_overlaps($1, tstzrange($2::timestamptz, $3::timestamptz, '[)'))"
)


class PackNoDisponible(Exception):
    """El pack no existe, no es de ese cliente o servicio, venció o no tiene sesiones: no se creó el turno."""


@dataclass(frozen=True)
class Liberado:
    """Un pending vencido cancelado para dejar reservar su horario; `notify` dice si hay a quién avisar."""

    tenant_id: uuid.UUID
    booking_id: uuid.UUID
    channel: str | None = field(default=None, repr=False)
    channel_user_id: str | None = field(default=None, repr=False)
    notify: bool = False
    end_customer_id: uuid.UUID | None = None
    starts_at: datetime | None = None  # inicio del turno vencido (para decir cuál venció)
    service_name: str | None = None


@dataclass(frozen=True)
class TurnoCreado:
    id: uuid.UUID
    status: str  # 'confirmed' | 'pending'
    pending_expires_at: datetime | None
    liberados: tuple[Liberado, ...] = ()  # pending vencidos cancelados para tomar este horario (a avisar)


def es_choque(error: Exception, *, concurrencia: bool = True) -> bool:
    """El horario ya no está libre: exclusion constraint, o (si `concurrencia`) deadlock/serialización."""
    permitidos = (SQLSTATE_EXCLUSION, *SQLSTATES_CONCURRENCIA) if concurrencia else (SQLSTATE_EXCLUSION,)
    return getattr(error, "sqlstate", None) in permitidos


def _validar_estado(estado: str, pending_expires_at: datetime | None) -> None:
    if estado == "confirmed" and pending_expires_at is None:
        return
    if estado == "pending" and pending_expires_at is not None:
        return
    raise ValueError("el estado inicial es 'confirmed' sin vencimiento o 'pending' con vencimiento")


async def _exigir_limites(
    conn: Any,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    inicio: datetime,
    limites: LimitesReserva,
    ahora: datetime,
    *,
    por_buzon: bool = False,
    cuenta_de_canal: tuple[str, str] | None = None,
) -> None:
    if inicio < ahora + timedelta(minutes=limites.anticipacion_minutos):
        raise ReservaRechazada(lim.MOTIVO_ANTICIPACION)
    desde_hora = ahora - timedelta(minutes=lim.VENTANA_POR_HORA_MINUTOS)
    consulta = SQL_CONTAR_RESERVAS_POR_BUZON if por_buzon else SQL_CONTAR_RESERVAS
    fila = await conn.fetchrow(consulta, tenant_id, end_customer_id, ahora, desde_hora)
    activos, recientes = fila[0], fila[1]
    if cuenta_de_canal is not None:
        borradas = await conn.fetchrow(SQL_CONTAR_RESERVAS_DE_FICHAS_BORRADAS, *cuenta_de_canal, ahora, desde_hora)
        activos, recientes = activos + borradas[0], recientes + borradas[1]
    if activos >= limites.max_activos_por_cliente:
        raise ReservaRechazada(lim.MOTIVO_TOPE_ACTIVOS)
    if recientes >= limites.max_por_hora:
        raise ReservaRechazada(lim.MOTIVO_LIMITE_POR_HORA)


async def liberar_vencidos_solapados(
    conn: Any, *, profesional_id: uuid.UUID, inicio: datetime, fin: datetime
) -> tuple[Liberado, ...]:
    """Cancela los `pending` ya vencidos del profesional que solapan con `[inicio, fin)` y devuelve a quién avisar.

    Es la única liberación: la usa `crear_turno` (con `liberar_vencidos=True`) bajo el lock del profesional. Un
    pendiente todavía vigente no se toca. El aviso lo encola el canal con
    `turnos_dominio.avisos.encolar_avisos_liberados` en la misma transacción.
    """
    filas = await conn.fetch(SQL_LIBERAR_VENCIDOS, profesional_id, inicio, fin)
    return tuple(
        Liberado(
            f["tenant_id"],
            f["booking_id"],
            f["channel"],
            f["channel_user_id"],
            f["notify"],
            f["end_customer_id"],
            f["starts_at"],
            f["service_name"],
        )
        for f in filas
    )


async def crear_turno(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    servicio_id: uuid.UUID,
    profesional_id: uuid.UUID,
    inicio: datetime,
    fin: datetime,
    estado: EstadoInicial,
    pending_expires_at: datetime | None = None,
    booking_pack_id: uuid.UUID | None = None,
    limites: LimitesReserva | None = None,
    limites_por_buzon: bool = False,
    cuenta_de_canal: tuple[str, str] | None = None,
    liberar_vencidos: bool = False,
    ahora: datetime | None = None,
    concurrencia_como_choque: bool = True,
    turno_id: uuid.UUID | None = None,
) -> TurnoCreado | None:
    """Inserta el turno con el `estado` y el vencimiento que decide el canal.

    Devuelve `None` si el horario no se pudo tomar (choque: ver el docstring del módulo). Ante un 40P01/40001
    residual no se reintenta la transacción del canal (puede llevar dedup y sesión, repetirla no es trivial): se
    vuelve al savepoint y el canal le dice al cliente que el horario ya no está. El lock va dentro del
    savepoint para que un deadlock al tomarlo se resuelva igual; al hacer `release` se conserva hasta el commit.

    `limites` (regla opcional del canal): bajo los locks del cliente y del profesional revalida anticipación,
    tope de activos y reservas por hora; si alguno se excede levanta `ReservaRechazada` sin insertar.
    `limites_por_buzon`: los topes de activos y por hora suman los turnos de todas las fichas del negocio que comparten
    el buzón del email de este cliente (el canal que identifica por email, como la web: `ana.perez`, `anaperez` y
    `ana+1` de Gmail son una sola persona); sin esto cuentan solo los de esta ficha.
    `cuenta_de_canal` (`(canal, identificador)` de quien escribe, lo pasa el bot): los dos topes suman además los
    turnos de las fichas borradas de esa cuenta en este negocio, y la cuenta se bloquea hasta el commit. Borrar los
    datos y empezar de cero no reinicia los topes.
    `liberar_vencidos` (regla opcional): con el lock ya tomado y justo antes del insert libera los `pending`
    vencidos que se solapan, porque para el exclusion constraint siguen ocupando hasta que el job los cancela;
    el rollback al savepoint deshace también esa liberación. Un pendiente vigente no se toca.
    `booking_pack_id`: bajo el mismo lock y antes del insert consume una sesión de ese pack; si no se puede
    (ajeno, vencido, sin sesiones) levanta `PackNoDisponible` sin insertar. Si el insert falla después, el rollback
    al savepoint devuelve la sesión.
    `concurrencia_como_choque=False`: un deadlock o fallo de serialización (40P01/40001) se propaga tras volver al
    savepoint en vez de devolverse como choque, para el canal que reintenta su transacción completa.
    `turno_id`: el id que tendrá el turno (si no, lo genera la base). Lo usa el canal que necesita conocerlo antes de
    insertar, para registrarlo en otra tabla en la misma transacción.
    """
    _validar_estado(estado, pending_expires_at)
    await conn.execute("savepoint crear_turno")
    try:
        if limites is not None:
            if cuenta_de_canal is not None:
                await conn.execute(SQL_BLOQUEAR_CUENTA, str(tenant_id), *cuenta_de_canal)
            await conn.execute(SQL_BLOQUEAR_CLIENTE, str(tenant_id), str(end_customer_id))
            if limites_por_buzon:
                await conn.execute(SQL_BLOQUEAR_BUZON, tenant_id, end_customer_id)
        await bloquear_profesional(conn, tenant_id=tenant_id, profesional_id=profesional_id)
        if booking_pack_id is not None:
            consumido = await conn.fetchrow(SQL_CONSUMIR_PACK, tenant_id, booking_pack_id, end_customer_id, servicio_id)
            if consumido is None:
                raise PackNoDisponible(str(booking_pack_id))
        if limites is not None:
            await _exigir_limites(
                conn,
                tenant_id,
                end_customer_id,
                inicio,
                limites,
                ahora or datetime.now(UTC),
                por_buzon=limites_por_buzon,
                cuenta_de_canal=cuenta_de_canal,
            )
        liberados: tuple[Liberado, ...] = ()
        if liberar_vencidos:
            liberados = await liberar_vencidos_solapados(conn, profesional_id=profesional_id, inicio=inicio, fin=fin)
        argumentos = (
            tenant_id,
            end_customer_id,
            servicio_id,
            profesional_id,
            inicio,
            fin,
            estado,
            pending_expires_at,
            booking_pack_id,
        )
        if turno_id is None:
            fila = await conn.fetchrow(SQL_INSERTAR_TURNO, *argumentos)
        else:
            fila = await conn.fetchrow(SQL_INSERTAR_TURNO_CON_ID, *argumentos, turno_id)
    except Exception as error:
        await conn.execute("rollback to savepoint crear_turno")
        if isinstance(error, ReservaRechazada | PackNoDisponible):
            raise
        if es_choque(error, concurrencia=concurrencia_como_choque):
            return None
        raise
    await conn.execute("release savepoint crear_turno")
    return TurnoCreado(fila["id"], fila["status"], fila["pending_expires_at"], liberados)


async def mover_turno(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    profesional_id: uuid.UUID,
    inicio: datetime,
    fin: datetime,
    concurrencia_como_choque: bool = True,
) -> ResultadoMovimiento:
    """Cambia el rango del turno `booking_id` (del profesional `profesional_id`).

    Toma el mismo lock por (tenant, profesional) que el alta y hace un solo UPDATE de `time_range`.
    Devuelve `"movido"`, `"choque"` (el horario nuevo está ocupado) o `"no_existe"` (no hay un turno con ese id
    en el tenant). Con `concurrencia_como_choque=False` un deadlock o fallo de serialización se propaga (tras volver
    al savepoint) para el canal que reintenta su transacción. Las transiciones de estado y las reglas de qué
    turnos se pueden mover las decide el canal.
    """
    await conn.execute("savepoint mover_turno")
    try:
        await bloquear_profesional(conn, tenant_id=tenant_id, profesional_id=profesional_id)
        fila = await conn.fetchrow(SQL_MOVER_TURNO, tenant_id, booking_id, inicio, fin)
    except Exception as error:
        await conn.execute("rollback to savepoint mover_turno")
        if es_choque(error, concurrencia=concurrencia_como_choque):
            return "choque"
        raise
    await conn.execute("release savepoint mover_turno")
    return "no_existe" if fila is None else "movido"


async def aplicar_cambio_pendiente(conn: Any, *, tenant_id: uuid.UUID, booking_id: uuid.UUID) -> bool:
    """Hace del horario propuesto el horario del turno (el cambio se aprobó). `False` si no había cambio pendiente.

    No toma el lock del profesional ni abre savepoint: lo hace `turnos_dominio.cambios` antes de llamarla. Un choque
    (23P01) o un cambio vencido (23514) lo levanta la base como excepción y lo traduce quien llama.
    """
    fila = await conn.fetchrow(SQL_APLICAR_CAMBIO_PENDIENTE, tenant_id, booking_id)
    return fila is not None
