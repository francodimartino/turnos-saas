"""Reservar un turno desde la web pública y ver los propios (ARCHITECTURE.md §2.12): sin FastAPI.

  reservar     valida todo lo que no escribe y recién después escribe, en la transacción que abre quien llama
  mis_turnos   los turnos vigentes de la ficha de la sesión, con los datos mínimos

`conn` es la conexión de la transacción del negocio ya abierta (`app.current_tenant_id` fijado). La persona es la ficha
de la sesión (la que el acceso por código vinculó al email verificado): este módulo nunca busca ni une fichas, y el
teléfono solo se guarda en esa ficha. Orden de `reservar`: ficha de la sesión, consentimiento, datos que faltan, pareja
servicio-profesional, límites del negocio, tope por IP y horario libre; si algo de eso falla no se escribió nada.
Después, en la misma transacción: nombre y teléfono si faltaban, la política aceptada, el turno (con
`turnos_dominio.alta.crear_turno`: el modo de confirmación del servicio decide `confirmed` o `pending`, y aplica los
límites del negocio), el aviso al cliente y al negocio en el outbox (y, si el turno quedó confirmado, la
sincronización con Google Calendar), el de los pendientes vencidos que se liberan, la
reserva contada para el tope de su IP y el `audit_log`. Esta capa no envía nada: los avisos los manda el servicio
enviador. Una reserva que no se completa (cualquier error) no deja nada, ni siquiera la política aceptada.

Nada de lo que identifica a la persona va en un error ni en un log. La IP se guarda solo como HMAC con la clave del
servicio (`WEB_CLAVE_HMAC`) y con su propio dominio.
"""

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from platform_audit import registrar
from turnos_dominio import alta, horario_libre
from turnos_dominio import limites as lim
from turnos_dominio.avisos import (
    encolar_aviso_negocio,
    encolar_aviso_segun_canales,
    encolar_avisos_liberados,
    encolar_sincronizacion_calendario,
)
from turnos_dominio.cambios import horas_aprobacion_cambio
from turnos_dominio.limites import LimitesReserva, ReservaRechazada
from turnos_negocio import (
    PLANTILLA_AVISO_NEGOCIO_APROBACION,
    PLANTILLA_AVISO_NEGOCIO_RESERVA,
    PLANTILLA_RESERVA_CONFIRMADA,
    PLANTILLA_RESERVA_PENDIENTE,
    ZONA_HORARIA,
)
from turnos_telefonos import TelefonoInvalido as _TelefonoInvalido
from turnos_telefonos import normalizar_e164

from web_backend import consultas_acceso as sql_acceso
from web_backend import consultas_reservas as sql
from web_backend.huecos import MAX_DIAS_ADELANTE
from web_backend.negocio import MODOS_RESERVABLES
from web_backend.politica import VERSION_POLITICA

MAX_LARGO_NOMBRE = 100
MAX_LARGO_TELEFONO = 30
MAX_LARGO_INICIO = 40

AUDIT_RESERVA_CREADA = "booking_created"
AUDIT_POLITICA_ACEPTADA = "web_politica_aceptada"
AUDIT_FICHA_COMPLETADA = "web_ficha_completada"


class ErrorReserva(Exception):
    """Una reserva que no se puede atender. `estado`, `codigo` y `mensaje` son los que ve el cliente."""

    estado = 422
    codigo = "reserva_invalida"
    mensaje = "La reserva no es válida."
    espera_seg: int | None = None


class InicioInvalido(ErrorReserva):
    codigo = "inicio_invalido"
    mensaje = "El horario no es válido: usá una fecha y hora con zona horaria."


class NombreInvalido(ErrorReserva):
    codigo = "nombre_invalido"
    mensaje = "El nombre no es válido."


class TelefonoInvalido(ErrorReserva):
    codigo = "telefono_invalido"
    mensaje = "El teléfono no es válido."


class DatosRequeridos(ErrorReserva):
    codigo = "datos_requeridos"
    mensaje = "Faltan datos para reservar: el nombre y el teléfono."


class ConsentimientoRequerido(ErrorReserva):
    codigo = "consentimiento_requerido"
    mensaje = "Para reservar tenés que aceptar la política de privacidad."


class PoliticaDesactualizada(ErrorReserva):
    estado = 409
    codigo = "politica_desactualizada"
    mensaje = "La política de privacidad cambió. Leela de nuevo y aceptala para reservar."


class ServicioOProfesionalInexistente(ErrorReserva):
    estado = 404
    codigo = "no_encontrado"
    mensaje = "El servicio o el profesional no existe."


class AnticipacionInsuficiente(ErrorReserva):
    codigo = "anticipacion_insuficiente"
    mensaje = "Ese horario es demasiado próximo: elegí uno con más anticipación."


class FechaFueraDeRango(ErrorReserva):
    codigo = "fecha_fuera_de_rango"
    mensaje = f"Solo se puede reservar hasta {MAX_DIAS_ADELANTE} días adelante."


class TopeDeTurnosActivos(ErrorReserva):
    estado = 409
    codigo = "tope_de_turnos_activos"
    mensaje = "Ya tenés el máximo de turnos pendientes o confirmados. Esperá a que pase alguno o cancelalo."


class DemasiadasReservas(ErrorReserva):
    estado = 429
    codigo = "demasiadas_reservas"
    mensaje = "Hiciste demasiadas reservas. Probá de nuevo más tarde."

    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de reservas por hora excedido")
        self.espera_seg = espera_seg


class HorarioOcupado(ErrorReserva):
    estado = 409
    codigo = "horario_ocupado"
    mensaje = "Ese horario ya no está disponible. Elegí otro."


class FichaNoDisponible(Exception):
    """La ficha de la sesión ya no existe o fue anonimizada: la sesión no sirve."""


@dataclass(frozen=True)
class PedidoDeReserva:
    servicio_id: uuid.UUID
    profesional_id: uuid.UUID
    inicio: datetime
    nombre: str | None
    telefono: str | None  # ya en E.164
    acepta_politica: bool
    version_politica: str | None


@dataclass(frozen=True)
class ReservaCreada:
    id: uuid.UUID
    estado: str
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    vence_en: datetime | None


@dataclass(frozen=True)
class TurnoPropio:
    id: uuid.UUID
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    estado: str
    inicio_propuesto: datetime | None  # el horario pedido que espera al negocio; nulo si no hay o ya venció
    fin_propuesto: datetime | None
    cambio_vence_en: datetime | None


def parsear_inicio(texto: str) -> datetime:
    """Instante con zona horaria. En Python 3.10 `fromisoformat` no acepta la `Z`: se cambia por `+00:00`."""
    valor = texto.strip()
    if valor.endswith(("Z", "z")):
        valor = valor[:-1] + "+00:00"
    try:
        inicio = datetime.fromisoformat(valor)
    except ValueError:
        raise InicioInvalido from None
    if inicio.tzinfo is None or inicio.utcoffset() is None:
        raise InicioInvalido
    try:
        inicio.astimezone(ZONA_HORARIA)
    except OverflowError:  # un instante en el borde del calendario no tiene hora local del negocio
        raise InicioInvalido from None
    return inicio


def limpiar_nombre(texto: str | None) -> str | None:
    """Recorta; rechaza un nombre vacío o con caracteres de control. `None` si no se mandó."""
    if texto is None:
        return None
    nombre = texto.strip()
    if not nombre or any(ord(c) < 32 or ord(c) == 127 for c in nombre):
        raise NombreInvalido
    return nombre


def normalizar_telefono(texto: str | None) -> str | None:
    """E.164 del teléfono (Argentina si no trae código de país). `None` si no se mandó."""
    if texto is None:
        return None
    try:
        return normalizar_e164(texto)
    except _TelefonoInvalido:
        raise TelefonoInvalido from None


def hash_ip_reserva(clave: str, tenant_id: uuid.UUID, ip: str) -> str:
    mensaje = "\x00".join(("ip_reserva", str(tenant_id), ip)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


async def _limites(conn: Any, tenant_id: uuid.UUID) -> LimitesReserva:
    fila = await conn.fetchrow(sql.SQL_LIMITES, tenant_id)
    if fila is None:
        return LimitesReserva()
    return LimitesReserva(
        lim.interpretar(fila["activos"], lim.MAX_ACTIVOS_POR_CLIENTE),
        lim.interpretar(fila["por_hora"], lim.MAX_POR_HORA),
        lim.interpretar(fila["aviso_minimo"], lim.ANTICIPACION_MINIMA_MINUTOS),
    )


def _exigir_consentimiento(ficha: Any, pedido: PedidoDeReserva) -> bool:
    """Si hay que guardar la aceptación (la primera vez o tras una política nueva). Levanta si no corresponde seguir."""
    if ficha["politica_version"] == VERSION_POLITICA:
        return False
    if not pedido.acepta_politica:
        raise ConsentimientoRequerido
    if pedido.version_politica != VERSION_POLITICA:
        raise PoliticaDesactualizada
    return True


def _datos_que_faltan(ficha: Any, pedido: PedidoDeReserva) -> tuple[str | None, str | None]:
    """Nombre y teléfono a completar en la ficha (solo los que no tiene); si faltan y no vienen, `DatosRequeridos`."""
    tiene_nombre = bool((ficha["name"] or "").strip())
    tiene_telefono = bool((ficha["phone"] or "").strip())
    nombre = None if tiene_nombre else pedido.nombre
    telefono = None if tiene_telefono else pedido.telefono
    if (not tiene_nombre and nombre is None) or (not tiene_telefono and telefono is None):
        raise DatosRequeridos
    return nombre, telefono


async def _exigir_tope_por_ip(conn: Any, tenant_id: uuid.UUID, ip_hash: str | None, limite: int) -> None:
    """Lock por (negocio, IP) y conteo de la última hora, los dos en la base: valen con varias instancias."""
    if ip_hash is None:
        return  # una IP desconocida no es una persona: no se cuenta como si lo fuera
    await conn.fetchval(sql_acceso.SQL_BLOQUEAR_PEDIDOS, f"reserva_ip:{tenant_id}:{ip_hash}")
    fila = await conn.fetchrow(sql.SQL_ESPERA_TOPE_IP, tenant_id, ip_hash, limite)
    if fila is not None:
        raise DemasiadasReservas(int(fila["espera_seg"]))


async def _exigir_horario_libre(
    conn: Any, pedido: PedidoDeReserva, duracion: int, limites: LimitesReserva, ahora: datetime
) -> None:
    libre = await horario_libre(
        conn,
        profesional_id=pedido.profesional_id,
        servicio_id=pedido.servicio_id,
        inicio=pedido.inicio,
        duracion_minutos=duracion,
        no_antes_de=ahora + timedelta(minutes=limites.anticipacion_minutos),
    )
    if not libre:
        raise HorarioOcupado


def _exigir_dentro_de_los_limites(inicio: datetime, limites: LimitesReserva, ahora: datetime) -> None:
    if inicio < ahora + timedelta(minutes=limites.anticipacion_minutos) or inicio <= ahora:
        raise AnticipacionInsuficiente
    if inicio.astimezone(ZONA_HORARIA).date() > ahora.astimezone(ZONA_HORARIA).date() + timedelta(
        days=MAX_DIAS_ADELANTE
    ):
        raise FechaFueraDeRango


def _rechazo_de_limite(motivo: str) -> ErrorReserva:
    if motivo == lim.MOTIVO_ANTICIPACION:
        return AnticipacionInsuficiente()
    if motivo == lim.MOTIVO_TOPE_ACTIVOS:
        return TopeDeTurnosActivos()
    return DemasiadasReservas(lim.VENTANA_POR_HORA_MINUTOS * 60)


async def reservar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    pedido: PedidoDeReserva,
    ip: str | None,
    clave: str,
    limite_por_ip: int,
    ahora: datetime,
) -> ReservaCreada:
    """Crea el turno de la ficha de la sesión. `ip` es `None` si no se conoce (no cuenta para el tope por IP)."""
    ficha = await conn.fetchrow(sql.SQL_FICHA_DE_SESION, tenant_id, ficha_id)
    if ficha is None:
        raise FichaNoDisponible
    guardar_politica = _exigir_consentimiento(ficha, pedido)
    nombre_nuevo, telefono_nuevo = _datos_que_faltan(ficha, pedido)

    datos = await conn.fetchrow(
        sql.SQL_DATOS_RESERVA, tenant_id, pedido.profesional_id, pedido.servicio_id, list(MODOS_RESERVABLES)
    )
    if datos is None:
        raise ServicioOProfesionalInexistente
    limites = await _limites(conn, tenant_id)
    _exigir_dentro_de_los_limites(pedido.inicio, limites, ahora)
    ip_hash = None if ip is None else hash_ip_reserva(clave, tenant_id, ip)
    await _exigir_tope_por_ip(conn, tenant_id, ip_hash, limite_por_ip)
    await _exigir_horario_libre(conn, pedido, datos["duration_minutes"], limites, ahora)

    # Desde acá se escribe. Quien actúa en `audit_log` es la ficha.
    await conn.fetchval(sql_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
    if nombre_nuevo is not None or telefono_nuevo is not None:
        await conn.fetchrow(sql.SQL_COMPLETAR_FICHA, tenant_id, ficha_id, nombre_nuevo, telefono_nuevo)
        campos = [c for c, v in (("nombre", nombre_nuevo), ("telefono", telefono_nuevo)) if v is not None]
        await registrar(conn, AUDIT_FICHA_COMPLETADA, "end_customers", ficha_id, {"campos": campos})
    if guardar_politica:
        await conn.fetchrow(sql.SQL_ACEPTAR_POLITICA, tenant_id, ficha_id, VERSION_POLITICA)
        await registrar(conn, AUDIT_POLITICA_ACEPTADA, "end_customers", ficha_id, {"version": VERSION_POLITICA})

    fin = pedido.inicio + timedelta(minutes=datos["duration_minutes"])
    vence = None
    if datos["modo"] == "approval":
        horas = await horas_aprobacion_cambio(conn, tenant_id)
        vence = min(ahora + timedelta(hours=horas), pedido.inicio)
    try:
        creado = await alta.crear_turno(
            conn,
            tenant_id=tenant_id,
            end_customer_id=ficha_id,
            servicio_id=pedido.servicio_id,
            profesional_id=pedido.profesional_id,
            inicio=pedido.inicio,
            fin=fin,
            estado="confirmed" if vence is None else "pending",
            pending_expires_at=vence,
            limites=limites,
            liberar_vencidos=True,
            ahora=ahora,
        )
    except ReservaRechazada as rechazo:
        raise _rechazo_de_limite(rechazo.motivo) from None
    if creado is None:
        raise HorarioOcupado  # otra reserva tomó el horario entre el chequeo y el alta

    await _avisar(conn, ficha_id, creado, pedido.inicio)
    if ip_hash is not None:
        await conn.fetchrow(sql.SQL_REGISTRAR_RESERVA_IP, tenant_id, ip_hash)
    await registrar(conn, AUDIT_RESERVA_CREADA, "bookings", creado.id, {"a": creado.status})
    return ReservaCreada(
        id=creado.id,
        estado=creado.status,
        servicio=datos["servicio"],
        profesional=datos["profesional"],
        inicio=pedido.inicio.astimezone(ZONA_HORARIA),
        fin=fin.astimezone(ZONA_HORARIA),
        vence_en=None if creado.pending_expires_at is None else creado.pending_expires_at.astimezone(ZONA_HORARIA),
    )


async def _avisar(conn: Any, ficha_id: uuid.UUID, creado: alta.TurnoCreado, inicio: datetime) -> None:
    """Encola (sin enviar) los avisos de la reserva y, si quedó confirmada, su sincronización con Google Calendar, en la
    transacción de la reserva."""
    # El vencimiento de los pendientes que esta reserva libera: el aviso queda en el outbox y lo envía el enviador.
    await encolar_avisos_liberados(conn, creado.liberados)
    confirmada = creado.status == "confirmed"
    await encolar_aviso_segun_canales(
        conn,
        end_customer_id=ficha_id,
        plantilla=PLANTILLA_RESERVA_CONFIRMADA if confirmada else PLANTILLA_RESERVA_PENDIENTE,
        booking_id=creado.id,
        inicio=inicio,
    )
    await encolar_aviso_negocio(
        conn,
        plantilla=PLANTILLA_AVISO_NEGOCIO_RESERVA if confirmada else PLANTILLA_AVISO_NEGOCIO_APROBACION,
        booking_id=creado.id,
        inicio=inicio,
    )
    if confirmada:  # un pendiente nunca va al calendario: lo sincroniza quien lo apruebe
        await encolar_sincronizacion_calendario(conn, booking_id=creado.id)


def _local(instante: datetime | None) -> datetime | None:
    return None if instante is None else instante.astimezone(ZONA_HORARIA)


async def mis_turnos(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, ahora: datetime) -> list[TurnoPropio]:
    """Los turnos vigentes (pendientes o confirmados que no terminaron) de la ficha, del más próximo al más lejano.

    Cada uno informa el cambio de horario que espera al negocio; uno ya vencido (a `ahora`) no se informa como vigente.
    """
    filas = await conn.fetch(sql.SQL_MIS_TURNOS, tenant_id, ficha_id, sql.TOPE_MIS_TURNOS, ahora)
    return [
        TurnoPropio(
            f["id"],
            f["servicio"],
            f["profesional"],
            f["inicio"].astimezone(ZONA_HORARIA),
            f["fin"].astimezone(ZONA_HORARIA),
            f["estado"],
            _local(f["inicio_propuesto"]),
            _local(f["fin_propuesto"]),
            _local(f["cambio_vence_en"]),
        )
        for f in filas
    ]
