"""Cancelar y mover un turno propio desde la web y ofrecer horarios para moverlo (ARCHITECTURE.md §2.12): sin FastAPI.

  cancelar              cancela el turno de la ficha de la sesión
  mover                 lo mueve a otro horario: directo, o pidiéndole el cambio al negocio
  horarios_para_mover   los horarios libres donde se lo puede mover
  ventana_para_mover    los mismos, para un pedido con `desde` y `hasta` y con el límite de anticipación del negocio

La usan las rutas con sesión y las del enlace privado del turno (`enlace_turno`), que además pasan su `canal`: solo se
cambian día y hora, y las respuestas traen el código corto del turno.

`conn` es la conexión de la transacción del negocio ya abierta (`app.current_tenant_id` fijado). La persona es la ficha
de la sesión: el turno se busca siempre por negocio y por esa ficha, así que uno de otra persona, de otro negocio o que
no existe da el mismo error (`TurnoInexistente`).

La política es la de `turnos_dominio.cambios`, la misma del bot y del panel: el plazo del negocio para cambiar un turno,
si mover es directo o queda pendiente de aprobación, el choque de horario, la anticipación mínima y el cambio ya
pedido. Este módulo no la repite: llama al dominio, traduce cada error a su estado y código HTTP y encola los avisos,
en la misma transacción que el cambio (si algo falla no queda nada: ni el cambio, ni los avisos, ni la auditoría).

El horario nuevo, además, tiene que ser uno de los que `horarios_para_mover` ofrece (la agenda del profesional, la
grilla, los bloqueos, profesional y servicio activos): si no, 409 `horario_ocupado` y no se escribe nada. Se comprueba
después de la política del dominio, así que sus errores (plazo, cambio pendiente, pasado...) no quedan tapados. Ese 409
lleva hasta tres horarios cercanos libres del mismo profesional.

Avisos: la cancelación avisa al cliente y al negocio; un movimiento directo, también. Un movimiento que queda esperando
al negocio le avisa solo a él: a la persona le alcanza con la respuesta, que dice que el horario original sigue
reservado. Los avisos de los pendientes vencidos que el movimiento libera los encola el dominio. Nada se envía desde
acá: los manda el servicio enviador. Cancelar un turno confirmado y moverlo directo encolan además la sincronización
con Google Calendar (`encolar_sincronizacion_calendario`), en la misma transacción: el servicio enviador lee el estado
del turno al procesarla y deja el evento como corresponde. Un turno pendiente nunca estuvo en el calendario y un cambio
que espera la aprobación del negocio no lo mueve (el evento sigue en el horario original), así que ninguno de los dos
la encola.

Cada cambio deja su fila en `audit_log` con el canal (`web`, o `enlace`) y como actor a la ficha (la fija
`fijar_actor`).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

from turnos_dominio import (
    DEMORA_TRAS_CANCELAR_EN_SEGUNDOS,
    CambioYaPendiente,
    ErrorDeTurno,
    HorarioPasado,
    HorarioSinCambios,
    OperacionParaReintentar,
    PlazoVencido,
    ReservaRechazada,
    TopeDeMovimientos,
    TurnoCancelado,
    TurnoNoEncontrado,
    Ventana,
    cancelar_turno_cliente,
    encolar_aviso_negocio,
    encolar_aviso_segun_canales,
    encolar_sincronizacion_calendario,
    mover_revalidando,
)
from turnos_dominio import HorarioOcupado as _HorarioOcupadoDelDominio
from turnos_dominio import (
    horarios_para_mover as dominio_horarios_para_mover,
)
from turnos_dominio import limites as lim
from turnos_dominio.cambios import CanalDelCambio
from turnos_dominio.mover import alternativas_para_mover
from turnos_negocio import (
    PLANTILLA_AVISO_NEGOCIO_APROBACION,
    PLANTILLA_AVISO_NEGOCIO_CANCELACION,
    PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO,
    PLANTILLA_TURNO_CANCELADO,
    PLANTILLA_TURNO_MOVIDO,
    ZONA_HORARIA,
)

from web_backend import consultas_acceso as sql_acceso
from web_backend import consultas_enlace, huecos
from web_backend.alternativas import Ofrecidas, con_nombres
from web_backend.esquemas_reservas import PATRON_UUID
from web_backend.huecos import ErrorHuecos, anticipacion_del_negocio

CANAL: Literal["web"] = "web"  # el de las rutas con sesión
RESULTADO_MOVIDO = "movido"
RESULTADO_PENDIENTE = "pendiente_de_aprobacion"
ESPERA_REINTENTO_SEG = 1

_FORMA_ID = re.compile(PATRON_UUID)


class ErrorCambio(Exception):
    """Un cambio de turno que no se puede atender. `estado`, `codigo` y `mensaje` son los que ve el cliente."""

    estado = 422
    codigo = "cambio_invalido"
    mensaje = "El cambio no es válido."
    espera_seg: int | None = None
    extra: dict[str, Any] = {}  # noqa: RUF012 - solo lectura


class TurnoInexistente(ErrorCambio):
    estado = 404
    codigo = "no_encontrado"
    mensaje = "El turno no existe."


class TurnoNoVigente(ErrorCambio):
    estado = 409
    codigo = "turno_no_modificable"
    mensaje = "Ese turno ya estaba cancelado o ya no se puede modificar."


class FueraDePlazo(ErrorCambio):
    estado = 409
    codigo = "fuera_de_plazo"

    def __init__(self, horas_plazo: int) -> None:
        super().__init__(f"plazo de {horas_plazo} horas vencido")
        self.horas_plazo = horas_plazo
        self.extra = {"horas_plazo": horas_plazo}
        if horas_plazo > 0:
            motivo = f"hace falta hacerlo con al menos {horas_plazo} horas de anticipación"
        else:
            motivo = "el turno ya empezó o pasó"
        self.mensaje = f"Este turno ya no se puede cambiar por acá: {motivo}. Comunicate con el negocio."


class HorarioOcupado(ErrorCambio):
    estado = 409
    codigo = "horario_ocupado"
    mensaje = "Ese horario ya no está disponible. Elegí otro."

    def __init__(self, alternativas: Ofrecidas = Ofrecidas()) -> None:  # noqa: B008 - inmutable
        super().__init__("horario ocupado")
        self.alternativas = alternativas  # horarios cercanos libres donde sí se puede mover


class HorarioEnElPasado(ErrorCambio):
    codigo = "horario_pasado"
    mensaje = "Ese horario ya pasó. Elegí uno futuro."


class AnticipacionInsuficiente(ErrorCambio):
    codigo = "anticipacion_insuficiente"
    mensaje = "Ese horario es demasiado próximo: elegí uno con más anticipación."


class FechaFueraDeRango(ErrorCambio):
    codigo = "fecha_fuera_de_rango"

    def __init__(self, dias: int) -> None:
        super().__init__(f"más allá de {dias} días")
        self.mensaje = f"Solo se puede mover un turno hasta {dias} días adelante."


class AnticipacionNoDisponible(ErrorCambio):
    estado = 503
    codigo = "anticipacion_maxima_no_disponible"
    mensaje = "No pudimos hacerlo en este momento. Probá de nuevo en unos segundos."
    espera_seg = ESPERA_REINTENTO_SEG


class NegocioInexistente(ErrorCambio):
    estado = 404
    codigo = "negocio_inexistente"
    mensaje = "El negocio no existe."


class HorarioSinCambio(ErrorCambio):
    codigo = "horario_sin_cambios"
    mensaje = "Ese ya es el horario de tu turno."


class CambioPedido(ErrorCambio):
    estado = 409
    codigo = "cambio_ya_pendiente"
    mensaje = "Ya pediste mover este turno y el negocio todavía no respondió. Tu horario original se mantiene."


class DemasiadosCambios(ErrorCambio):
    """El turno (o la persona) ya hizo todos los movimientos que se permiten: queda hablar con el negocio."""

    estado = 409
    codigo = "demasiados_cambios"
    mensaje = "Llegaste al máximo de cambios de horario permitidos. Para cambiar este turno, comunicate con el negocio."
    _MENSAJES = {
        "turno": "Este turno ya se movió el máximo de veces permitido. Para cambiarlo, comunicate con el negocio.",
        "cliente": (
            "Llegaste al máximo de cambios de horario permitidos para tus turnos. "
            "Para cambiar este, comunicate con el negocio."
        ),
    }

    def __init__(self, motivo: str | None = None) -> None:
        super().__init__(f"tope de movimientos por {motivo}")
        if motivo in self._MENSAJES:  # `turno` o `cliente`: el cliente ve cuál de los dos topes se alcanzó
            self.mensaje = self._MENSAJES[motivo]
            self.extra = {"motivo": motivo}


class ParaReintentar(ErrorCambio):
    estado = 503
    codigo = "operacion_para_reintentar"
    mensaje = "No pudimos hacerlo en este momento. Probá de nuevo en unos segundos."
    espera_seg = ESPERA_REINTENTO_SEG


@dataclass(frozen=True)
class TurnoCanceladoPropio:
    id: uuid.UUID
    inicio: datetime
    fin: datetime
    codigo: str


@dataclass(frozen=True)
class TurnoMovidoPropio:
    id: uuid.UUID
    resultado: str  # `movido` o `pendiente_de_aprobacion`
    inicio: datetime  # el horario vigente del turno (el original si el cambio espera al negocio)
    fin: datetime
    inicio_propuesto: datetime | None
    fin_propuesto: datetime | None
    vence_en: datetime | None  # hasta cuándo espera la respuesta del negocio
    codigo: str


def parsear_id(texto: str) -> uuid.UUID:
    """El id de un turno. Lo que no tiene forma de id es `TurnoInexistente`: igual que uno que no existe."""
    if not _FORMA_ID.fullmatch(texto):
        raise TurnoInexistente
    return uuid.UUID(texto)


async def exigir_fecha_en_rango(conn: Any, tenant_id: uuid.UUID, inicio: datetime, ahora: datetime) -> int:
    """Nadie mueve un turno a una fecha que el negocio no deja reservar (`FechaFueraDeRango`).

    El límite es el del negocio, leído en el momento: un cambio del owner rige desde el siguiente pedido. Devuelve ese
    límite, en días.
    """
    try:
        dias = await anticipacion_del_negocio(conn, tenant_id)
    except ErrorHuecos as error:
        raise (NegocioInexistente() if error.estado == 404 else AnticipacionNoDisponible()) from None
    if lim.supera_anticipacion_maxima(inicio, ahora, dias):
        raise FechaFueraDeRango(dias)
    return dias


async def fijar_actor(conn: Any, ficha_id: uuid.UUID) -> None:
    """Quién actúa en `audit_log` en el resto de la transacción: la propia persona."""
    await conn.fetchval(sql_acceso.SQL_FIJAR_ACTOR, str(ficha_id))


def _traducir(error: Exception) -> ErrorCambio:
    """El error del dominio como el error HTTP que le toca. Nunca devuelve nada que repita lo que mandó la persona."""
    if isinstance(error, TurnoNoEncontrado):
        return TurnoInexistente()
    if isinstance(error, PlazoVencido):
        return FueraDePlazo(error.horas_plazo)
    if isinstance(error, _HorarioOcupadoDelDominio):
        return HorarioOcupado()
    if isinstance(error, HorarioPasado):
        return HorarioEnElPasado()
    if isinstance(error, HorarioSinCambios):
        return HorarioSinCambio()
    if isinstance(error, CambioYaPendiente):
        return CambioPedido()
    if isinstance(error, TopeDeMovimientos):
        return DemasiadosCambios(error.motivo)
    if isinstance(error, OperacionParaReintentar):
        return ParaReintentar()
    if isinstance(error, ReservaRechazada) and error.motivo == lim.MOTIVO_ANTICIPACION:
        return AnticipacionInsuficiente()
    if isinstance(error, ErrorDeTurno):  # no vigente, o un cambio que ya no está pendiente ni vigente
        return TurnoNoVigente()
    return ErrorCambio()


async def cancelar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    turno_id: uuid.UUID,
    ahora: datetime,
    canal: CanalDelCambio = CANAL,
) -> TurnoCanceladoPropio:
    """Cancela el turno de la ficha si falta al menos el plazo del negocio, y avisa al cliente y al negocio."""
    await fijar_actor(conn, ficha_id)
    try:
        cancelado: TurnoCancelado = await cancelar_turno_cliente(
            conn, tenant_id=tenant_id, end_customer_id=ficha_id, booking_id=turno_id, canal=canal, ahora=ahora
        )
    except (ErrorDeTurno, ReservaRechazada) as error:
        raise _traducir(error) from None
    await encolar_aviso_segun_canales(
        conn,
        end_customer_id=ficha_id,
        plantilla=PLANTILLA_TURNO_CANCELADO,
        booking_id=turno_id,
        inicio=cancelado.inicio,
        origen="web",
    )
    await encolar_aviso_negocio(
        conn, plantilla=PLANTILLA_AVISO_NEGOCIO_CANCELACION, booking_id=turno_id, inicio=cancelado.inicio
    )
    if cancelado.estado_previo == "confirmed":  # un pendiente nunca estuvo en el calendario
        # Con margen: si la creación del evento seguía en camino, se lo borra igual.
        await encolar_sincronizacion_calendario(
            conn, booking_id=turno_id, primer_intento_en_segundos=DEMORA_TRAS_CANCELAR_EN_SEGUNDOS
        )
    return TurnoCanceladoPropio(
        turno_id,
        cancelado.inicio.astimezone(ZONA_HORARIA),
        cancelado.fin.astimezone(ZONA_HORARIA),
        await _codigo(conn, tenant_id, turno_id),
    )


async def mover(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    turno_id: uuid.UUID,
    nuevo_inicio: datetime,
    ahora: datetime,
    canal: CanalDelCambio = CANAL,
) -> TurnoMovidoPropio:
    """Mueve el turno de la ficha a `nuevo_inicio` (misma duración y profesional), directo o pidiendo aprobación."""
    dias = await exigir_fecha_en_rango(conn, tenant_id, nuevo_inicio, ahora)
    await fijar_actor(conn, ficha_id)
    try:
        movido = await mover_revalidando(
            conn,
            tenant_id=tenant_id,
            end_customer_id=ficha_id,
            booking_id=turno_id,
            nuevo_inicio=nuevo_inicio,
            canal=canal,
            ahora=ahora,
        )
    except _HorarioOcupadoDelDominio:
        # El dominio ya deshizo lo que había escrito: la transacción sigue sirviendo para leer.
        encontradas = await alternativas_para_mover(
            conn,
            tenant_id=tenant_id,
            end_customer_id=ficha_id,
            booking_id=turno_id,
            deseado=nuevo_inicio,
            ultimo_dia=lim.ultimo_dia_reservable(ahora.astimezone(ZONA_HORARIA).date(), dias),
            ahora=ahora,
        )
        raise HorarioOcupado(await con_nombres(conn, tenant_id, encontradas)) from None
    except (ErrorDeTurno, ReservaRechazada) as error:
        raise _traducir(error) from None
    if movido.resultado == RESULTADO_PENDIENTE:
        propuesto = movido.inicio_propuesto or nuevo_inicio
        await encolar_aviso_negocio(
            conn, plantilla=PLANTILLA_AVISO_NEGOCIO_APROBACION, booking_id=turno_id, inicio=propuesto
        )
    else:
        await encolar_aviso_segun_canales(
            conn,
            end_customer_id=ficha_id,
            plantilla=PLANTILLA_TURNO_MOVIDO,
            booking_id=turno_id,
            inicio=movido.inicio,
            origen="web",
        )
        await encolar_aviso_negocio(
            conn, plantilla=PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO, booking_id=turno_id, inicio=movido.inicio
        )
        if movido.estado == "confirmed":  # un pendiente se mueve sin tocar el calendario
            await encolar_sincronizacion_calendario(conn, booking_id=turno_id)
    return TurnoMovidoPropio(
        id=turno_id,
        resultado=movido.resultado,
        inicio=movido.inicio.astimezone(ZONA_HORARIA),
        fin=movido.fin.astimezone(ZONA_HORARIA),
        inicio_propuesto=_local(movido.inicio_propuesto),
        fin_propuesto=_local(movido.fin_propuesto),
        vence_en=_local(movido.cambio_pendiente_expira_at),
        codigo=await _codigo(conn, tenant_id, turno_id),
    )


async def _codigo(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID) -> str:
    return await conn.fetchval(consultas_enlace.SQL_CODIGO, tenant_id, turno_id)


def _local(instante: datetime | None) -> datetime | None:
    return None if instante is None else instante.astimezone(ZONA_HORARIA)


async def horarios_para_mover(
    conn: Any, *, tenant_id: uuid.UUID, ficha_id: uuid.UUID, turno_id: uuid.UUID, rango: Ventana, ahora: datetime
) -> list[Ventana]:
    """Los horarios libres del profesional del turno donde se lo puede mover (la regla es la de `turnos_dominio.mover`).

    Solo para un turno de la ficha que todavía se puede cambiar: vigente, dentro del plazo del negocio y sin un cambio
    esperando respuesta. El profesional y el servicio salen del turno, nunca del pedido: no hay forma de mirar la
    agenda de otro con esto.
    """
    try:
        return await dominio_horarios_para_mover(
            conn, tenant_id=tenant_id, end_customer_id=ficha_id, booking_id=turno_id, rango=rango, ahora=ahora
        )
    except (ErrorDeTurno, ReservaRechazada) as error:
        raise _traducir(error) from None


async def ventana_para_mover(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    turno_id: uuid.UUID,
    desde: date,
    hasta: date,
    ahora: datetime,
) -> tuple[list[Ventana], huecos.RangoAcotado]:
    """`horarios_para_mover` de las fechas pedidas, recortadas al límite del negocio (`huecos.ErrorHuecos` si no van).

    Si el pedido empieza después del último día consultable no hay nada que ofrecer, pero el turno se valida igual
    (propio, vigente, dentro del plazo) mirando ese último día: la respuesta no cambia según el turno sea o no de la
    persona.
    """
    hoy = huecos.validar_rango(desde, hasta, ahora)
    dias = await huecos.anticipacion_del_negocio(conn, tenant_id)
    acotado = huecos.acotar_rango(desde, hasta, hoy, dias)
    rango: Ventana = acotado.rango or huecos.ventana_del_dia(acotado.ultima_fecha)
    libres = await horarios_para_mover(
        conn, tenant_id=tenant_id, ficha_id=ficha_id, turno_id=turno_id, rango=rango, ahora=ahora
    )
    return ([] if acotado.rango is None else libres), acotado
