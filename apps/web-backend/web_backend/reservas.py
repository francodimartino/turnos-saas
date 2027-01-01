"""Reservar un turno desde la web pública y ver los propios (ARCHITECTURE.md §2.12): sin FastAPI.

  reservar     valida todo lo que no escribe y recién después escribe, en la transacción que abre quien llama
  mis_turnos   los turnos vigentes de la ficha de la sesión, con los datos mínimos
  mis_cancelados  los que no salieron, con su desenlace (rechazado, con el motivo del negocio; vencido; o cancelado)

`conn` es la conexión de la transacción del negocio ya abierta (`app.current_tenant_id` fijado). La persona es la ficha
de la sesión (la que el acceso por código vinculó al email verificado): este módulo nunca busca ni une fichas, y el
teléfono solo se guarda en esa ficha. Orden de `reservar`: ficha de la sesión, consentimiento, datos que faltan, pareja
servicio-profesional, límites del negocio, tope por IP y horario libre; si algo de eso falla no se escribió nada.
Sin profesional en el pedido ("cualquiera") el turno va a quien diga la regla de reparto de
`turnos_dominio.asignacion`; si justo otro tomó ese horario con ese profesional, se intenta con el siguiente. Cuando
el horario ya no está, `HorarioOcupado` lleva hasta tres horarios cercanos libres (`turnos_dominio.asignacion`).
Después, en la misma transacción: nombre y teléfono si faltaban, la política aceptada, el turno (con
`turnos_dominio.alta.crear_turno`: el modo de confirmación del servicio decide `confirmed` o `pending`, y aplica los
límites del negocio), el aviso al cliente y al negocio en el outbox (y, si el turno quedó confirmado, la
sincronización con Google Calendar), el de los pendientes vencidos que se liberan, la
reserva contada para el tope de su IP y el `audit_log`. Esta capa no envía nada: los avisos los manda el servicio
enviador. Una reserva que no se completa (cualquier error) no deja nada, ni siquiera la política aceptada.

Con una clave de idempotencia (cabecera `Idempotency-Key`, un UUID por intento) el pedido es repetible: la clave se
reclama en la base, en la misma transacción que el alta, justo después de comprobar la ficha. Un reintento del mismo
pedido devuelve el turno que ya se creó (sin topes, sin horario libre, sin avisos nuevos); la misma clave con otro
pedido es `ClaveReutilizada`; si ese turno ya no está vigente, `ReservaYaNoVigente`. Un fallo de la reserva deshace la
clave con todo lo demás.

Nada de lo que identifica a la persona va en un error ni en un log. La IP se guarda solo como HMAC con la clave del
servicio (`WEB_CLAVE_HMAC`) y con su propio dominio.
"""

import hashlib
import hmac
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from platform_audit import registrar
from turnos_dominio import alta, horario_libre
from turnos_dominio import limites as lim
from turnos_dominio.asignacion import buscar_alternativas, candidatos_para_asignar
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
from web_backend.alternativas import Ofrecidas, con_nombres
from web_backend.huecos import ErrorHuecos, anticipacion_del_negocio, profesionales_reservables
from web_backend.negocio import MODOS_RESERVABLES
from web_backend.politica import VERSION_POLITICA

MAX_LARGO_NOMBRE = 100
MAX_LARGO_TELEFONO = 30
MAX_LARGO_INICIO = 40

# UUID en texto (8-4-4-4-12 hexadecimales): la forma de la cabecera `Idempotency-Key`. `[0-9a-fA-F]` y no `\d`: el motor
# de patrones acepta otros dígitos. Se usa con `fullmatch` (un salto de línea al final no pasa).
PATRON_CLAVE_IDEMPOTENCIA = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
VUELTAS_RECLAMO = 2  # un deadlock al reclamar la clave se reintenta una vez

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

    def __init__(self, dias: int) -> None:
        super().__init__(f"más allá de {dias} días")
        self.mensaje = f"Solo se puede reservar hasta {dias} días adelante."


class AnticipacionNoDisponible(ErrorReserva):
    estado = 503
    codigo = "anticipacion_maxima_no_disponible"
    mensaje = "No pudimos reservar en este momento. Probá de nuevo en unos segundos."
    espera_seg = 1


class NegocioInexistente(ErrorReserva):
    estado = 404
    codigo = "negocio_inexistente"
    mensaje = "El negocio no existe."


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

    def __init__(self, alternativas: Ofrecidas = Ofrecidas()) -> None:  # noqa: B008 - inmutable
        super().__init__("horario ocupado")
        self.alternativas = alternativas  # horarios cercanos libres del mismo servicio


class ClaveIdempotenciaInvalida(ErrorReserva):
    codigo = "clave_idempotencia_invalida"
    mensaje = "La clave de idempotencia no es válida: tiene que ser un UUID."


class ClaveReutilizada(ErrorReserva):
    estado = 409
    codigo = "clave_reutilizada"
    mensaje = "Esa clave ya se usó con otro pedido. Para un pedido distinto, generá una clave nueva."


class ReservaYaNoVigente(ErrorReserva):
    estado = 409
    codigo = "reserva_ya_no_vigente"
    mensaje = "El turno de ese intento ya no está vigente. Si querés reservar, hacelo de nuevo con una clave nueva."


class ReintentarReserva(ErrorReserva):
    estado = 409
    codigo = "reintentar_reserva"
    mensaje = "No se pudo decidir la reserva por la carga del servicio. Reintentá con la misma clave."


class OtraReservaEnCurso(ReintentarReserva):
    """Otra reserva de la misma red se está tomando en este negocio. No se escribió nada: se reintenta enseguida."""

    estado = 429
    espera_seg = 1


class ReservaNoCompletada(ErrorReserva):
    estado = 409
    codigo = "reserva_no_completada"
    mensaje = "La reserva no se pudo completar. Reintentá con la misma clave."


class FichaNoDisponible(Exception):
    """La ficha de la sesión ya no existe o fue anonimizada: la sesión no sirve."""


@dataclass(frozen=True)
class PedidoDeReserva:
    servicio_id: uuid.UUID
    profesional_id: uuid.UUID | None  # nulo: "cualquiera"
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
    repetida: bool = False  # el turno ya estaba creado por una clave de idempotencia repetida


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
    codigo: str
    # qué pasó con el último pedido de cambio, mientras se informa (el horario de arriba es el que vale)
    resultado_cambio: Literal["aprobado", "rechazado", "vencido"] | None = None
    # quién lo atendía, solo si el turno se pasó, esa persona ya no atiende y el turno no empezó
    atendia_antes: str | None = None
    profesional_atiende: bool = True  # falso: quien figura en el turno ya no atiende


@dataclass(frozen=True)
class TurnoCancelado:
    id: uuid.UUID
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    desenlace: Literal["rechazado", "vencido", "cancelado"]
    motivo: str | None  # solo en un rechazo, y si el negocio escribió uno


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


# Categorías Unicode que nunca van en un nombre: controles (Cc), de formato (Cf: bidi, ancho cero, BOM), separadores de
# línea y de párrafo (Zl, Zp), sustitutos sueltos (Cs), uso privado (Co) y sin asignar (Cn).
_CATEGORIAS_PROHIBIDAS_EN_NOMBRE = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"})
MAX_MARCAS_SEGUIDAS_EN_NOMBRE = 3
# Caracteres que no se ven aunque no sean de formato (rellenos de hangul, uniones y selectores de variación, el
# braille en blanco): las propiedades «ignorable por defecto» de Unicode que la categoría general no alcanza. Rangos
# cerrados (desde, hasta).
_INVISIBLES_EN_NOMBRE = (
    (0x034F, 0x034F),  # combinante unión de grafemas
    (0x115F, 0x1160),  # rellenos de hangul (jamo)
    (0x17B4, 0x17B5),  # vocales inherentes del jemer
    (0x180B, 0x180F),  # selectores de variación mongoles
    (0x2800, 0x2800),  # braille en blanco
    (0x3164, 0x3164),  # relleno de hangul
    (0xFE00, 0xFE0F),  # selectores de variación
    (0xFFA0, 0xFFA0),  # relleno de hangul de ancho medio
    (0xE0100, 0xE01EF),  # selectores de variación suplementarios
)


def limpiar_nombre(texto: str | None) -> str | None:
    """Normaliza (NFC) y recorta; rechaza un nombre vacío, sin ninguna letra o con caracteres que no se ven.

    Se rechazan los controles y los caracteres de formato Unicode (invertir el texto, ancho cero, saltos de línea
    «invisibles»), porque el nombre se muestra en el panel del negocio y en el calendario: con ellos, «Ana» puede
    leerse como otra cosa o quedar sin nombre visible. Hace falta al menos una letra y no más de
    `MAX_MARCAS_SEGUIDAS_EN_NOMBRE` marcas combinantes seguidas. `None` si no se mandó.
    """
    if texto is None:
        return None
    nombre = unicodedata.normalize("NFC", texto).strip()
    if not nombre:
        raise NombreInvalido
    marcas = 0
    hay_letra = False
    for caracter in nombre:
        categoria = unicodedata.category(caracter)
        if categoria in _CATEGORIAS_PROHIBIDAS_EN_NOMBRE or any(
            desde <= ord(caracter) <= hasta for desde, hasta in _INVISIBLES_EN_NOMBRE
        ):
            raise NombreInvalido
        marcas = marcas + 1 if categoria.startswith("M") else 0
        if marcas > MAX_MARCAS_SEGUIDAS_EN_NOMBRE:
            raise NombreInvalido
        hay_letra = hay_letra or categoria.startswith("L")
    if not hay_letra:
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


def validar_clave_idempotencia(texto: str | None) -> str | None:
    """La clave de idempotencia en minúsculas, o `None` si no se mandó. Tiene que ser un UUID: cualquier otra cosa
    (incluidos un NUL o un carácter de control, que el driver no acepta) se rechaza antes de llamar a la base."""
    if texto is None:
        return None
    if not PATRON_CLAVE_IDEMPOTENCIA.fullmatch(texto):
        raise ClaveIdempotenciaInvalida
    return texto.lower()


def huella_del_pedido(clave_hmac: str, tenant_id: uuid.UUID, pedido: PedidoDeReserva) -> str:
    """Identifica el contenido de un pedido (HMAC con la clave del servicio: no se puede volver a los datos). Dos
    pedidos con la misma huella son el mismo; el instante se normaliza a la zona del negocio."""
    partes = (
        "huella_reserva",
        str(tenant_id),
        str(pedido.servicio_id),
        str(pedido.profesional_id),
        pedido.inicio.astimezone(ZONA_HORARIA).isoformat(),
        pedido.nombre or "",
        pedido.telefono or "",
        "1" if pedido.acepta_politica else "0",
        pedido.version_politica or "",
    )
    return hmac.new(clave_hmac.encode(), "\x00".join(partes).encode(), hashlib.sha256).hexdigest()


def hash_ip_reserva(clave: str, tenant_id: uuid.UUID, ip: str) -> str:
    mensaje = "\x00".join(("ip_reserva", str(tenant_id), ip)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


async def _limites(conn: Any, tenant_id: uuid.UUID) -> LimitesReserva:
    fila = await conn.fetchrow(sql.SQL_LIMITES, tenant_id)
    try:
        dias = await anticipacion_del_negocio(conn, tenant_id)
    except ErrorHuecos as error:
        raise (NegocioInexistente() if error.estado == 404 else AnticipacionNoDisponible()) from None
    if fila is None:
        return LimitesReserva(anticipacion_maxima_dias=dias)
    return LimitesReserva(
        lim.interpretar(fila["activos"], lim.MAX_ACTIVOS_POR_CLIENTE),
        lim.interpretar(fila["por_hora"], lim.MAX_POR_HORA),
        lim.interpretar(fila["aviso_minimo"], lim.ANTICIPACION_MINIMA_MINUTOS),
        dias,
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
    """Lock por (negocio, IP) y conteo de la última hora, los dos en la base: valen con varias instancias. El lock se
    intenta sin esperar, para no hacer fila con la conexión tomada: ocupado, `OtraReservaEnCurso`."""
    if ip_hash is None:
        return  # una IP desconocida no es una persona: no se cuenta como si lo fuera
    if not await conn.fetchval(sql_acceso.SQL_INTENTAR_BLOQUEO, f"reserva_ip:{tenant_id}:{ip_hash}"):
        raise OtraReservaEnCurso
    fila = await conn.fetchrow(sql.SQL_ESPERA_TOPE_IP, tenant_id, ip_hash, limite)
    if fila is not None:
        raise DemasiadasReservas(int(fila["espera_seg"]))


def datos_de_la_persona(ficha: Any, pedido: PedidoDeReserva) -> tuple[bool, str | None, str | None]:
    """Lo que hay que guardar en la ficha antes de atender un pedido (aceptación de la política, nombre y teléfono);
    levanta si falta el consentimiento o algún dato. No escribe."""
    guardar_politica = _exigir_consentimiento(ficha, pedido)
    return (guardar_politica, *_datos_que_faltan(ficha, pedido))


async def guardar_datos_de_la_persona(
    conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, datos: tuple[bool, str | None, str | None]
) -> None:
    """Escribe lo que devolvió `datos_de_la_persona`, con su `audit_log`. El actor ya tiene que estar fijado."""
    guardar_politica, nombre_nuevo, telefono_nuevo = datos
    if nombre_nuevo is not None or telefono_nuevo is not None:
        await conn.fetchrow(sql.SQL_COMPLETAR_FICHA, tenant_id, ficha_id, nombre_nuevo, telefono_nuevo)
        campos = [c for c, v in (("nombre", nombre_nuevo), ("telefono", telefono_nuevo)) if v is not None]
        await registrar(conn, AUDIT_FICHA_COMPLETADA, "end_customers", ficha_id, {"campos": campos})
    if guardar_politica:
        await conn.fetchrow(sql.SQL_ACEPTAR_POLITICA, tenant_id, ficha_id, VERSION_POLITICA)
        await registrar(conn, AUDIT_POLITICA_ACEPTADA, "end_customers", ficha_id, {"version": VERSION_POLITICA})


async def ultimo_dia_para_reservar(conn: Any, tenant_id: uuid.UUID, ahora: datetime) -> tuple[date, int]:
    """El último día que el negocio deja reservar y sus días de anticipación máxima."""
    limites = await _limites(conn, tenant_id)
    dias = limites.anticipacion_maxima_dias
    return lim.ultimo_dia_reservable(ahora.astimezone(ZONA_HORARIA).date(), dias), dias


async def horario_ocupado(conn: Any, tenant_id: uuid.UUID, pedido: PedidoDeReserva, ahora: datetime) -> HorarioOcupado:
    """El 409 con los horarios cercanos a `pedido`, para quien sabe de antemano que ese horario ya se tomó."""
    return await _horario_ocupado(conn, tenant_id, pedido, await _limites(conn, tenant_id), ahora)


async def datos_de_candidatos(conn: Any, tenant_id: uuid.UUID, pedido: PedidoDeReserva) -> dict[uuid.UUID, Any]:
    """Quiénes pueden atender el servicio pedido (o la pareja elegida); `ServicioOProfesionalInexistente` si nadie."""
    return await _datos_de_candidatos(conn, tenant_id, pedido)


async def _horario_ocupado(
    conn: Any, tenant_id: uuid.UUID, pedido: PedidoDeReserva, limites: LimitesReserva, ahora: datetime
) -> HorarioOcupado:
    """El 409 con los horarios cercanos libres del servicio; si se pidió un profesional, se lo respeta."""
    candidatos = await profesionales_reservables(conn, tenant_id, pedido.servicio_id)
    encontradas = await buscar_alternativas(
        conn,
        tenant_id=tenant_id,
        servicio_id=pedido.servicio_id,
        profesionales=[f["profesional_id"] for f in candidatos],
        deseado=pedido.inicio,
        no_antes_de=ahora + timedelta(minutes=limites.anticipacion_minutos),
        ultimo_dia=lim.ultimo_dia_reservable(ahora.astimezone(ZONA_HORARIA).date(), limites.anticipacion_maxima_dias),
        preferido=pedido.profesional_id,
    )
    return HorarioOcupado(await con_nombres(conn, tenant_id, encontradas))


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


async def _quienes_pueden_tomarlo(
    conn: Any,
    tenant_id: uuid.UUID,
    pedido: PedidoDeReserva,
    datos_de: dict[uuid.UUID, Any],
    limites: LimitesReserva,
    ahora: datetime,
) -> list[uuid.UUID]:
    """Los profesionales a los que intentar darles el turno, en orden: el pedido o, con "cualquiera", los libres según
    la regla de reparto. Si el horario no está libre, `HorarioOcupado` con los horarios cercanos."""
    duracion = next(iter(datos_de.values()))["duration_minutes"]
    if pedido.profesional_id is None:
        libres = await candidatos_para_asignar(
            conn,
            tenant_id=tenant_id,
            servicio_id=pedido.servicio_id,
            profesionales=list(datos_de),
            inicio=pedido.inicio,
            duracion_minutos=duracion,
            no_antes_de=ahora + timedelta(minutes=limites.anticipacion_minutos),
        )
        if libres:
            return libres
    else:
        try:
            await _exigir_horario_libre(conn, pedido, duracion, limites, ahora)
        except HorarioOcupado:
            pass
        else:
            return [pedido.profesional_id]
    raise await _horario_ocupado(conn, tenant_id, pedido, limites, ahora)


async def _datos_de_candidatos(conn: Any, tenant_id: uuid.UUID, pedido: PedidoDeReserva) -> dict[uuid.UUID, Any]:
    """Por profesional que puede tomar el turno, lo que hace falta para armarlo (nombres, duración y modo)."""
    if pedido.profesional_id is None:
        filas = await profesionales_reservables(conn, tenant_id, pedido.servicio_id)
        datos_de = {f["profesional_id"]: f for f in filas}
    else:
        datos = await conn.fetchrow(
            sql.SQL_DATOS_RESERVA, tenant_id, pedido.profesional_id, pedido.servicio_id, list(MODOS_RESERVABLES)
        )
        datos_de = {} if datos is None else {pedido.profesional_id: datos}
    if not datos_de:
        raise ServicioOProfesionalInexistente
    return datos_de


def _exigir_dentro_de_los_limites(inicio: datetime, limites: LimitesReserva, ahora: datetime) -> None:
    if inicio < ahora + timedelta(minutes=limites.anticipacion_minutos) or inicio <= ahora:
        raise AnticipacionInsuficiente
    if lim.supera_anticipacion_maxima(inicio, ahora, limites.anticipacion_maxima_dias):
        raise FechaFueraDeRango(limites.anticipacion_maxima_dias)


def _rechazo_de_limite(motivo: str) -> ErrorReserva:
    if motivo == lim.MOTIVO_ANTICIPACION:
        return AnticipacionInsuficiente()
    if motivo == lim.MOTIVO_TOPE_ACTIVOS:
        return TopeDeTurnosActivos()
    return DemasiadasReservas(lim.VENTANA_POR_HORA_MINUTOS * 60)


async def _reclamar_clave(conn: Any, ficha_id: uuid.UUID, clave: str, huella: str, turno_id: uuid.UUID) -> Any:
    """Reclama la clave en la base, dentro de un savepoint: un deadlock (40P01) o fallo de serialización (40001), muy
    improbables (la poda de claves vencidas toca filas de todos los negocios), se reintenta una vez; si persiste es
    `ReintentarReserva`, nunca un error sin código. Cualquier otro error de la base se propaga."""
    for vuelta in range(1, VUELTAS_RECLAMO + 1):
        await conn.execute("savepoint reclamar_clave")
        try:
            fila = await conn.fetchrow(sql.SQL_RECLAMAR_CLAVE, ficha_id, clave, huella, turno_id)
        except Exception as error:
            await conn.execute("rollback to savepoint reclamar_clave")
            if getattr(error, "sqlstate", None) not in alta.SQLSTATES_CONCURRENCIA:
                raise
            if vuelta == VUELTAS_RECLAMO:
                raise ReintentarReserva from None
            continue
        await conn.execute("release savepoint reclamar_clave")
        return fila
    raise ReintentarReserva  # no se llega: la última vuelta devuelve o levanta


async def _reserva_ya_creada(
    conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, turno_id: uuid.UUID, ahora: datetime
) -> ReservaCreada:
    """La respuesta de una clave repetida: el mismo turno, con el mismo cuerpo, sin crear ni gastar nada. Si ese turno
    ya no está vigente (se canceló, venció, terminó) no se presenta como una reserva: `ReservaYaNoVigente`."""
    fila = await conn.fetchrow(sql.SQL_TURNO_DE_CLAVE, tenant_id, turno_id, ficha_id)
    if fila is None:
        raise ReservaNoCompletada
    vigente = (
        fila["estado"] in ("pending", "confirmed")
        and fila["fin"] > ahora
        and (fila["estado"] != "pending" or fila["vence_en"] is None or fila["vence_en"] > ahora)
    )
    if not vigente:
        raise ReservaYaNoVigente
    return ReservaCreada(
        id=turno_id,
        estado=fila["estado"],
        servicio=fila["servicio"],
        profesional=fila["profesional"],
        inicio=fila["inicio"].astimezone(ZONA_HORARIA),
        fin=fila["fin"].astimezone(ZONA_HORARIA),
        vence_en=_local(fila["vence_en"]),
        repetida=True,
    )


async def _reclamar_o_repetir(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    clave_idempotencia: str,
    huella: str,
    turno_id: uuid.UUID,
    ahora: datetime,
) -> ReservaCreada | None:
    """Reclama la clave. Nueva: `None` y la reserva sigue (con el id ya reservado para su turno). Repetida: el turno
    que ya se creó. Cualquier otro resultado es un error de dominio."""
    fila = await _reclamar_clave(conn, ficha_id, clave_idempotencia, huella, turno_id)
    resultado = None if fila is None else fila["resultado"]
    if resultado == "nueva":
        return None
    if resultado == "repetida":
        return await _reserva_ya_creada(conn, tenant_id, ficha_id, fila["turno_id"], ahora)
    if resultado == "conflicto":
        raise ClaveReutilizada
    if resultado == "reintentar":
        raise ReintentarReserva
    if resultado == "ficha_inexistente":
        raise FichaNoDisponible
    # `clave_invalida`, `huella_invalida` y `pedido_invalido` no pueden darse (todo se validó antes): si pasan, no hay
    # reserva y la persona puede reintentar.
    raise ReservaNoCompletada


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
    clave_idempotencia: str | None = None,
) -> ReservaCreada:
    """Crea el turno de la ficha de la sesión. `ip` es `None` si no se conoce (no cuenta para el tope por IP).

    `clave_idempotencia` (ya validada con `validar_clave_idempotencia`) hace el pedido repetible: se reclama justo
    después de comprobar la ficha, antes de cualquier tope o chequeo de horario, porque un reintento del mismo pedido
    no puede gastar cupo ni chocar con el turno que él mismo creó. Si es la primera vez, la clave y el turno nacen en
    esta transacción (cualquier error la deshace entera, clave incluida); si ya existía, devuelve el turno creado.
    """
    ficha = await conn.fetchrow(sql.SQL_FICHA_DE_SESION, tenant_id, ficha_id)
    if ficha is None:
        raise FichaNoDisponible
    turno_id = None
    if clave_idempotencia is not None:
        turno_id = uuid.uuid4()
        ya_creada = await _reclamar_o_repetir(
            conn,
            tenant_id=tenant_id,
            ficha_id=ficha_id,
            clave_idempotencia=clave_idempotencia,
            huella=huella_del_pedido(clave, tenant_id, pedido),
            turno_id=turno_id,
            ahora=ahora,
        )
        if ya_creada is not None:
            return ya_creada
    de_la_persona = datos_de_la_persona(ficha, pedido)

    datos_de = await _datos_de_candidatos(conn, tenant_id, pedido)
    limites = await _limites(conn, tenant_id)
    _exigir_dentro_de_los_limites(pedido.inicio, limites, ahora)
    ip_hash = None if ip is None else hash_ip_reserva(clave, tenant_id, ip)
    await _exigir_tope_por_ip(conn, tenant_id, ip_hash, limite_por_ip)
    quienes = await _quienes_pueden_tomarlo(conn, tenant_id, pedido, datos_de, limites, ahora)

    # Desde acá se escribe. Quien actúa en `audit_log` es la ficha.
    await conn.fetchval(sql_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
    await guardar_datos_de_la_persona(conn, tenant_id, ficha_id, de_la_persona)

    creado = None
    for profesional_id in quienes:
        datos = datos_de[profesional_id]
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
                profesional_id=profesional_id,
                inicio=pedido.inicio,
                fin=fin,
                estado="confirmed" if vence is None else "pending",
                pending_expires_at=vence,
                limites=limites,
                limites_por_buzon=True,
                liberar_vencidos=True,
                ahora=ahora,
                turno_id=turno_id,
            )
        except ReservaRechazada as rechazo:
            raise _rechazo_de_limite(rechazo.motivo) from None
        if creado is not None:
            break
    if creado is None:  # otra reserva tomó el horario entre el chequeo y el alta
        raise await _horario_ocupado(conn, tenant_id, pedido, limites, ahora)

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
    await encolar_avisos_liberados(conn, creado.liberados, origen="web")
    confirmada = creado.status == "confirmed"
    await encolar_aviso_segun_canales(
        conn,
        end_customer_id=ficha_id,
        plantilla=PLANTILLA_RESERVA_CONFIRMADA if confirmada else PLANTILLA_RESERVA_PENDIENTE,
        booking_id=creado.id,
        inicio=inicio,
        origen="web",
    )
    await encolar_aviso_negocio(
        conn,
        plantilla=PLANTILLA_AVISO_NEGOCIO_RESERVA if confirmada else PLANTILLA_AVISO_NEGOCIO_APROBACION,
        booking_id=creado.id,
        inicio=inicio,
    )
    if confirmada:  # un pendiente nunca va al calendario: lo sincroniza quien lo apruebe
        await encolar_sincronizacion_calendario(conn, booking_id=creado.id)


async def mis_cancelados(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, ahora: datetime) -> list[TurnoCancelado]:
    """Los turnos de la ficha que no salieron y todavía se muestran, del horario más lejano al más viejo."""
    filas = await conn.fetch(
        sql.SQL_MIS_CANCELADOS, tenant_id, ficha_id, sql.TOPE_MIS_TURNOS, ahora, sql.DIAS_CANCELADOS_VISIBLES
    )
    return [
        TurnoCancelado(
            f["id"],
            f["servicio"],
            f["profesional"],
            f["inicio"].astimezone(ZONA_HORARIA),
            f["fin"].astimezone(ZONA_HORARIA),
            f["desenlace"],
            f["motivo"],
        )
        for f in filas
    ]


def _local(instante: datetime | None) -> datetime | None:
    return None if instante is None else instante.astimezone(ZONA_HORARIA)


async def mis_turnos(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, ahora: datetime) -> list[TurnoPropio]:
    """Los turnos vigentes (pendientes o confirmados que no terminaron) de la ficha, del más próximo al más lejano.

    Cada uno informa el cambio de horario que espera al negocio; uno ya vencido (a `ahora`) no se informa como vigente.
    """
    filas = await conn.fetch(
        sql.SQL_MIS_TURNOS, tenant_id, ficha_id, sql.TOPE_MIS_TURNOS, ahora, sql.DIAS_RESULTADO_VISIBLE
    )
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
            f["codigo"],
            f["resultado_cambio"],
            f["atendia_antes"],
            f["profesional_atiende"],
        )
        for f in filas
    ]
