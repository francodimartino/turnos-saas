"""Sincroniza el evento de Google Calendar de un turno: la fila `sincronizacion_calendar` (ARCHITECTURE.md §6.4).

La web de reservas encola esta fila, en la transacción del cambio, cuando reserva un turno confirmado, lo mueve o lo
cancela. La fila solo nombra el turno: el estado que se refleja en el calendario se lee acá, al procesarla (con
`leer_turno_calendar`), no al encolar. Así dos cambios seguidos, un turno cancelado antes de procesar su creación o un
cambio de horario que espera la aprobación del negocio (el horario vigente sigue siendo el original) terminan bien sin
depender del orden en que se procesen las filas.

Qué se le hace al calendario según el estado del turno (el mismo criterio que el panel y el bot):
- `confirmed`: crea el evento, o lo reescribe si ya hay uno guardado (movimiento);
- `cancelled`: lo borra, si había (un evento que ya no existe en Google no es un error);
- `pending` y `completed`: no toca nada. Un pendiente nunca va al calendario.
Sin Calendar conectado para el profesional, la fila se completa sin error.

Idempotencia. El evento se crea con un id que sale del turno (`id_evento_de_turno`): si el proceso muere después de que
Google lo creó y antes de guardar su id, el reintento lo pide con el mismo id, Google responde 409 y `platform_calendar`
lo deja al día en vez de crear otro. Si el evento se borró a mano en Google (404 o 410 al reescribirlo), se crea de
nuevo con otro id estable derivado del borrado. Al cancelar un turno sin evento guardado se intenta borrar el id
determinístico: un evento que quedó huérfano por esa muerte no sobrevive a la cancelación.

Después de aplicar se vuelve a leer el turno: si cambió mientras se hablaba con Google (alguien lo canceló o lo
movió), se aplica de nuevo, hasta `MAX_PASADAS` veces. Eso cubre dos instancias procesando filas del mismo turno
a la vez.

Las llamadas a Google tienen timeout explícito (`plazo_llamada_seg` para el conjunto y el del cliente HTTP por pedido)
y ninguna ocurre dentro de una transacción: cada lectura de la base abre y cierra la suya (`ConexionBajoDemanda`). El id
del evento se guarda aparte, con una escritura que no se interrumpe a la mitad. Nada de lo que se loguea lleva el nombre
del cliente ni el texto del evento: solo ids internos y un motivo corto.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import httpx
from platform_calendar import (
    AccionSync,
    ConfigGoogle,
    ErrorApiCalendar,
    ErrorCalendar,
    ErrorConexionEliminada,
    ErrorConfiguracionCalendar,
    ErrorRedCalendar,
    ErrorTokenVencido,
    ResultadoSync,
    ServicioCalendario,
    crear_calendario,
)
from platform_secrets import Secreto, crear_almacen
from platform_tenancy import ConexionBajoDemanda, tenant_tx
from turnos_negocio.calendario import evento_de_turno, id_evento_de_turno

from enviador_app.config import PLAZO_CALENDARIO_SEG
from enviador_app.espera import esperar_hasta_el_final

log = logging.getLogger("enviador_app.calendario")

MAX_PASADAS = 3
TIPO_INTEGRACION = "google_calendar"  # el tipo con el que el dashboard guarda la integración de cada profesional
ESTADOS_QUE_VAN_AL_CALENDARIO = ("confirmed", "cancelled")
_SQL_LEER = "select * from public.leer_turno_calendar($1)"
_SQL_GUARDAR = "select public.guardar_evento_calendar($1, $2)"

MOTIVO_NO_CONFIGURADO = "calendario_no_configurado"
MOTIVO_TOKEN_VENCIDO = "token_vencido"  # noqa: S105 - código de un motivo, no una credencial
MOTIVO_RED = "error_red"
MOTIVO_PLAZO = "plazo_calendario"
MOTIVO_INESPERADO = "error_inesperado"
MOTIVO_EVENTO_SIN_GUARDAR = "evento_sin_guardar"
MOTIVO_CAMBIANTE = "turno_cambiante"
_ESTADOS_HTTP_QUE_SE_REINTENTAN = frozenset({401, 403, 408, 425, 429})


@dataclass(frozen=True)
class TurnoDeCalendario:
    """Lo que `leer_turno_calendar` devuelve: el estado vigente del turno, sin teléfono ni email."""

    turno_id: uuid.UUID
    estado: str
    profesional_id: uuid.UUID
    evento_id: str | None
    inicio: datetime
    fin: datetime
    servicio: str
    cliente: str | None
    cliente_anonimizado: bool

    @classmethod
    def desde_fila(cls, fila: Any) -> "TurnoDeCalendario":
        return cls(
            turno_id=fila["booking_id"],
            estado=fila["estado"],
            profesional_id=fila["profesional_id"],
            evento_id=fila["evento_id"],
            inicio=fila["inicio"],
            fin=fila["fin"],
            servicio=fila["servicio"],
            cliente=fila["cliente"],
            cliente_anonimizado=bool(fila["cliente_anonimizado"]),
        )


@dataclass(frozen=True)
class ResultadoCalendario:
    """Cómo terminó una fila de sincronización: `sincronizado` (se creó, movió o borró el evento, o ya estaba al día),
    `sin_calendar` (el profesional no conectó Calendar), `ignorado` (el estado del turno no va al calendario) o
    `sin_turno` (el turno o la fila ya no existen)."""

    tipo: str
    evento_id: str | None = None


class FalloCalendario(Exception):
    """La sincronización no se pudo hacer. `motivo` es un código corto, sin datos de la persona ni texto de Google.

    `permanente`: reintentar no lo arregla (Google rechazó el pedido por su forma). `evento_a_limpiar`: el id de un
    evento que se quiso borrar y sigue en Google con los datos de la persona."""

    def __init__(self, motivo: str, *, permanente: bool = False, evento_a_limpiar: str | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.permanente = permanente
        self.evento_a_limpiar = evento_a_limpiar


def _motivo_de(error: Exception) -> tuple[str, bool]:
    """Motivo corto y si es permanente, a partir de lo que falló al hablar con Google."""
    if isinstance(error, ErrorTokenVencido):
        return MOTIVO_TOKEN_VENCIDO, False
    if isinstance(error, ErrorRedCalendar):
        return MOTIVO_RED, False
    if isinstance(error, ErrorConfiguracionCalendar):
        return MOTIVO_NO_CONFIGURADO, False
    if isinstance(error, ErrorApiCalendar):
        permanente = 400 <= error.status < 500 and error.status not in _ESTADOS_HTTP_QUE_SE_REINTENTAN
        return f"http_{error.status}", permanente
    if isinstance(error, ErrorCalendar):
        return "error_calendar", False
    return MOTIVO_INESPERADO, False


async def aplicar_turno(servicio: ServicioCalendario, turno: TurnoDeCalendario) -> ResultadoSync:
    """Deja el calendario como dice el turno. No guarda nada: devuelve el id que corresponde guardar."""
    if turno.estado not in ESTADOS_QUE_VAN_AL_CALENDARIO:
        return ResultadoSync(AccionSync.IGNORADO, turno.evento_id)
    if turno.estado == "cancelled":
        return await _retirar(servicio, turno)
    evento = _evento(turno, id_externo=turno.evento_id, id_a_crear=id_evento_de_turno(turno.turno_id))
    try:
        return await servicio.sincronizar_evento(turno.profesional_id, evento)
    except ErrorApiCalendar as error:
        if not turno.evento_id or error.status not in (404, 410):
            raise
    # el evento se borró a mano en Google: se crea de nuevo, con otro id que Google acepta y que es estable
    nuevo = _evento(turno, id_externo=None, id_a_crear=id_evento_de_turno(turno.turno_id, turno.evento_id))
    return await servicio.sincronizar_evento(turno.profesional_id, nuevo)


async def _retirar(servicio: ServicioCalendario, turno: TurnoDeCalendario) -> ResultadoSync:
    if turno.evento_id:
        return await servicio.retirar_evento(turno.profesional_id, turno.evento_id)
    # Sin id guardado: si una creación murió antes de guardarlo, el evento quedó en Google con el id determinístico.
    # Es una limpieza de mejor esfuerzo: si falla no hay un evento conocido que reportar.
    try:
        await servicio.retirar_evento(turno.profesional_id, id_evento_de_turno(turno.turno_id))
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - no se conoce ningún evento: no es un fallo de la fila
        log.warning("limpieza_de_evento_huerfano_fallida", extra={"motivo": _motivo_de(error)[0]})
    return ResultadoSync(AccionSync.IGNORADO, None)


def _evento(turno: TurnoDeCalendario, *, id_externo: str | None, id_a_crear: str) -> Any:
    return evento_de_turno(
        servicio=turno.servicio,
        cliente_nombre=turno.cliente,
        cliente_anonimizado=turno.cliente_anonimizado,
        inicio=turno.inicio,
        fin=turno.fin,
        id_externo=id_externo,
        id_a_crear=None if id_externo else id_a_crear,
    )


class SincronizadorCalendario:
    """Atiende una fila `sincronizacion_calendar`. Un proceso, una caché de tokens de acceso por integración."""

    def __init__(
        self,
        pool: Any,
        *,
        google: ConfigGoogle | None,
        cliente_http: httpx.AsyncClient,
        plazo_llamada_seg: float = PLAZO_CALENDARIO_SEG,
        plazo_registro_seg: float = 5.0,
        reloj: Callable[[], float] = time.time,
    ) -> None:
        self._pool = pool
        self._google = google
        self._http = cliente_http
        self._plazo_llamada = plazo_llamada_seg
        self._plazo_registro = plazo_registro_seg
        self._reloj = reloj
        self._tokens: dict[uuid.UUID, tuple[Secreto, float]] = {}

    async def sincronizar(self, fila: Any) -> ResultadoCalendario:
        """Deja el calendario como está el turno de la fila. Lanza `FalloCalendario` si no se pudo; `CancelledError` si
        cortan (plazo de la fila o apagado): nada queda a medias, y el reintento no duplica el evento."""
        tenant, outbox = fila["tenant_id"], fila["id"]
        base = ConexionBajoDemanda(lambda: tenant_tx(self._pool, tenant))
        esperado: TurnoDeCalendario | None = None
        ultimo: ResultadoCalendario | None = None
        for _ in range(MAX_PASADAS):
            turno = await self._leer(base, outbox)
            if turno is None:
                return ResultadoCalendario("sin_turno")
            if esperado is not None and turno == esperado and ultimo is not None:
                return ultimo  # lo aplicado sigue siendo el estado del turno
            ultimo, evento = await self._aplicar(base, outbox, turno)
            if ultimo.tipo != "sincronizado":
                return ultimo
            esperado = replace(turno, evento_id=evento)
        raise FalloCalendario(MOTIVO_CAMBIANTE)  # el turno no deja de cambiar: la pasada siguiente lo retoma

    async def _leer(self, base: ConexionBajoDemanda, outbox: uuid.UUID) -> TurnoDeCalendario | None:
        fila = await base.fetchrow(_SQL_LEER, outbox)
        return None if fila is None else TurnoDeCalendario.desde_fila(fila)

    async def _aplicar(
        self, base: ConexionBajoDemanda, outbox: uuid.UUID, turno: TurnoDeCalendario
    ) -> tuple[ResultadoCalendario, str | None]:
        """Una pasada: habla con Google y guarda el id del evento. Devuelve el resultado y el id que quedó guardado."""
        if turno.estado not in ESTADOS_QUE_VAN_AL_CALENDARIO:
            return ResultadoCalendario("ignorado", turno.evento_id), turno.evento_id
        almacen = crear_almacen(base)
        try:
            integracion = await almacen.buscar(TIPO_INTEGRACION, turno.profesional_id)
        except Exception as error:  # noqa: BLE001 - la base no respondió: se reintenta
            motivo, permanente = _motivo_de(error)
            raise FalloCalendario(motivo, permanente=permanente) from None
        if integracion is None:
            return ResultadoCalendario("sin_calendar", turno.evento_id), turno.evento_id
        if self._google is None:
            raise FalloCalendario(MOTIVO_NO_CONFIGURADO)
        servicio = crear_calendario(self._google, almacen, self._http, self._reloj, self._tokens)
        try:
            resultado = await asyncio.wait_for(aplicar_turno(servicio, turno), self._plazo_llamada)
        except ErrorConexionEliminada:
            return ResultadoCalendario("sin_calendar", turno.evento_id), turno.evento_id  # lo desconectaron en el medio
        except asyncio.TimeoutError:  # noqa: UP041 - en 3.10 no es el mismo tipo que TimeoutError
            raise FalloCalendario(MOTIVO_PLAZO, evento_a_limpiar=_a_limpiar(turno)) from None
        except Exception as error:  # noqa: BLE001 - cualquier fallo de Google o de la base se traduce a un motivo
            motivo, permanente = _motivo_de(error)
            raise FalloCalendario(motivo, permanente=permanente, evento_a_limpiar=_a_limpiar(turno)) from None
        if resultado.accion in (AccionSync.SIN_CONEXION, AccionSync.IGNORADO):
            tipo = "sin_calendar" if resultado.accion is AccionSync.SIN_CONEXION else "ignorado"
            return ResultadoCalendario(tipo, turno.evento_id), turno.evento_id
        if resultado.event_id != turno.evento_id:
            await self._guardar(base, outbox, resultado.event_id)
        return ResultadoCalendario("sincronizado", resultado.event_id), resultado.event_id

    async def _guardar(self, base: ConexionBajoDemanda, outbox: uuid.UUID, evento: str | None) -> None:
        """Guarda el id del evento con una escritura que no se interrumpe a la mitad: si cortan a quien espera, termina
        (o vence su plazo y se deshace) antes de que siga el corte. Un id que no se guardó no se pierde: el evento tiene
        un id determinístico y el reintento lo reencuentra en vez de crear otro."""
        tarea = asyncio.ensure_future(
            asyncio.wait_for(base.fetchval(_SQL_GUARDAR, outbox, evento), self._plazo_registro)
        )
        try:
            await asyncio.shield(tarea)
        except asyncio.CancelledError:
            try:
                await esperar_hasta_el_final(tarea)
            finally:
                if tarea.done() and not tarea.cancelled():
                    tarea.exception()  # la da por leída: el corte sigue su camino y esta escritura ya no importa
            raise
        except Exception as error:  # noqa: BLE001 - plazo vencido o base caída
            log.warning("evento_sin_guardar", extra={"outbox_id": str(outbox), "error": type(error).__name__})
            raise FalloCalendario(MOTIVO_EVENTO_SIN_GUARDAR) from None


def _a_limpiar(turno: TurnoDeCalendario) -> str | None:
    """El evento que quedaría en Google con los datos de la persona si falla borrarlo: el que el turno guardó."""
    return turno.evento_id if turno.estado == "cancelled" else None
