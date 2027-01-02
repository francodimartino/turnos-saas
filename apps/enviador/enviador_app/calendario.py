"""Sincroniza el evento de Google Calendar de un turno: la fila `sincronizacion_calendar` (ARCHITECTURE.md §6.4).

La web de reservas encola esta fila, en la transacción del cambio, cuando reserva un turno confirmado, lo mueve o lo
cancela; la base también, una por turno futuro confirmado, al cambiar la cuenta de Google de un profesional. El id con
el que se crea el evento puede ser uno nuevo, en `calendar_id_traspaso`: lo pone un traspaso y cualquier retiro de la
conexión (baja, pérdida del permiso, cambio de la cuenta del perfil o de Google).
La fila solo nombra el turno: el estado que se refleja en el calendario se
lee acá, al procesarla (con `leer_turno_calendar`), no al encolar. Así dos cambios seguidos, un turno cancelado antes
de procesar su creación o un cambio de horario que espera la aprobación del negocio (el horario vigente sigue siendo
el original) terminan bien sin depender del orden en que se procesen las filas.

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

Traspasos. La fila que encola un traspaso trae además a quién pasó el turno y con qué id se crea su evento. Si al
procesarla el turno ya tuvo otro traspaso, retira ese id de la agenda de aquella persona (un intento anterior pudo
crearlo); si no puede, lo anota para la limpieza diaria, salvo que esa persona no haya podido crearlo por no tener
Calendar ni haberlo tenido desde que se encoló la fila (`registrar_sobrante_calendar`). Unos `params` de traspaso que no
cumplen el esquema cierran la fila como `failed` (`payload_invalido`), sin reintentos.

Reclamo perdido. Si esta instancia tardó más que su arriendo y otra reclamó la fila, la base se niega a guardar el id
(`guardar_evento_calendar` devuelve `false` y no cambia nada), pero lo que esta instancia ya escribió en Google salió
de un estado que puede estar viejo: el turno pudo cancelarse, moverse o anonimizarse, y la nueva dueña pudo ya
sincronizarlo y cerrar la fila (un POST atrasado que da 409 reescribe el cuerpo viejo). Por eso, cuando la pasada
falla, o termina sin guardar nada, se pregunta a la base si el reclamo sigue vigente (`calendar_reclamo_vigente`, que
devuelve además el turno como está ahora aunque la fila esté cerrada). Si se perdió, esta instancia sale con
`reclamo_perdido`: no guarda ningún id, no cierra ni reprograma la fila y no la reaplica con el estado viejo. Deja el
evento como dice el turno ahora (`_reconciliar`: lo reescribe, lo anonimiza o lo borra, y retira el que creó esta
pasada si el turno no debe tenerlo) y relee el turno después de escribir, hasta `MAX_PASADAS` veces, porque el bot y
el panel cancelan o mueven un turno sin encolar una sincronización y la escritura puede tardar hasta
`plazo_llamada_seg` (40 s). Todo camino que no deje el evento resuelto (no poder comprobar el reclamo ni al
reintentar, una falla o desconexión de Google, un turno que no deja de cambiar) lo registra en `audit_log` con
`registrar_sobrante_calendar`, para la limpieza diaria. Límite: si ni siquiera se puede registrar, solo queda el log.

Las llamadas a Google tienen timeout explícito (`plazo_llamada_seg` para el conjunto y el del cliente HTTP por pedido)
y ninguna ocurre dentro de una transacción: cada lectura de la base abre y cierra la suya (`ConexionBajoDemanda`). El id
del evento se guarda aparte, con una escritura que no se interrumpe a la mitad. Nada de lo que se loguea lleva el nombre
del cliente ni el texto del evento: solo ids internos y un motivo corto.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, TypeVar

import httpx
from platform_calendar import (
    AccionSync,
    ConfigGoogle,
    ErrorApiCalendar,
    ErrorCalendar,
    ErrorConexionEliminada,
    ErrorConfiguracionCalendar,
    ErrorLecturaIntegracion,
    ErrorRedCalendar,
    ErrorTokenVencido,
    ResultadoSync,
    ServicioCalendario,
    crear_calendario,
)
from platform_secrets import Secreto, crear_almacen
from platform_tenancy import ConexionBajoDemanda, tenant_tx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from turnos_negocio.calendario import evento_de_turno, id_evento_de_turno, id_para_crear
from turnos_negocio.parametros_aviso import ParametrosDeAvisoInvalidos

from enviador_app.config import PLAZO_CALENDARIO_SEG
from enviador_app.espera import esperar_hasta_el_final

log = logging.getLogger("enviador_app.calendario")
T = TypeVar("T")

MAX_PASADAS = 3
TIPO_INTEGRACION = "google_calendar"  # el tipo con el que el dashboard guarda la integración de cada profesional
ESTADOS_QUE_VAN_AL_CALENDARIO = ("confirmed", "cancelled")
_SQL_LEER = "select * from public.leer_turno_calendar($1)"
# El segundo parámetro es el token del reclamo: el `attempts` de la fila que devolvió el reclamo del outbox. Si otra
# instancia la reclamó después, la base no escribe y devuelve `false`.
_SQL_GUARDAR = "select public.guardar_evento_calendar($1, $2, $3, $4, $5)"
_SQL_RECLAMO_VIGENTE = "select * from public.calendar_reclamo_vigente($1, $2)"  # vigente y el turno de la fila
_SQL_SOBRANTE = "select public.registrar_sobrante_calendar($1, $2, $3, $4)"

MOTIVO_NO_CONFIGURADO = "sin_config_google"
MOTIVO_TOKEN_VENCIDO = "token_vencido"  # noqa: S105 - código de un motivo, no una credencial
MOTIVO_RED = "error_red"
MOTIVO_BASE = "error_base"  # la base falló al leer la integración o su token: se reintenta
MOTIVO_PLAZO = "plazo_calendario"
MOTIVO_INESPERADO = "error_inesperado"
MOTIVO_EVENTO_SIN_GUARDAR = "evento_sin_guardar"
MOTIVO_CAMBIANTE = "turno_cambiante"
MOTIVO_SIN_INTEGRACION = "sin_integracion"
MOTIVO_RECLAMO_PERDIDO = "reclamo_perdido"
MOTIVO_TRASPASO = "traspaso"  # la limpieza lo borra aunque el turno haya vuelto a esa persona
_MOTIVOS_DE_CREACION_DUDOSA = frozenset(
    {MOTIVO_RED, MOTIVO_PLAZO, MOTIVO_EVENTO_SIN_GUARDAR, MOTIVO_INESPERADO, MOTIVO_CAMBIANTE}
)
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
    # La regla de la base (`leer_turno_calendar`): el evento puede tener un nombre que ya no debe estar, porque el turno
    # está cancelado o la ficha anonimizada, en cualquier estado del turno. Acá no se recalcula.
    a_limpiar: bool
    id_traspaso: str | None = None  # con qué id se crea su evento desde el último traspaso o retiro de la conexión

    @property
    def id_fijo(self) -> str:
        """El id con el que se crea el evento de este turno, el mismo que usa quien hizo el cambio."""
        return id_para_crear(self.turno_id, self.id_traspaso)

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
            a_limpiar=bool(fila["a_limpiar"]),
            id_traspaso=fila.get("id_traspaso"),
        )


@dataclass(frozen=True)
class ResultadoCalendario:
    """Cómo terminó una fila de sincronización: `sincronizado` (se creó, movió o borró el evento, o ya estaba al día),
    `sin_calendar` (el profesional no conectó Calendar), `ignorado` (el estado del turno no va al calendario) o
    `sin_turno` (el turno o la fila ya no existen) o `reclamo_perdido` (otra instancia reclamó la fila mientras esta
    hablaba con Google: esta no escribe nada más y la fila es de la otra)."""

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


class _ParametrosDeTraspaso(BaseModel):
    """Lo que un traspaso suma a los `params` de la fila: a quién pasó el turno y con qué id se crea su evento. Van los
    dos o ninguno (una fila que no viene de un traspaso no los trae)."""

    model_config = ConfigDict(extra="ignore")

    profesional_id: uuid.UUID | None = None
    # lo que Google acepta como id de un evento nuevo
    evento_id: str | None = Field(default=None, min_length=5, max_length=1024, pattern=r"^[a-v0-9]+$")

    @model_validator(mode="after")
    def _van_juntos(self) -> "_ParametrosDeTraspaso":
        if (self.profesional_id is None) != (self.evento_id is None):
            raise ValueError("profesional_id y evento_id van juntos")
        return self


def _motivo_de(error: Exception) -> tuple[str, bool]:
    """Motivo corto y si es permanente, a partir de lo que falló al hablar con Google."""
    if isinstance(error, ErrorTokenVencido):
        return MOTIVO_TOKEN_VENCIDO, False
    if isinstance(error, ErrorRedCalendar):
        return MOTIVO_RED, False
    if isinstance(error, ErrorLecturaIntegracion):
        return MOTIVO_BASE, False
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
    if _es_evento_a_anonimizar(turno):
        return await _anonimizar(servicio, turno)
    if turno.estado not in ESTADOS_QUE_VAN_AL_CALENDARIO:
        return ResultadoSync(AccionSync.IGNORADO, turno.evento_id)
    if turno.estado == "cancelled":
        return await _retirar(servicio, turno)
    evento = _evento(turno, id_externo=turno.evento_id, id_a_crear=turno.id_fijo)
    try:
        return await servicio.sincronizar_evento(turno.profesional_id, evento)
    except ErrorApiCalendar as error:
        if not turno.evento_id or error.status not in (404, 410):
            raise
    # el evento se borró a mano en Google: se crea de nuevo, con otro id que Google acepta y que es estable
    nuevo = _evento(turno, id_externo=None, id_a_crear=id_evento_de_turno(turno.turno_id, turno.evento_id))
    return await servicio.sincronizar_evento(turno.profesional_id, nuevo)


def _es_evento_a_anonimizar(turno: TurnoDeCalendario) -> bool:
    """Un turno que ya no va al calendario (terminado, o cualquier otro estado que no sea confirmado ni cancelado) cuyo
    evento sigue con el nombre de una persona que borró sus datos."""
    return turno.estado not in ESTADOS_QUE_VAN_AL_CALENDARIO and turno.cliente_anonimizado and bool(turno.evento_id)


async def _anonimizar(servicio: ServicioCalendario, turno: TurnoDeCalendario) -> ResultadoSync:
    """Reescribe el evento sin los datos de la persona. Si el evento ya no existe en Google, no hay nada que limpiar y
    el turno queda sin id: no se crea uno nuevo para un turno que ya terminó."""
    try:
        return await servicio.sincronizar_evento(turno.profesional_id, _evento(turno, id_externo=turno.evento_id))
    except ErrorApiCalendar as error:
        if error.status not in (404, 410):
            raise
    return ResultadoSync(AccionSync.BORRADO, None)


async def _retirar(servicio: ServicioCalendario, turno: TurnoDeCalendario) -> ResultadoSync:
    # Sin id guardado, una creación que murió antes de guardarlo pudo dejar el evento en Google con el id
    # determinístico: se lo borra igual. Si el borrado falla, la falla se propaga (reintento y, al final, limpieza
    # visible): un evento con el nombre de la persona no puede quedar en Google sin que nadie se entere.
    return await servicio.retirar_evento(turno.profesional_id, turno.evento_id or turno.id_fijo)


def _evento(turno: TurnoDeCalendario, *, id_externo: str | None, id_a_crear: str | None = None) -> Any:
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
        """Deja el calendario como está el turno de la fila. Lanza `FalloCalendario` si no se pudo,
        `ParametrosDeAvisoInvalidos` si los `params` no cumplen el esquema (antes de leer nada) y `CancelledError` si
        cortan (plazo de la fila o apagado): nada queda a medias, y el reintento no duplica el evento."""
        tenant, outbox, reclamo = fila["tenant_id"], fila["id"], fila["attempts"]
        base = ConexionBajoDemanda(lambda: tenant_tx(self._pool, tenant))
        destino, anotado = _datos_del_traspaso(fila)
        esperado: TurnoDeCalendario | None = None
        ultimo: ResultadoCalendario | None = None
        for _ in range(MAX_PASADAS):
            turno = await self._leer(base, outbox)
            if turno is None:
                return ResultadoCalendario("sin_turno")
            if destino is not None and anotado is not None and turno.id_traspaso != anotado:
                # Otro traspaso posterior encoló la suya. Un intento anterior de esta fila (o la creación inmediata)
                # pudo crear el evento sin que nadie guardara su id: se retira de la agenda de su destino.
                anterior = replace(turno, profesional_id=destino)
                await self._retirar_del_anterior(base, outbox, anterior, anotado, MOTIVO_TRASPASO)
                return ResultadoCalendario("ignorado", turno.evento_id)
            if esperado is not None and turno == esperado and ultimo is not None:
                return ultimo  # lo aplicado sigue siendo el estado del turno
            ultimo, evento, reintentar = await self._aplicar(base, outbox, reclamo, turno)
            if ultimo.tipo != "sincronizado":
                return ultimo
            esperado = None if reintentar else replace(turno, evento_id=evento)
        raise FalloCalendario(MOTIVO_CAMBIANTE)  # el turno no deja de cambiar: la pasada siguiente lo retoma

    async def _leer(self, base: ConexionBajoDemanda, outbox: uuid.UUID) -> TurnoDeCalendario | None:
        fila = await base.fetchrow(_SQL_LEER, outbox)
        return None if fila is None else TurnoDeCalendario.desde_fila(fila)

    async def _aplicar(
        self, base: ConexionBajoDemanda, outbox: uuid.UUID, reclamo: int, turno: TurnoDeCalendario
    ) -> tuple[ResultadoCalendario, str | None, bool]:
        """Una pasada: habla con Google y guarda el id del evento. Devuelve el resultado, el id que quedó guardado y si
        hay que volver a leer el turno y aplicar de nuevo (otro proceso guardó un evento distinto mientras tanto).
        Si la pasada falla (Google, el plazo, el guardado) y el reclamo ya no es de esta instancia, o no se puede
        comprobar, lo que haya llegado a escribir en Google se reconcilia igual que en `_reclamo_perdido`; si el
        reclamo sigue vigente, el fallo sigue su camino (reintento o registro)."""
        try:
            return await self._pasada(base, outbox, reclamo, turno)
        except FalloCalendario as fallo:
            estado = await self._estado_del_reclamo(base, outbox, reclamo)
            if estado is not None and estado["vigente"]:
                if _de_otra_persona(estado, turno) and turno.estado == "confirmed":
                    # Google pudo escribir aunque la respuesta no haya llegado, y el reintento ya no mira esa agenda.
                    posible = turno.evento_id or turno.id_fijo
                    await self._retirar_del_anterior(base, outbox, turno, posible)
                raise
            # sin poder comprobarlo se toma como perdido: lo escrito en Google queda reconciliado o registrado, y si la
            # fila seguía siendo nuestra la retoma el reclamo al vencer el arriendo
            return await self._reclamo_perdido(base, outbox, reclamo, turno, None, estado, fallo.evento_a_limpiar)

    async def _pasada(
        self, base: ConexionBajoDemanda, outbox: uuid.UUID, reclamo: int, turno: TurnoDeCalendario
    ) -> tuple[ResultadoCalendario, str | None, bool]:
        if turno.estado not in ESTADOS_QUE_VAN_AL_CALENDARIO and not _es_evento_a_anonimizar(turno):
            return ResultadoCalendario("ignorado", turno.evento_id), turno.evento_id, False
        almacen = crear_almacen(base)
        try:
            integracion = await almacen.buscar(TIPO_INTEGRACION, turno.profesional_id)
        except Exception as error:  # noqa: BLE001 - la base no respondió: se reintenta
            motivo, permanente = _motivo_de(error)
            raise FalloCalendario(motivo, permanente=permanente, evento_a_limpiar=_a_limpiar(turno, motivo)) from None
        if integracion is None:
            return self._sin_calendario(turno)
        if self._google is None:
            raise FalloCalendario(MOTIVO_NO_CONFIGURADO, evento_a_limpiar=_a_limpiar(turno, MOTIVO_NO_CONFIGURADO))
        servicio = crear_calendario(self._google, almacen, self._http, self._reloj, self._tokens)
        try:
            resultado = await self._con_google(aplicar_turno(servicio, turno), turno)
        except ErrorConexionEliminada:
            return self._desconectado_en_el_medio(turno)
        if resultado.accion in (AccionSync.SIN_CONEXION, AccionSync.IGNORADO):
            tipo = "sin_calendar" if resultado.accion is AccionSync.SIN_CONEXION else "ignorado"
            return ResultadoCalendario(tipo, turno.evento_id), turno.evento_id, False
        if resultado.event_id == turno.evento_id:
            # No hay guardado que confirme el reclamo: lo reescrito o borrado en Google salió del estado leído al
            # empezar, y si mientras tanto otra instancia reclamó la fila ese estado puede estar viejo.
            estado = await self._estado_del_reclamo(base, outbox, reclamo)
            if estado is None or not estado["vigente"]:
                return await self._reclamo_perdido(base, outbox, reclamo, turno, resultado, estado, None)
            # El traspaso pudo sacar el evento antes de que esta escritura llegara, y reescribirlo lo revive.
            if resultado.event_id and _de_otra_persona(estado, turno):
                await self._retirar_del_anterior(base, outbox, turno, resultado.event_id)
                return ResultadoCalendario("sincronizado", estado["evento_id"]), estado["evento_id"], True
            return ResultadoCalendario("sincronizado", resultado.event_id), resultado.event_id, False
        if await self._guardar(base, outbox, reclamo, turno, resultado.event_id):
            return ResultadoCalendario("sincronizado", resultado.event_id), resultado.event_id, False
        return await self._ante_guardado_ajeno(base, outbox, reclamo, turno, resultado)

    def _sin_calendario(self, turno: TurnoDeCalendario) -> tuple[ResultadoCalendario, str | None, bool]:
        """El profesional no tiene Calendar conectado. Un evento guardado que puede tener un nombre que ya no debe estar
        (turno cancelado o ficha anonimizada) queda en un calendario que ya no se puede tocar: queda visible, no se
        cierra como si nada."""
        if turno.a_limpiar and turno.evento_id:
            raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=turno.evento_id)
        return ResultadoCalendario("sin_calendar", turno.evento_id), turno.evento_id, False

    def _desconectado_en_el_medio(self, turno: TurnoDeCalendario) -> tuple[ResultadoCalendario, str | None, bool]:
        """El profesional tenía Calendar conectado y lo desconectó mientras se sincronizaba el turno: una creación que
        ya llegó a Google pudo dejar un evento con el id determinístico que ya no se puede tocar. Si el turno tiene que
        quedar sin el nombre de la persona (cancelado o ficha anonimizada), ese sobrante queda registrado: la limpieza
        diaria lo retoma si el profesional vuelve a conectar y lo deja a la vista si no. Un profesional que nunca
        conectó no pasa por acá: no hay nada que limpiar."""
        if turno.a_limpiar:
            sobrante = turno.evento_id or turno.id_fijo
            raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=sobrante)
        return self._sin_calendario(turno)

    async def _con_google(
        self, operacion: Awaitable[T], turno: TurnoDeCalendario | None, evento: str | None = None
    ) -> T:
        """Corre una operación contra Google con el tope del conjunto y traduce lo que falle a un `FalloCalendario`
        (con el evento que podría quedar en Google, para dejarlo visible si no se reintenta con éxito)."""
        try:
            return await asyncio.wait_for(operacion, self._plazo_llamada)
        except ErrorConexionEliminada:
            raise
        except asyncio.TimeoutError:  # noqa: UP041 - en 3.10 no es el mismo tipo que TimeoutError
            raise FalloCalendario(
                MOTIVO_PLAZO, evento_a_limpiar=evento or (_a_limpiar(turno, MOTIVO_PLAZO) if turno else None)
            ) from None
        except Exception as error:  # noqa: BLE001 - cualquier fallo de Google o de la base se traduce a un motivo
            motivo, permanente = _motivo_de(error)
            raise FalloCalendario(
                motivo, permanente=permanente, evento_a_limpiar=evento or (_a_limpiar(turno, motivo) if turno else None)
            ) from None

    async def _ante_guardado_ajeno(
        self,
        base: ConexionBajoDemanda,
        outbox: uuid.UUID,
        reclamo: int,
        turno: TurnoDeCalendario,
        resultado: ResultadoSync,
    ) -> tuple[ResultadoCalendario, str | None, bool]:
        """No se guardó el id. La base rechaza el guardado por tres causas: la fila ya no es de esta instancia (otra
        la reclamó o la cerró), el turno ya no tenía el id que se leyó, o ya tenía el nuevo. Primero se le pregunta a la
        base si el reclamo sigue vigente (`calendar_reclamo_vigente`); si no, o si no se pudo comprobar, se sale con
        `reclamo_perdido` (ver `_reclamo_perdido`). Con el reclamo vigente el rechazo fue por el id:
        - guardó este mismo id otra instancia (id determinístico): nada que hacer;
        - guardó otro (el bot o el dashboard movieron el turno mientras acá se creaba el evento): el evento creado acá
          es uno de más, con el nombre de la persona. Se lo retira y se vuelve a leer el turno para converger al evento
          que quedó guardado.
        La fila también se puede cerrar entre esa pregunta y la relectura del turno, que entonces no devuelve nada: es
        un reclamo perdido, y se reconcilia con el turno como está ahora en vez de retirar el evento a ciegas."""
        estado = await self._estado_del_reclamo(base, outbox, reclamo)
        if estado is None or not estado["vigente"]:
            return await self._reclamo_perdido(base, outbox, reclamo, turno, resultado, estado, None)
        actual = await self._leer(base, outbox)
        if actual is None:  # la cerraron entre las dos consultas: sin el turno no se sabe si el evento sobra
            estado = await self._estado_del_reclamo(base, outbox, reclamo)
            return await self._reclamo_perdido(base, outbox, reclamo, turno, resultado, estado, None)
        otra_persona = actual.profesional_id != turno.profesional_id
        if actual.evento_id == resultado.event_id and not otra_persona:
            return ResultadoCalendario("sincronizado", resultado.event_id), resultado.event_id, False
        if resultado.event_id and otra_persona:
            await self._retirar_del_anterior(base, outbox, turno, resultado.event_id)
        elif resultado.accion is AccionSync.CREADO and resultado.event_id:
            sobrante = resultado.event_id
            servicio = self._servicio(base)
            try:
                retiro = await self._con_google(
                    servicio.retirar_evento(turno.profesional_id, sobrante), turno, sobrante
                )
            except ErrorConexionEliminada:
                raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=sobrante) from None
            if retiro.accion is AccionSync.SIN_CONEXION:  # desconectaron: el evento sigue en Google, no se borró nada
                raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=sobrante)
            log.warning("evento_sobrante_retirado", extra={"outbox_id": str(outbox)})
        return ResultadoCalendario("sincronizado", actual.evento_id), actual.evento_id, True

    async def _retirar_del_anterior(
        self,
        base: ConexionBajoDemanda,
        outbox: uuid.UUID,
        turno: TurnoDeCalendario,
        evento: str,
        motivo: str = MOTIVO_RECLAMO_PERDIDO,
    ) -> None:
        """El turno cambió de persona mientras se creaba el evento: se borra del calendario donde se creó. Si no se
        puede, queda anotado a nombre de esa persona, no de la actual."""
        try:
            servicio = self._servicio(base)
            retiro = await self._con_google(servicio.retirar_evento(turno.profesional_id, evento), turno, evento)
            if retiro.accion is not AccionSync.SIN_CONEXION:
                log.warning("evento_sobrante_retirado", extra={"outbox_id": str(outbox)})
                return
        except (FalloCalendario, ErrorConexionEliminada):
            pass
        await self._dejar_para_la_limpieza(base, outbox, evento, turno.profesional_id, motivo)

    def _servicio(self, base: ConexionBajoDemanda) -> ServicioCalendario:
        if self._google is None:
            raise FalloCalendario(MOTIVO_NO_CONFIGURADO)
        return crear_calendario(self._google, crear_almacen(base), self._http, self._reloj, self._tokens)

    async def _con_plazo(self, operacion: Awaitable[T]) -> T:
        """Corre una lectura o escritura chica de la base con el plazo de registro. A diferencia de `asyncio.wait_for`
        (en 3.10 puede tragarse un corte que llega justo cuando la operación termina), un corte siempre se propaga."""
        tarea = asyncio.ensure_future(operacion)
        try:
            hechas, _ = await asyncio.wait({tarea}, timeout=self._plazo_registro)
        except asyncio.CancelledError:
            tarea.cancel()
            raise
        if not hechas:
            tarea.cancel()
            raise TimeoutError
        return tarea.result()

    async def _estado_del_reclamo(self, base: ConexionBajoDemanda, outbox: uuid.UUID, reclamo: int) -> Any | None:
        """La fila de `calendar_reclamo_vigente`: si el reclamo sigue vigente y el turno como está ahora (aunque la fila
        ya esté cerrada). `None` si no se pudo comprobar: se toma como reclamo perdido, el lado seguro (no se pisa nada
        de la nueva dueña) y, si la fila seguía siendo nuestra, la retoma el reclamo al vencer el arriendo."""
        try:
            return await self._con_plazo(base.fetchrow(_SQL_RECLAMO_VIGENTE, outbox, reclamo))
        except Exception as error:  # noqa: BLE001 - base caída o plazo: no se sabe, se asume perdido
            log.warning("reclamo_sin_comprobar", extra={"outbox_id": str(outbox), "error": type(error).__name__})
            return None

    async def _reclamo_perdido(
        self,
        base: ConexionBajoDemanda,
        outbox: uuid.UUID,
        reclamo: int,
        turno: TurnoDeCalendario,
        resultado: ResultadoSync | None,
        estado: Any | None,
        sobrante_dudoso: str | None,
    ) -> tuple[ResultadoCalendario, str | None, bool]:
        """La fila es de otra instancia: no se reaplica, no se guarda nada y no se cierra ni se reprograma la fila. Pero
        lo que esta pasada escribió en Google salió de un estado que puede estar viejo (el turno se canceló, se movió o
        se anonimizó, y la nueva dueña ya lo sincronizó o cerró la fila), así que se lo reconcilia con el turno como
        está ahora. Como el turno puede cambiar mientras se escribe (el bot y el panel no encolan una sincronización
        por cada cambio), después de cada reconciliación se relee el turno y, si cambió, se reconcilia de nuevo, hasta
        `MAX_PASADAS` veces. Todo camino que no deje el evento resuelto lo registra para la limpieza diaria
        (`registrar_sobrante_calendar`): no poder comprobar el reclamo, no tener Google configurado, una falla de
        Google, una desconexión en el medio o un turno que no deja de cambiar. Sin poder registrar, solo queda
        el log."""
        creado = resultado.event_id if resultado is not None and resultado.accion is AccionSync.CREADO else None
        sobrante = creado or sobrante_dudoso
        reescrito = resultado.event_id if resultado is not None else None
        escrito = sobrante or (resultado.event_id if resultado is not None else None) or turno.evento_id
        if estado is None:
            estado = await self._estado_del_reclamo(base, outbox, reclamo)  # un segundo intento
        resuelto = False
        a_registrar: list[str] = []
        if estado is not None and self._google is not None:
            for _ in range(MAX_PASADAS):
                if sobrante is None and _de_otra_persona(estado, turno):
                    sobrante = reescrito  # lo reescrito quedó en la agenda de quien ya no lo atiende
                try:
                    a_registrar += await self._reconciliar(base, estado, sobrante, turno.profesional_id)
                except (FalloCalendario, ErrorConexionEliminada):
                    break
                siguiente = await self._estado_del_reclamo(base, outbox, reclamo)
                if siguiente is None:
                    break
                if _foto(siguiente) == _foto(estado):
                    resuelto = True
                    break
                estado = siguiente
        if not resuelto:
            evento = escrito or (estado["evento_id"] if estado is not None else None)
            a_registrar = [*a_registrar, evento or turno.id_fijo]
        for evento in dict.fromkeys(a_registrar):
            # lo que creó esta pasada está en el calendario de la persona de entonces, aunque el turno sea de otra
            await self._dejar_para_la_limpieza(
                base, outbox, evento, turno.profesional_id if evento == sobrante else None
            )
        log.warning(
            "reclamo_perdido_al_guardar" if resuelto else "reclamo_perdido_sin_resolver",
            extra={"outbox_id": str(outbox)},
        )
        return ResultadoCalendario("reclamo_perdido", turno.evento_id), turno.evento_id, False

    async def _reconciliar(
        self,
        base: ConexionBajoDemanda,
        estado: Any,
        sobrante: str | None,
        origen: uuid.UUID,
    ) -> list[str]:
        """Deja el evento como dice el turno ahora: confirmado, se reescribe con el cuerpo vigente (nombre anonimizado y
        horario incluidos); cancelado o anonimizado, se borra o se anonimiza. Un evento creado por esta pasada que no es
        el que el turno debe tener (otro id ya guardado, turno no confirmado o sin turno) se retira. Una desconexión de
        Calendar en el medio cuenta como falla (el evento sigue en Google). No guarda el id: eso es de quien tiene el
        reclamo, y el id determinístico hace que la sincronización de la nueva dueña lo reencuentre. Devuelve los ids
        de eventos que quedaron en Google sin que nadie los guarde (el turno tenía un id que Google ya no conoce y se
        creó otro): se registran para la limpieza diaria."""
        servicio = self._servicio(base)
        if estado["booking_id"] is None:
            if sobrante:
                await self._retirar_sobrante(servicio, estado, sobrante)
            return []
        actual = TurnoDeCalendario.desde_fila(estado)
        retirado_del_anterior = False
        if sobrante and actual.profesional_id != origen:  # se creó en el calendario de quien ya no lo atiende
            servicio_anterior = servicio.retirar_evento(origen, sobrante)
            if (await self._con_google(servicio_anterior, actual, sobrante)).accion is AccionSync.SIN_CONEXION:
                raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=sobrante)
            sobrante, retirado_del_anterior = None, True
        hecho = await self._con_google(aplicar_turno(servicio, actual), actual, sobrante)
        if hecho.accion is AccionSync.SIN_CONEXION:
            if retirado_del_anterior and actual.evento_id is None:
                return []  # la persona nueva no tiene Calendar: no queda nada de esta pasada en ninguno
            raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=sobrante)
        esperado = actual.evento_id or actual.id_fijo
        sin_guardar = (
            [hecho.event_id]
            if hecho.accion is AccionSync.CREADO
            and hecho.event_id
            and hecho.event_id not in (actual.evento_id, esperado)
            else []
        )
        ya_borrado = hecho.accion is AccionSync.BORRADO and sobrante in (actual.evento_id, esperado)
        debe_quedar = (
            sobrante in (esperado, hecho.event_id) if actual.estado == "confirmed" else sobrante == actual.evento_id
        )
        if sobrante and not debe_quedar and not ya_borrado:
            await self._retirar_sobrante(servicio, estado, sobrante, actual)
        return sin_guardar

    async def _retirar_sobrante(
        self, servicio: ServicioCalendario, estado: Any, evento: str, turno: TurnoDeCalendario | None = None
    ) -> None:
        profesional = estado["profesional_id"]
        if profesional is None:  # sin turno ni profesional no hay calendario al que hablarle
            raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=evento)
        retiro = await self._con_google(servicio.retirar_evento(profesional, evento), turno, evento)
        if retiro.accion is AccionSync.SIN_CONEXION:
            raise FalloCalendario(MOTIVO_SIN_INTEGRACION, permanente=True, evento_a_limpiar=evento)

    async def _dejar_para_la_limpieza(
        self,
        base: ConexionBajoDemanda,
        outbox: uuid.UUID,
        evento: str,
        profesional: uuid.UUID | None = None,
        motivo: str = MOTIVO_RECLAMO_PERDIDO,
    ) -> None:
        """Registra el evento que no se pudo reconciliar: la limpieza diaria lo retoma desde `audit_log`."""
        try:
            registrado = await self._con_plazo(base.fetchval(_SQL_SOBRANTE, outbox, evento, motivo, profesional))
        except Exception as error:  # noqa: BLE001 - sin poder registrarlo solo queda el log
            log.error("sobrante_sin_registrar", extra={"outbox_id": str(outbox), "error": type(error).__name__})
            return
        if not registrado:  # la base no lo aceptó: la fila no es una sincronización de Calendar de este negocio
            log.error("sobrante_sin_registrar", extra={"outbox_id": str(outbox), "error": "rechazado"})

    async def _guardar(
        self,
        base: ConexionBajoDemanda,
        outbox: uuid.UUID,
        reclamo: int,
        turno: TurnoDeCalendario,
        evento: str | None,
    ) -> bool:
        """Guarda el id del evento solo si el turno sigue siendo de la misma persona y con el id leído.

        La escritura no se interrumpe a la mitad: si cortan a quien espera, termina (o vence su plazo y se deshace)
        antes de que siga el corte. Un id que no se guardó no se pierde: el evento tiene un id determinístico y el
        reintento lo reencuentra en vez de crear otro. `False` si el turno cambió de persona, ya no tenía el id leído,
        ya tenía `evento` o la fila ya no es nuestra (otra instancia la reclamó después de que venció el arriendo)."""
        previo = turno.evento_id
        guardado = base.fetchval(_SQL_GUARDAR, outbox, reclamo, evento, previo, turno.profesional_id)
        tarea = asyncio.ensure_future(asyncio.wait_for(guardado, self._plazo_registro))
        try:
            return bool(await asyncio.shield(tarea))
        except asyncio.CancelledError:
            try:
                await esperar_hasta_el_final(tarea)
            finally:
                if tarea.done() and not tarea.cancelled():
                    tarea.exception()  # la da por leída: el corte sigue su camino y esta escritura ya no importa
            raise
        except Exception as error:  # noqa: BLE001 - plazo vencido o base caída
            log.warning("evento_sin_guardar", extra={"outbox_id": str(outbox), "error": type(error).__name__})
            raise FalloCalendario(
                MOTIVO_EVENTO_SIN_GUARDAR, evento_a_limpiar=evento if previo is None and evento else None
            ) from None


def _datos_del_traspaso(fila: Any) -> tuple[uuid.UUID | None, str | None]:
    """A quién pasó el turno y con qué id se crea su evento, si la fila la encoló un traspaso."""
    crudo = fila["params"]
    try:
        if isinstance(crudo, str):
            datos = _ParametrosDeTraspaso.model_validate_json(crudo)
        else:
            datos = _ParametrosDeTraspaso.model_validate(crudo)
    except ValidationError as error:
        campos = sorted({".".join(str(parte) for parte in e["loc"]) or "params" for e in error.errors()})
        raise ParametrosDeAvisoInvalidos(campos) from None
    return datos.profesional_id, datos.evento_id


def _de_otra_persona(estado: Any, turno: TurnoDeCalendario) -> bool:
    return estado["profesional_id"] is not None and estado["profesional_id"] != turno.profesional_id


def _foto(estado: Any) -> tuple[Any, ...]:
    """El turno de una fila de `calendar_reclamo_vigente` sin `vigente`: para ver si cambió entre dos lecturas."""
    return tuple(
        estado[campo]
        for campo in (
            "booking_id",
            "estado",
            "profesional_id",
            "evento_id",
            "inicio",
            "fin",
            "servicio",
            "cliente",
            "cliente_anonimizado",
            "a_limpiar",
        )
    )


def _a_limpiar(turno: TurnoDeCalendario, motivo: str) -> str | None:
    """El evento que podría quedar en Google con los datos de la persona si esta pasada falla y no se reintenta bien.

    Si la base dice que el evento puede tener un nombre que ya no debe estar (`a_limpiar`: turno cancelado o ficha
    anonimizada, en cualquier estado del turno): el que el turno guardó o, sin id guardado, el determinístico (una
    creación pudo morir antes de guardarlo). Un turno confirmado sin id guardado: el determinístico, si la falla pudo
    ocurrir después de que Google lo creó (se perdió la respuesta, 5xx, plazo); no si Google ni llegó a recibir el
    pedido (token, 4xx)."""
    if turno.a_limpiar:
        return turno.evento_id or turno.id_fijo
    if turno.estado == "confirmed" and not turno.evento_id and _pudo_haber_creado(motivo):
        return turno.id_fijo
    return None


def _pudo_haber_creado(motivo: str) -> bool:
    return motivo in _MOTIVOS_DE_CREACION_DUDOSA or motivo.startswith("http_5")
