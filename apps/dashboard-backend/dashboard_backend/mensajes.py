"""Mensajes de WhatsApp que el negocio manda a mano (ARCHITECTURE.md §7.1): sin FastAPI.

El sistema no manda nada. Dos pasos separados:

  - **Borrador** (`borrador_de_turno`, `borrador_de_recuperacion`, `borradores_de_hueco`): destinatario, texto y enlace
    `wa.me`. Con un turno o un hueco, además emite el enlace privado que va dentro del texto (la base guarda solo su
    hash, así que cada borrador lleva uno nuevo y los anteriores siguen sirviendo). No registra ningún envío.
  - **Confirmación** (`confirmar_envio`): la persona del negocio dice que lo mandó. Es el único lugar que escribe
    `envios_manuales`.

El teléfono, la ficha y lo que dice el texto salen siempre de la base, filtrados por el negocio de la sesión; quien
llama solo dice de qué turno, ficha, aviso o hueco se trata. Una ficha anonimizada o sin un teléfono válido no genera
enlace. Del `audit_log` salen solo ids y el tipo.

Orden de bloqueo: ficha, turno o aviso y después el enlace (el mismo de anonimizar, unir fichas y la web de reservas).
No se toma el lock por profesional: un turno creado a la vez deja el hueco ocupado y la web rechaza tomarlo.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from platform_audit import registrar
from turnos_dominio.enlace_turno import emitir_enlace
from turnos_dominio.huecos import Ventana
from turnos_dominio.lista_espera import generar_clave_de_enlace, huella_de_clave_de_enlace
from turnos_negocio import ZONA_HORARIA
from turnos_proteccion_login import LimitadorIntentos
from turnos_telefonos import TelefonoInvalido, normalizar_e164

from dashboard_backend import agenda, hoy
from dashboard_backend import textos_mensajes as textos

TIPO_RECORDATORIO = "recordatorio"
TIPO_CAMBIO = "cambio"
TIPO_AVISO_HUECO = "aviso_hueco"
TIPO_RECUPERACION = "recuperacion"

AUDIT_BORRADOR = "manual_message_drafted"
AUDIT_ENVIO = "manual_message_confirmed"

# Enlaces o textos generados y envíos confirmados, por negocio y hora.
BORRADORES_POR_HORA = 300
ENVIOS_POR_HORA = 300
VENTANA_HORA_SEG = 3600
# Avisos de un hueco que se preparan por pedido; el resto sale en las tandas siguientes. Menor que el tope por hora, así
# un hueco con mucha gente en espera no lo agota de una vez ni lo supera siempre.
TANDA_DE_AVISOS = 100

# Los estados en los que tiene sentido cada mensaje de un turno que todavía no empezó.
_ESTADOS = {TIPO_RECORDATORIO: ("confirmed",), TIPO_CAMBIO: ("pending", "confirmed")}

SQL_NEGOCIO = "select name, slug from public.tenants where id = $1"

SQL_TURNO = """
select b.end_customer_id, b.status, lower(b.time_range) as inicio, s.name as service_name,
       p.name as professional_name, p.is_active as profesional_atiende, b.cambio_pendiente_expira_at
from public.bookings b
join public.services s on s.id = b.service_id and s.tenant_id = $1
join public.professionals p on p.id = b.professional_id and p.tenant_id = $1
where b.tenant_id = $1 and b.id = $2
"""

# `for share`: anonimizar y unir esperan a que termine, y si ya habían tomado la ficha se lee como quedó.
SQL_BLOQUEAR_FICHA = """
select id, name, phone, deleted_at from public.end_customers
where tenant_id = $1 and id = $2
for share
"""
# En orden de id, el mismo en que toma las dos fichas una unión.
SQL_BLOQUEAR_FICHAS = """
select id, name, phone, deleted_at from public.end_customers
where tenant_id = $1 and id = any($2::uuid[])
order by id
for share
"""

SQL_SERVICIOS_DE_PEDIDOS = """
select l.id, s.name as service_name
from public.lista_espera l
join public.services s on s.id = l.service_id and s.tenant_id = $1
where l.tenant_id = $1 and l.id = any($2::uuid[])
"""

# El enlace vence cuando empieza el hueco.
SQL_INSERTAR_AVISO = """
insert into public.avisos_hueco (tenant_id, lista_espera_id, professional_id, time_range, token_hash, vence_at)
values ($1, $2, $3, tstzrange($4::timestamptz, $5::timestamptz), $6, $4::timestamptz)
returning id
"""

SQL_FICHA_DEL_AVISO = """
select l.end_customer_id
from public.avisos_hueco a
join public.lista_espera l on l.id = a.lista_espera_id and l.tenant_id = $1
where a.tenant_id = $1 and a.id = $2
"""

SQL_REGISTRAR_ENVIO = """
insert into public.envios_manuales (tenant_id, end_customer_id, tipo, booking_id, aviso_hueco_id)
values ($1, $2, $3, $4, $5)
returning id, confirmado_at
"""


class ErrorMensaje(Exception):
    """Error de dominio: `estado` HTTP, `codigo` estable y `texto` para la persona."""

    estado = 409
    codigo = "error_mensaje"
    texto = "No se pudo preparar el mensaje."


class TurnoInexistente(ErrorMensaje):
    estado, codigo, texto = 404, "turno_no_encontrado", "Turno no encontrado"


class ClienteInexistente(ErrorMensaje):
    estado, codigo, texto = 404, "cliente_no_encontrado", "Cliente no encontrado"


class AvisoInexistente(ErrorMensaje):
    estado, codigo, texto = 404, "aviso_no_encontrado", "Ese aviso ya no existe"


class ProfesionalInexistente(ErrorMensaje):
    estado, codigo, texto = 404, "profesional_no_encontrado", "Profesional no encontrado"


class TurnoNoVigente(ErrorMensaje):
    codigo, texto = "turno_no_vigente", "Ese turno no admite este mensaje"


class TurnoSinQuienLoAtienda(ErrorMensaje):
    codigo, texto = "turno_sin_quien_lo_atienda", "Quien atendía este turno ya no atiende: pasalo a otra persona."


class TurnoConCambioPendiente(ErrorMensaje):
    codigo, texto = "turno_con_cambio_pendiente", "Este turno tiene un pedido de cambio sin resolver."


class FichaAnonimizada(ErrorMensaje):
    codigo, texto = "ficha_anonimizada", "Los datos de esa persona se borraron"


class SinTelefono(ErrorMensaje):
    codigo, texto = "sin_telefono", "Esa persona no tiene un teléfono válido"


class SinEnlacePublico(ErrorMensaje):
    codigo, texto = "sin_enlace_publico", "El negocio todavía no tiene dirección en la web de reservas"


class HuecoOcupado(ErrorMensaje):
    codigo, texto = "hueco_ocupado", "Ese horario ya no está libre"


class HuecoNoOfrecible(ErrorMensaje):
    codigo, texto = "hueco_no_ofrecible", "Ese horario ya no se puede ofrecer"


class SinPersonasEnEspera(ErrorMensaje):
    codigo, texto = "sin_personas_en_espera", "No hay nadie en lista de espera para ese horario"


class RangoInvalido(ErrorMensaje):
    estado, codigo, texto = 422, "rango_invalido", "El horario de fin tiene que ser posterior al de inicio"


class ReferenciaInvalida(ErrorMensaje):
    estado, codigo, texto = 422, "referencia_invalida", "Ese tipo de mensaje no corresponde con lo que se indicó"


class DemasiadosMensajes(ErrorMensaje):
    estado, codigo, texto = 429, "demasiados_mensajes", "Preparaste demasiados mensajes. Probá de nuevo más tarde."

    def __init__(self, espera_seg: float):
        super().__init__(self.texto)
        self.espera_seg = espera_seg


class TopeMensajes:
    """Topes por negocio y hora contra el abuso. En la memoria del proceso, como el resto de los topes del panel."""

    def __init__(self, borradores: int = BORRADORES_POR_HORA, envios: int = ENVIOS_POR_HORA) -> None:
        self._borradores = LimitadorIntentos(borradores, VENTANA_HORA_SEG)
        self._envios = LimitadorIntentos(envios, VENTANA_HORA_SEG)

    def borrador(self, tenant_id: uuid.UUID, cantidad: int = 1) -> None:
        """Toma `cantidad` borradores del cupo, todos o ninguno. No tiene ningún `await`: dos pedidos a la vez no se
        reparten lo que queda."""
        for tomados in range(cantidad):
            try:
                self._contar(self._borradores, tenant_id)
            except DemasiadosMensajes:
                for _ in range(tomados):
                    self._borradores.liberar(str(tenant_id))
                raise

    def envio(self, tenant_id: uuid.UUID) -> None:
        self._contar(self._envios, tenant_id)

    @staticmethod
    def _contar(limitador: LimitadorIntentos, tenant_id: uuid.UUID) -> None:
        resultado = limitador.intentar(str(tenant_id))
        if not resultado.permitido:
            raise DemasiadosMensajes(resultado.espera_seg)


@dataclass(frozen=True)
class Contexto:
    """Lo común a los borradores: la transacción, el negocio de la sesión, dónde vive la web de reservas y el tope."""

    conn: Any
    tenant_id: uuid.UUID
    origen_web: str
    tope: TopeMensajes
    ahora: datetime


async def _negocio(c: Contexto) -> tuple[str, str]:
    """El nombre del negocio y la dirección de su página de reservas."""
    fila = await c.conn.fetchrow(SQL_NEGOCIO, c.tenant_id)
    if fila is None or not fila["slug"]:
        raise SinEnlacePublico
    return fila["name"], f"{c.origen_web}/{fila['slug']}"


def _telefono(valor: str | None) -> str | None:
    try:
        return normalizar_e164(valor)
    except TelefonoInvalido:
        return None


async def _ficha_vigente(c: Contexto, ficha_id: uuid.UUID) -> Any:
    ficha = await c.conn.fetchrow(SQL_BLOQUEAR_FICHA, c.tenant_id, ficha_id)
    if ficha is None:
        raise ClienteInexistente
    if ficha["deleted_at"] is not None:
        raise FichaAnonimizada
    return ficha


async def _destinatario(c: Contexto, ficha_id: uuid.UUID) -> tuple[str | None, str]:
    """Nombre y teléfono de una ficha a la que se le puede escribir (deja la ficha tomada)."""
    ficha = await _ficha_vigente(c, ficha_id)
    telefono = _telefono(ficha["phone"])
    if telefono is None:
        raise SinTelefono
    return ficha["name"], telefono


def _borrador(
    tipo: str,
    ficha_id: uuid.UUID,
    nombre: str | None,
    telefono: str,
    texto: str,
    enlace: str,
    *,
    turno_id: uuid.UUID | None = None,
    aviso_id: uuid.UUID | None = None,
    inicio: datetime | None = None,
) -> dict[str, Any]:
    return {
        "tipo": tipo,
        "end_customer_id": ficha_id,
        "customer_name": nombre,
        "customer_phone": telefono,
        "texto": texto,
        "enlace": enlace,
        "whatsapp_url": textos.url_de_whatsapp(telefono, texto),
        "booking_id": turno_id,
        "aviso_hueco_id": aviso_id,
        "start_at": None if inicio is None else inicio.astimezone(ZONA_HORARIA),
    }


async def borrador_de_turno(c: Contexto, tipo: str, turno_id: uuid.UUID) -> dict[str, Any]:
    """Recordatorio o aviso de cambio de un turno que no empezó, con su enlace privado."""
    previo = await c.conn.fetchrow(SQL_TURNO, c.tenant_id, turno_id)
    if previo is None:
        raise TurnoInexistente
    negocio, pagina = await _negocio(c)
    nombre, telefono = await _destinatario(c, previo["end_customer_id"])
    # Se relee con la ficha tomada: el turno pudo cambiar mientras se esperaba.
    turno = await c.conn.fetchrow(SQL_TURNO, c.tenant_id, turno_id)
    if (
        turno is None
        or turno["end_customer_id"] != previo["end_customer_id"]
        or turno["status"] not in _ESTADOS[tipo]
        or turno["inicio"] <= c.ahora
    ):
        raise TurnoNoVigente
    if tipo == TIPO_RECORDATORIO:  # no se pide confirmar un turno que no se va a dar así
        if not turno["profesional_atiende"]:
            raise TurnoSinQuienLoAtienda
        vence = turno["cambio_pendiente_expira_at"]
        if vence is not None and vence > c.ahora:
            raise TurnoConCambioPendiente
    c.tope.borrador(c.tenant_id)
    token = await emitir_enlace(c.conn, tenant_id=c.tenant_id, booking_id=turno_id)
    enlace = f"{pagina}/turno#{token}"
    armar = textos.recordatorio if tipo == TIPO_RECORDATORIO else textos.cambio
    texto = armar(nombre, negocio, turno["service_name"], turno["professional_name"], turno["inicio"], enlace)
    await registrar(c.conn, AUDIT_BORRADOR, "bookings", turno_id, {"tipo": tipo})
    return _borrador(
        tipo,
        turno["end_customer_id"],
        nombre,
        telefono,
        texto,
        enlace,
        turno_id=turno_id,
        inicio=turno["inicio"],
    )


async def borrador_de_recuperacion(c: Contexto, ficha_id: uuid.UUID) -> dict[str, Any]:
    """El mensaje a quien hace tiempo que no viene: lleva la página de reservas, sin ningún token."""
    nombre, telefono = await _destinatario(c, ficha_id)
    negocio, pagina = await _negocio(c)
    c.tope.borrador(c.tenant_id)
    texto = textos.recuperacion(nombre, negocio, pagina)
    await registrar(c.conn, AUDIT_BORRADOR, "end_customers", ficha_id, {"tipo": TIPO_RECUPERACION})
    return _borrador(TIPO_RECUPERACION, ficha_id, nombre, telefono, texto, pagina)


async def _compatibles(
    c: Contexto, profesional_id: uuid.UUID, ventana: Ventana, desde: datetime
) -> dict[uuid.UUID, tuple[Any, datetime]]:
    """Por ficha, su pedido más viejo al que le sirve el hueco y en qué momento le empezaría el turno."""
    elegidos: dict[uuid.UUID, tuple[Any, datetime]] = {}
    for pedido in await c.conn.fetch(agenda.SQL_PEDIDOS_DEL_DIA, c.tenant_id, ventana.inicio.date()):
        inicio = agenda.inicio_para(pedido, profesional_id, ventana, desde)
        if inicio is not None:
            elegidos.setdefault(pedido["end_customer_id"], (pedido, inicio))
    return elegidos


async def _tanda(
    c: Contexto, profesional_id: uuid.UUID, ventana: Ventana, fichas: list[uuid.UUID]
) -> tuple[list[uuid.UUID], int]:
    """A quiénes se les prepara el aviso ahora y cuántas de las que faltan avisar quedan para después."""
    filas = await c.conn.fetch(
        hoy.SQL_PERSONAS_DEL_HUECO, c.tenant_id, fichas, profesional_id, ventana.inicio, ventana.fin
    )
    avisadas = {f["end_customer_id"]: f["enviado_at"] for f in filas if f["enviado_at"] is not None}
    faltan = [i for i in fichas if i not in avisadas]
    ya = sorted(avisadas, key=lambda i: avisadas[i])
    # Si todos entran en una tanda van juntos; si no, no se mezcla a quienes faltan con quienes ya lo recibieron, para
    # que la pantalla sepa cuándo se terminó.
    tanda = faltan if faltan and len(fichas) > TANDA_DE_AVISOS else faltan + ya
    return tanda[:TANDA_DE_AVISOS], max(0, len(faltan) - TANDA_DE_AVISOS)


async def borradores_de_hueco(
    c: Contexto, profesional_id: uuid.UUID, inicio: datetime, fin: datetime
) -> dict[str, Any]:
    """Un aviso con su enlace y su mensaje por cada persona de la lista de espera a la que le sirve el espacio libre
    [inicio, fin) de ese profesional: mismo día, su franja, su servicio y el profesional que pidió (o cualquiera).

    El espacio tiene que seguir libre y ser ofrecible con la regla de la agenda. Las personas sin teléfono válido
    vuelven aparte en `sin_telefono`, sin aviso.

    Se preparan de a `TANDA_DE_AVISOS`: primero quienes todavía no recibieron el aviso de este espacio (en el orden en
    que se anotaron) y después quienes lo recibieron hace más tiempo; si no entran todos en una tanda, estos vuelven
    recién cuando no falta nadie. `restantes` cuenta a quienes
    faltan avisar y quedaron fuera de la tanda: con los envíos de esta confirmados, el pedido siguiente sigue por ellos.
    El cupo de todos los enlaces de la tanda se toma antes de emitir el primero: si no alcanza, no se emite ninguno
    ni se gasta cupo. No revoca los avisos anteriores: uno deja de servir cuando empieza su horario o su pedido se
    cierra, y la web no deja tomar un horario ocupado.
    """
    if fin <= inicio:
        raise RangoInvalido
    ventana = Ventana(inicio.astimezone(ZONA_HORARIA), fin.astimezone(ZONA_HORARIA))
    dia = ventana.inicio.date()
    del_dia = await agenda.ver_agenda(c.conn, c.tenant_id, dia, c.ahora)
    profesional = next((p for p in del_dia["profesionales"] if p["professional_id"] == profesional_id), None)
    if profesional is None:
        raise ProfesionalInexistente
    if not any(x["start_at"] <= ventana.inicio and ventana.fin <= x["end_at"] for x in profesional["libres"]):
        raise HuecoOcupado
    desde = await agenda.reservable_desde(c.conn, c.tenant_id, dia, c.ahora)
    if desde is None or ventana.fin - max(ventana.inicio, desde) < agenda.MINIMO_OFRECIBLE:
        raise HuecoNoOfrecible

    candidatos = await _compatibles(c, profesional_id, ventana, desde)
    if not candidatos:
        raise SinPersonasEnEspera
    negocio, pagina = await _negocio(c)
    fichas = {f["id"]: f for f in await c.conn.fetch(SQL_BLOQUEAR_FICHAS, c.tenant_id, sorted(candidatos))}
    # Se releen con las fichas tomadas: un pedido pudo cerrarse o cambiar de ficha mientras se esperaba.
    elegidos = {
        ficha_id: eleccion
        for ficha_id, eleccion in (await _compatibles(c, profesional_id, ventana, desde)).items()
        if ficha_id in fichas and fichas[ficha_id]["deleted_at"] is None
    }
    if not elegidos:
        raise SinPersonasEnEspera
    telefonos = {i: telefono for i in elegidos if (telefono := _telefono(fichas[i]["phone"])) is not None}
    tanda, restantes = await _tanda(c, profesional_id, ventana, list(telefonos))
    pedidos = [elegidos[ficha_id][0]["id"] for ficha_id in tanda]
    servicios = {f["id"]: f["service_name"] for f in await c.conn.fetch(SQL_SERVICIOS_DE_PEDIDOS, c.tenant_id, pedidos)}

    c.tope.borrador(c.tenant_id, len(tanda))

    sin_telefono = [
        {"end_customer_id": ficha_id, "customer_name": fichas[ficha_id]["name"]}
        for ficha_id in elegidos
        if ficha_id not in telefonos
    ]
    borradores: list[dict[str, Any]] = []
    for ficha_id in tanda:
        pedido, comienzo = elegidos[ficha_id]
        nombre = fichas[ficha_id]["name"]
        telefono = telefonos[ficha_id]
        token = generar_clave_de_enlace()
        aviso = await c.conn.fetchrow(
            SQL_INSERTAR_AVISO,
            c.tenant_id,
            pedido["id"],
            profesional_id,
            comienzo,
            agenda.fin_del_turno(comienzo, pedido["duration_minutes"]),
            huella_de_clave_de_enlace(token),
        )
        enlace = f"{pagina}/hueco#{token}"
        texto = textos.aviso_hueco(
            nombre, negocio, servicios[pedido["id"]], profesional["professional_name"], comienzo, enlace
        )
        await registrar(c.conn, AUDIT_BORRADOR, "avisos_hueco", aviso["id"], {"tipo": TIPO_AVISO_HUECO})
        borradores.append(
            _borrador(
                TIPO_AVISO_HUECO,
                ficha_id,
                nombre,
                telefono,
                texto,
                enlace,
                aviso_id=aviso["id"],
                inicio=comienzo,
            )
        )
    return {"borradores": borradores, "sin_telefono": sin_telefono, "restantes": restantes}


@dataclass(frozen=True)
class Referencia:
    """De qué es el mensaje que se mandó: cada tipo usa exactamente uno de los tres."""

    booking_id: uuid.UUID | None = None
    aviso_hueco_id: uuid.UUID | None = None
    end_customer_id: uuid.UUID | None = None


_CAMPO_DE_CADA_TIPO = {
    TIPO_RECORDATORIO: "booking_id",
    TIPO_CAMBIO: "booking_id",
    TIPO_AVISO_HUECO: "aviso_hueco_id",
    TIPO_RECUPERACION: "end_customer_id",
}


async def confirmar_envio(
    conn: Any, tenant_id: uuid.UUID, tipo: str, referencia: Referencia, consumir: Callable[[], None]
) -> dict[str, Any]:
    """Registra que el mensaje se mandó. La ficha sale del turno o del aviso, no de quien llama; quién lo confirmó y
    cuándo los pone la base. `consumir` cuenta el envío para el tope del negocio."""
    campo = _CAMPO_DE_CADA_TIPO[tipo]
    valor = getattr(referencia, campo)
    if valor is None or [v for v in vars(referencia).values() if v is not None] != [valor]:
        raise ReferenciaInvalida
    consumir()
    if campo == "booking_id":
        turno = await conn.fetchrow(SQL_TURNO, tenant_id, valor)
        if turno is None:
            raise TurnoInexistente
        ficha_id = turno["end_customer_id"]
    elif campo == "aviso_hueco_id":
        aviso = await conn.fetchrow(SQL_FICHA_DEL_AVISO, tenant_id, valor)
        if aviso is None:
            raise AvisoInexistente
        ficha_id = aviso["end_customer_id"]
    else:
        ficha_id = valor
    ficha = await conn.fetchrow(SQL_BLOQUEAR_FICHA, tenant_id, ficha_id)
    if ficha is None:
        raise ClienteInexistente
    if ficha["deleted_at"] is not None:
        raise FichaAnonimizada
    envio = await conn.fetchrow(
        SQL_REGISTRAR_ENVIO, tenant_id, ficha_id, tipo, referencia.booking_id, referencia.aviso_hueco_id
    )
    await registrar(conn, AUDIT_ENVIO, "envios_manuales", envio["id"], {"tipo": tipo})
    return {
        "id": envio["id"],
        "tipo": tipo,
        "end_customer_id": ficha_id,
        "booking_id": referencia.booking_id,
        "aviso_hueco_id": referencia.aviso_hueco_id,
        "confirmado_at": envio["confirmado_at"].astimezone(ZONA_HORARIA),
    }
