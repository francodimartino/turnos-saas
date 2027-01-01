"""Cancelar y mover un turno por parte del cliente, y resolver un cambio de horario: una regla para todos los canales.

Quién la usa: el bot y la web de reservas (el cliente, con su sesión o con el enlace privado del turno) y el panel
del negocio (el que aprueba o rechaza). El dominio no sabe de HTTP ni de ningún canal: recibe `canal` ('bot', 'web',
'enlace' o 'staff') solo para dejarlo en el `audit_log` y elegir el origen de los avisos, y levanta errores propios que
cada canal traduce a su respuesta.

Reglas:

- Cancelar y mover solo se puede hasta `cancelacion_plazo_horas` antes del inicio del turno (2 si el negocio no lo
  configuró; el valor justo en el plazo todavía se permite). Pasado el plazo: `PlazoVencido`. La regla vale igual para
  un turno `pending` (pedido todavía sin aprobar) que para uno `confirmed`: el cliente no tiene más margen por el
  hecho de que el negocio no haya contestado.
- Mover conserva la duración y el profesional. Con el servicio en modo `auto` (o con el turno todavía `pending`, que ya
  espera aprobación entera) el turno se mueve directo, con los mismos locks, el mismo choque y la misma anticipación
  mínima que el alta. Con el turno `confirmed` y el servicio en `approval` (o `deposit`, o sin asignación vigente: lo
  más cauteloso) no se toca el horario: queda el original reservado y el nuevo guardado como cambio pendiente, hasta
  que el negocio lo aprueba, lo rechaza o vence. Un solo cambio pendiente por turno; uno vencido que nadie revirtió
  todavía se descarta al volver a mover.
- Límites al mover: el horario nuevo nunca es pasado y siempre respeta la anticipación mínima del negocio
  (`booking_min_notice_minutes`, 30 por defecto), que lee el dominio de los settings, no el canal. NO se aplican el
  tope de turnos activos ni el de reservas por hora: cuentan turnos creados y mover no crea ninguno (aplicarlos
  bloquearía al cliente que está justo en el tope). Decisión explícita, fijada por test.
- Tope de movimientos (el cliente, no el negocio): un turno se puede mover como mucho `MAX_MOVIMIENTOS_POR_TURNO` veces
  (3) y un cliente, sumando todos sus turnos vigentes que todavía no terminaron,
  `MAX_MOVIMIENTOS_POR_CLIENTE` (10). Cuenta cada movimiento que
  se hizo, directo o pedido a aprobación, en `bookings.movimientos_cliente`; superarlo es `TopeDeMovimientos`, sin
  escribir, auditar ni avisar nada. Sin él, mover un turno de ida y vuelta llenaría de avisos (y de llamadas a
  Calendar) al negocio. El cliente que llega al tope se comunica con el negocio. Un intento que no mueve nada (mismo
  horario, horario pasado, anticipación, cambio ya pendiente) no gasta el tope.
- Libera los `pending` vencidos que se solapan con el horario nuevo (como el alta) en los dos caminos; los avisos se
  encolan en la misma transacción y vuelven en `TurnoMovido.liberados`.
- La propuesta vence como máximo cuando empieza su horario propuesto (y el original): nunca queda aprobable con su
  horario pasado, y `aprobar_cambio_horario` rechaza una cuyo inicio, o el del turno original, ya pasó.
- Un deadlock o fallo de serialización (40P01/40001) se reintenta una vez la operación entera; si persiste, se
  levanta `OperacionParaReintentar` (nunca `HorarioOcupado`: eso es solo un choque real, 23P01, al pedir un
  horario). Orden de locks de ARCHITECTURE §7.1: primero el del profesional, después las filas.
- Un turno que no es de ese cliente (o de ese tenant) responde `TurnoNoEncontrado`: nunca se distingue de uno que no
  existe.

Todo corre en un savepoint bajo el lock por (tenant, profesional) del alta; un choque con otro turno o con otra
propuesta (23P01, 40P01, 40001) vuelve como `HorarioOcupado`, nunca como excepción de base.
Cada escritura deja su fila en `audit_log` (actor y tenant salen del contexto de la transacción) en la misma
transacción.
"""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, TypeVar

from platform_audit import registrar
from turnos_queries.bloqueo import bloquear_profesional

from turnos_dominio import alta
from turnos_dominio import limites as lim
from turnos_dominio.avisos import AvisoLiberado, encolar_avisos_liberados
from turnos_dominio.limites import ReservaRechazada, interpretar
from turnos_dominio.settings_tenant import (
    CLAVE_HORAS_APROBACION,
    CLAVE_PLAZO_CANCELACION,
    PLAZO_CANCELACION_DEFECTO_HORAS,
    RANGOS_ENTEROS_SETTINGS,
)

UTC = timezone.utc  # noqa: UP017
_T = TypeVar("_T")

CanalDelCambio = Literal["bot", "web", "staff", "enlace"]
# Origen del aviso (`notification_outbox.origen`) según el canal que hizo el cambio: el personal actúa desde el panel.
_ORIGEN_DEL_CANAL: dict[str, str] = {"bot": "bot", "web": "web", "staff": "panel", "enlace": "web"}
ResultadoMovimiento = Literal["movido", "pendiente_de_aprobacion"]
NombreSavepoint = Literal["cancelar_cliente", "mover_cliente", "resolver_cambio"]

HORAS_APROBACION_DEFECTO = 24
ESTADOS_MODIFICABLES = ("pending", "confirmed")  # los únicos estados en que un turno se cancela o se mueve
# Los rangos salen de `settings_tenant` (los mismos que valida el trigger de la base): una sola definición.
REGLA_PLAZO_CANCELACION = (
    CLAVE_PLAZO_CANCELACION,
    *RANGOS_ENTEROS_SETTINGS[CLAVE_PLAZO_CANCELACION],
    PLAZO_CANCELACION_DEFECTO_HORAS,
)
REGLA_HORAS_APROBACION = (
    CLAVE_HORAS_APROBACION,
    *RANGOS_ENTEROS_SETTINGS[CLAVE_HORAS_APROBACION],
    HORAS_APROBACION_DEFECTO,
)

SQLSTATE_CHECK = "23514"

# Tope de movimientos que hace el cliente sobre sus turnos (ver el docstring del módulo).
MAX_MOVIMIENTOS_POR_TURNO = 3
MAX_MOVIMIENTOS_POR_CLIENTE = 10

SQL_PLAZO = "select settings ->> 'cancelacion_plazo_horas' from public.tenants where id = $1"
SQL_ANTICIPACION = "select settings ->> 'booking_min_notice_minutes' from public.tenants where id = $1"
SQL_HORAS_APROBACION = "select settings ->> 'booking_approval_timeout_hours' from public.tenants where id = $1"

# `$3` nulo = sin filtrar por cliente (el staff). Sin asignación vigente del servicio al profesional: 'approval'.
SQL_CARGAR_TURNO = """
select b.id, b.status, b.end_customer_id, b.professional_id,
       lower(b.time_range) as inicio, upper(b.time_range) as fin, b.pending_expires_at,
       b.starts_at_propuesto, b.ends_at_propuesto, b.cambio_pendiente_expira_at, b.movimientos_cliente,
       coalesce(ps.confirmation_mode, 'approval') as modo
from public.bookings b
left join public.professional_services ps
  on ps.tenant_id = b.tenant_id and ps.professional_id = b.professional_id and ps.service_id = b.service_id
where b.tenant_id = $1 and b.id = $2 and ($3::uuid is null or b.end_customer_id = $3::uuid)
"""
SQL_CARGAR_TURNO_BLOQUEANDO = SQL_CARGAR_TURNO + " for update of b"

# Un lock propio (distinto del de reservas de `alta`, así no hay ciclo con él) serializa la suma de los movimientos
# de un cliente; se toma después del lock del profesional.
SQL_BLOQUEAR_MOVIMIENTOS_CLIENTE = (
    "select pg_advisory_xact_lock(hashtextextended('turnos_movimientos_cliente:' || $1::text || ':' || $2::text, 0))"
)
SQL_MOVIMIENTOS_DEL_CLIENTE = (
    "select coalesce(sum(movimientos_cliente), 0) from public.bookings "
    "where tenant_id = $1 and end_customer_id = $2 and status in ('pending', 'confirmed') "
    "and upper(time_range) > $3::timestamptz"
)
SQL_CONTAR_MOVIMIENTO = (
    "update public.bookings set movimientos_cliente = movimientos_cliente + 1 where tenant_id = $1 and id = $2"
)

SQL_CANCELAR = (
    "update public.bookings set status = 'cancelled' "
    "where tenant_id = $1 and id = $2 and status in ('pending', 'confirmed') returning id"
)

# Acortar el vencimiento al nuevo inicio: un pedido no puede quedar aprobable después de la hora del turno.
SQL_ACORTAR_VENCIMIENTO = (
    "update public.bookings set pending_expires_at = least(pending_expires_at, $3::timestamptz) "
    "where tenant_id = $1 and id = $2 and status = 'pending'"
)

SQL_PROPONER_CAMBIO = (
    "update public.bookings set starts_at_propuesto = $3::timestamptz, ends_at_propuesto = $4::timestamptz, "
    "cambio_pendiente_expira_at = $5::timestamptz "
    "where tenant_id = $1 and id = $2 and status = 'confirmed' and starts_at_propuesto is null returning id"
)

SQL_DESCARTAR_CAMBIO = (
    "update public.bookings set starts_at_propuesto = null, ends_at_propuesto = null, "
    "cambio_pendiente_expira_at = null "
    "where tenant_id = $1 and id = $2 and status = 'confirmed' and starts_at_propuesto is not null returning id"
)


class ErrorDeTurno(Exception):
    """Base de los errores de cancelar, mover y resolver cambios. El canal los traduce a su respuesta."""


class TurnoNoEncontrado(ErrorDeTurno):
    """No existe, es de otro tenant o de otro cliente."""


class TurnoNoModificable(ErrorDeTurno):
    """El turno ya está cancelado o completado, o es un pedido sin aprobar que ya venció."""


class PlazoVencido(ErrorDeTurno):
    """Faltan menos horas que el plazo del negocio: el cliente tiene que contactarlo."""

    def __init__(self, horas_plazo: int) -> None:
        super().__init__(f"plazo de {horas_plazo} horas vencido")
        self.horas_plazo = horas_plazo


class HorarioOcupado(ErrorDeTurno):
    """El horario nuevo choca con otro turno o con el cambio pendiente de otro."""


class HorarioPasado(ErrorDeTurno):
    """El horario pedido ya pasó (o es ahora mismo): nunca se mueve un turno al pasado."""


class TopeDeMovimientos(ErrorDeTurno):
    """El turno (`motivo` 'turno') o el cliente (`motivo` 'cliente') ya hizo todos los movimientos que se permiten."""

    def __init__(self, motivo: Literal["turno", "cliente"]) -> None:
        super().__init__(f"tope de movimientos por {motivo}")
        self.motivo = motivo


class OperacionParaReintentar(ErrorDeTurno):
    """Un deadlock o fallo de serialización persistió tras reintentar una vez: el canal pide reintentar."""


class _ConcurrenciaResidual(Exception):  # noqa: N818
    """Interna: deadlock o serialización; `_con_reintento` la vuelve reintento u `OperacionParaReintentar`."""


class HorarioSinCambios(ErrorDeTurno):
    """El horario pedido es el que el turno ya tiene."""


class CambioYaPendiente(ErrorDeTurno):
    """El turno ya espera la respuesta del negocio por otro cambio de horario."""


class CambioNoPendiente(ErrorDeTurno):
    """El turno no tiene un cambio de horario pendiente (o ya se resolvió)."""


class CambioVencido(ErrorDeTurno):
    """El cambio pendiente venció: no se puede aprobar (el horario original sigue vigente)."""


@dataclass(frozen=True)
class TurnoCancelado:
    id: uuid.UUID
    inicio: datetime
    fin: datetime
    estado_previo: str


@dataclass(frozen=True)
class TurnoMovido:
    id: uuid.UUID
    resultado: ResultadoMovimiento
    inicio: datetime  # el horario vigente del turno (el original si quedó pendiente de aprobación)
    fin: datetime
    inicio_propuesto: datetime | None = None
    fin_propuesto: datetime | None = None
    cambio_pendiente_expira_at: datetime | None = None
    liberados: tuple[AvisoLiberado, ...] = ()  # pending vencidos liberados: su aviso ya está en el outbox
    estado: str | None = None  # el estado del turno después de moverlo directo (`None` si el cambio quedó pendiente)


@dataclass(frozen=True)
class CambioResuelto:
    id: uuid.UUID
    inicio: datetime  # el horario que quedó vigente
    fin: datetime
    aprobado: bool


async def plazo_cancelacion_horas(conn: Any, tenant_id: uuid.UUID) -> int:
    """`cancelacion_plazo_horas` del tenant (0 a 720), o 2 si no está o no es un entero válido."""
    return interpretar(await conn.fetchval(SQL_PLAZO, tenant_id), REGLA_PLAZO_CANCELACION)


async def anticipacion_minima_minutos(conn: Any, tenant_id: uuid.UUID) -> int:
    """`booking_min_notice_minutes` del tenant (0 a 1440), o 30 si no está o no es un entero válido."""
    return interpretar(await conn.fetchval(SQL_ANTICIPACION, tenant_id), lim.ANTICIPACION_MINIMA_MINUTOS)


async def horas_aprobacion_cambio(conn: Any, tenant_id: uuid.UUID) -> int:
    """`booking_approval_timeout_hours` del tenant (1 a 168), o 24 si no está o no es un entero válido."""
    return interpretar(await conn.fetchval(SQL_HORAS_APROBACION, tenant_id), REGLA_HORAS_APROBACION)


def exigir_plazo(inicio: datetime, ahora: datetime, horas_plazo: int) -> None:
    """Levanta `PlazoVencido` si faltan menos de `horas_plazo` horas. Justo en el plazo todavía se permite."""
    if inicio - ahora < timedelta(hours=horas_plazo):
        raise PlazoVencido(horas_plazo)


async def exigir_en_plazo(conn: Any, tenant_id: uuid.UUID, inicio: datetime, ahora: datetime) -> None:
    """Levanta `PlazoVencido` si el turno que empieza en `inicio` ya no se puede cambiar con el plazo del negocio.

    Es la única forma de aplicar el plazo (leerlo del tenant y compararlo): la usan cancelar, mover y los horarios,
    en todos los canales.
    """
    exigir_plazo(inicio, ahora, await plazo_cancelacion_horas(conn, tenant_id))


@asynccontextmanager
async def _en_savepoint(conn: Any, nombre: NombreSavepoint, *, con_horario: bool) -> AsyncIterator[None]:
    """Savepoint de la operación. `con_horario`: hay un horario nuevo que puede chocar (23P01 es `HorarioOcupado`).

    Un deadlock o fallo de serialización (40P01/40001) nunca es un horario ocupado: se levanta como concurrencia
    residual y `_con_reintento` repite la operación entera.
    """
    await conn.execute(f"savepoint {nombre}")
    try:
        yield
    except Exception as error:
        await conn.execute(f"rollback to savepoint {nombre}")
        estado = getattr(error, "sqlstate", None)
        if estado in alta.SQLSTATES_CONCURRENCIA:
            raise _ConcurrenciaResidual(estado) from error
        if con_horario and estado == alta.SQLSTATE_EXCLUSION:
            raise HorarioOcupado(estado) from error
        raise
    await conn.execute(f"release savepoint {nombre}")


async def _con_reintento(operacion: Callable[[], Awaitable[_T]]) -> _T:
    """Repite una vez la operación entera ante un deadlock o serialización; si persiste, `OperacionParaReintentar`."""
    try:
        return await operacion()
    except _ConcurrenciaResidual:
        pass
    try:
        return await operacion()
    except _ConcurrenciaResidual as error:
        raise OperacionParaReintentar(str(error)) from error


async def _cargar_bloqueado(
    conn: Any, tenant_id: uuid.UUID, booking_id: uuid.UUID, end_customer_id: uuid.UUID | None
) -> Any:
    """Toma el lock del profesional (antes que cualquier fila, ARCHITECTURE §7.1) y lee el turno bajo lock."""
    previa = await conn.fetchrow(SQL_CARGAR_TURNO, tenant_id, booking_id, end_customer_id)
    if previa is None:
        raise TurnoNoEncontrado(str(booking_id))
    await bloquear_profesional(conn, tenant_id=tenant_id, profesional_id=previa["professional_id"])
    fila = await conn.fetchrow(SQL_CARGAR_TURNO_BLOQUEANDO, tenant_id, booking_id, end_customer_id)
    if fila is None:
        raise TurnoNoEncontrado(str(booking_id))
    if fila["professional_id"] != previa["professional_id"]:
        # El negocio lo pasó a otra persona mientras se esperaba: se toma el candado de la vigente y se relee, porque
        # la modalidad de la primera lectura se unió contra la anterior.
        await bloquear_profesional(conn, tenant_id=tenant_id, profesional_id=fila["professional_id"])
        fila = await conn.fetchrow(SQL_CARGAR_TURNO_BLOQUEANDO, tenant_id, booking_id, end_customer_id)
    return fila


def exigir_modificable(fila: Any, ahora: datetime) -> None:
    """El turno sigue vigente: `pending` sin vencer o `confirmed`; si no, `TurnoNoModificable` (la regla de todos)."""
    if fila["status"] not in ESTADOS_MODIFICABLES:
        raise TurnoNoModificable(fila["status"])
    vencimiento = fila["pending_expires_at"]
    if fila["status"] == "pending" and vencimiento is not None and vencimiento <= ahora:
        raise TurnoNoModificable("pending_vencido")


async def _auditar(
    conn: Any, accion: str, booking_id: uuid.UUID, canal: CanalDelCambio, **fechas: datetime | None
) -> None:
    metadata: dict[str, Any] = {"canal": canal}
    metadata.update({clave: valor.isoformat() for clave, valor in fechas.items() if valor is not None})
    await registrar(conn, accion, "bookings", booking_id, metadata)


async def cancelar_turno_cliente(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    canal: CanalDelCambio,
    ahora: datetime | None = None,
) -> TurnoCancelado:
    """Cancela el turno del cliente si falta al menos el plazo del negocio (`PlazoVencido` si no)."""
    ahora = ahora or datetime.now(UTC)
    return await _con_reintento(lambda: _cancelar(conn, tenant_id, end_customer_id, booking_id, canal, ahora))


async def _cancelar(
    conn: Any,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    canal: CanalDelCambio,
    ahora: datetime,
) -> TurnoCancelado:
    async with _en_savepoint(conn, "cancelar_cliente", con_horario=False):
        fila = await _cargar_bloqueado(conn, tenant_id, booking_id, end_customer_id)
        exigir_modificable(fila, ahora)
        await exigir_en_plazo(conn, tenant_id, fila["inicio"], ahora)
        if await conn.fetchrow(SQL_CANCELAR, tenant_id, booking_id) is None:
            raise TurnoNoModificable(fila["status"])
        await _auditar(conn, "booking_cancelled_by_customer", booking_id, canal, inicio=fila["inicio"])
    return TurnoCancelado(booking_id, fila["inicio"], fila["fin"], fila["status"])


async def mover_turno_cliente(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    nuevo_inicio: datetime,
    canal: CanalDelCambio,
    ahora: datetime | None = None,
) -> TurnoMovido:
    """Mueve el turno del cliente a `nuevo_inicio` (misma duración y profesional), directo o pidiendo aprobación.

    El horario nuevo nunca puede ser pasado (`HorarioPasado`) y siempre respeta la anticipación mínima del negocio
    (`booking_min_notice_minutes`, 30 si falta; `ReservaRechazada`), sin depender de lo que pase el canal. Libera los
    `pending` vencidos que se solapan, como el alta; los avisos van en `TurnoMovido.liberados`. Ver el docstring del
    módulo para el resto de las reglas.
    """
    ahora = ahora or datetime.now(UTC)
    return await _con_reintento(
        lambda: _mover(conn, tenant_id, end_customer_id, booking_id, nuevo_inicio, canal, ahora)
    )


async def _mover(
    conn: Any,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    nuevo_inicio: datetime,
    canal: CanalDelCambio,
    ahora: datetime,
) -> TurnoMovido:
    async with _en_savepoint(conn, "mover_cliente", con_horario=True):
        fila = await _cargar_bloqueado(conn, tenant_id, booking_id, end_customer_id)
        exigir_modificable(fila, ahora)
        await exigir_en_plazo(conn, tenant_id, fila["inicio"], ahora)
        if nuevo_inicio <= ahora:
            raise HorarioPasado(str(booking_id))
        if nuevo_inicio < ahora + timedelta(minutes=await anticipacion_minima_minutos(conn, tenant_id)):
            raise ReservaRechazada(lim.MOTIVO_ANTICIPACION)
        if nuevo_inicio == fila["inicio"]:
            raise HorarioSinCambios(str(booking_id))
        nuevo_fin = nuevo_inicio + (fila["fin"] - fila["inicio"])
        if fila["starts_at_propuesto"] is not None and fila["cambio_pendiente_expira_at"] > ahora:
            raise CambioYaPendiente(str(booking_id))
        await exigir_tope_de_movimientos(conn, tenant_id, end_customer_id, fila, ahora)
        if fila["starts_at_propuesto"] is not None:
            # vencido y sin revertir todavía: vuelve el original (la base no deja mover mientras siga la propuesta)
            await conn.fetchrow(SQL_DESCARTAR_CAMBIO, tenant_id, booking_id)
            await _auditar(
                conn,
                "booking_change_expired_discarded",
                booking_id,
                canal,
                inicio=fila["inicio"],
                inicio_propuesto=fila["starts_at_propuesto"],
            )
        liberados = await alta.liberar_vencidos_solapados(
            conn, profesional_id=fila["professional_id"], inicio=nuevo_inicio, fin=nuevo_fin
        )
        for liberado in liberados:  # cada pending vencido que pasó a cancelled deja su fila, avise o no
            await _auditar(
                conn, "booking_pending_released_on_move", liberado.booking_id, canal, inicio=liberado.starts_at
            )
        if fila["status"] == "confirmed" and fila["modo"] != "auto":
            movido = await _proponer(conn, tenant_id, booking_id, fila, nuevo_inicio, nuevo_fin, ahora)
            await _auditar(
                conn, "booking_move_requested", booking_id, canal, inicio=fila["inicio"], inicio_propuesto=nuevo_inicio
            )
        else:
            movido = await _mover_directo(conn, tenant_id, booking_id, fila, nuevo_inicio, nuevo_fin)
            await _auditar(
                conn, "booking_moved_by_customer", booking_id, canal, inicio=fila["inicio"], inicio_nuevo=nuevo_inicio
            )
        await conn.execute(SQL_CONTAR_MOVIMIENTO, tenant_id, booking_id)
        avisos = await encolar_avisos_liberados(conn, liberados, origen=_ORIGEN_DEL_CANAL[canal])
    return replace(movido, liberados=avisos)


async def exigir_tope_de_movimientos(
    conn: Any, tenant_id: uuid.UUID, end_customer_id: uuid.UUID, fila: Any, ahora: datetime, *, bloquear: bool = True
) -> None:
    """Levanta `TopeDeMovimientos` si el turno o su cliente ya no pueden hacer más movimientos. No escribe nada.

    Al mover se toma el lock por cliente antes de sumar (dos movimientos simultáneos no pasan los dos el último lugar).
    Al solo ofrecer horarios (`bloquear=False`) no hace falta: la revisión que cuenta es la de mover.
    """
    if fila["movimientos_cliente"] >= MAX_MOVIMIENTOS_POR_TURNO:
        raise TopeDeMovimientos("turno")
    if bloquear:
        await conn.execute(SQL_BLOQUEAR_MOVIMIENTOS_CLIENTE, str(tenant_id), str(end_customer_id))
    hechos = await conn.fetchval(SQL_MOVIMIENTOS_DEL_CLIENTE, tenant_id, end_customer_id, ahora)
    if int(hechos or 0) >= MAX_MOVIMIENTOS_POR_CLIENTE:
        raise TopeDeMovimientos("cliente")


async def _mover_directo(
    conn: Any, tenant_id: uuid.UUID, booking_id: uuid.UUID, fila: Any, nuevo_inicio: datetime, nuevo_fin: datetime
) -> TurnoMovido:
    resultado = await alta.mover_turno(
        conn,
        tenant_id=tenant_id,
        booking_id=booking_id,
        profesional_id=fila["professional_id"],
        inicio=nuevo_inicio,
        fin=nuevo_fin,
        concurrencia_como_choque=False,
    )
    if resultado == "choque":
        raise HorarioOcupado(str(booking_id))
    if resultado == "no_existe":
        raise TurnoNoEncontrado(str(booking_id))
    if fila["status"] == "pending":
        # nuevo_inicio es futuro (se exigió arriba): el vencimiento acortado nunca queda en el pasado
        await conn.execute(SQL_ACORTAR_VENCIMIENTO, tenant_id, booking_id, nuevo_inicio)
    return TurnoMovido(booking_id, "movido", nuevo_inicio, nuevo_fin, estado=fila["status"])


async def _proponer(
    conn: Any,
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    fila: Any,
    nuevo_inicio: datetime,
    nuevo_fin: datetime,
    ahora: datetime,
) -> TurnoMovido:
    horas = await horas_aprobacion_cambio(conn, tenant_id)
    # nunca se puede aprobar una propuesta con su horario (o el del original) ya pasado
    vence = min(ahora + timedelta(hours=horas), fila["inicio"], nuevo_inicio)
    if await conn.fetchrow(SQL_PROPONER_CAMBIO, tenant_id, booking_id, nuevo_inicio, nuevo_fin, vence) is None:
        raise CambioYaPendiente(str(booking_id))
    return TurnoMovido(
        booking_id, "pendiente_de_aprobacion", fila["inicio"], fila["fin"], nuevo_inicio, nuevo_fin, vence
    )


async def aprobar_cambio_horario(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    booking_id: uuid.UUID,
    canal: CanalDelCambio = "staff",
    ahora: datetime | None = None,
) -> CambioResuelto:
    """El negocio acepta el cambio: el horario propuesto pasa a ser el del turno.

    No se aprueba un cambio vencido, uno cuyo horario propuesto ya pasó ni uno de un turno cuyo horario original ya
    empezó (`CambioVencido`).
    """
    ahora = ahora or datetime.now(UTC)
    return await _con_reintento(lambda: _aprobar(conn, tenant_id, booking_id, canal, ahora))


async def _aprobar(
    conn: Any, tenant_id: uuid.UUID, booking_id: uuid.UUID, canal: CanalDelCambio, ahora: datetime
) -> CambioResuelto:
    async with _en_savepoint(conn, "resolver_cambio", con_horario=True):
        fila = await _cargar_bloqueado(conn, tenant_id, booking_id, None)
        if fila["status"] != "confirmed" or fila["starts_at_propuesto"] is None:
            raise CambioNoPendiente(str(booking_id))
        if fila["cambio_pendiente_expira_at"] <= ahora or min(fila["starts_at_propuesto"], fila["inicio"]) <= ahora:
            raise CambioVencido(str(booking_id))
        try:
            aplicado = await alta.aplicar_cambio_pendiente(conn, tenant_id=tenant_id, booking_id=booking_id)
        except Exception as error:
            if getattr(error, "sqlstate", None) == SQLSTATE_CHECK:
                raise CambioVencido(str(booking_id)) from error
            raise
        if not aplicado:
            raise CambioNoPendiente(str(booking_id))
        await _auditar(
            conn,
            "booking_change_approved",
            booking_id,
            canal,
            inicio=fila["inicio"],
            inicio_propuesto=fila["starts_at_propuesto"],
        )
    return CambioResuelto(booking_id, fila["starts_at_propuesto"], fila["ends_at_propuesto"], True)


async def rechazar_cambio_horario(
    conn: Any, *, tenant_id: uuid.UUID, booking_id: uuid.UUID, canal: CanalDelCambio = "staff"
) -> CambioResuelto:
    """El negocio rechaza el cambio: el turno conserva su horario original. Sirve también si ya venció."""
    return await _con_reintento(lambda: _rechazar(conn, tenant_id, booking_id, canal))


async def _rechazar(conn: Any, tenant_id: uuid.UUID, booking_id: uuid.UUID, canal: CanalDelCambio) -> CambioResuelto:
    async with _en_savepoint(conn, "resolver_cambio", con_horario=False):
        fila = await _cargar_bloqueado(conn, tenant_id, booking_id, None)
        if fila["status"] != "confirmed" or fila["starts_at_propuesto"] is None:
            raise CambioNoPendiente(str(booking_id))
        if await conn.fetchrow(SQL_DESCARTAR_CAMBIO, tenant_id, booking_id) is None:
            raise CambioNoPendiente(str(booking_id))
        await _auditar(
            conn,
            "booking_change_rejected",
            booking_id,
            canal,
            inicio=fila["inicio"],
            inicio_propuesto=fila["starts_at_propuesto"],
        )
    return CambioResuelto(booking_id, fila["inicio"], fila["fin"], False)
