"""Anotarse en la lista de espera y ver y borrar los pedidos propios (ARCHITECTURE.md §2.12): sin FastAPI.

  anotar    mismas reglas de datos y consentimiento que reservar; un pedido repetido devuelve el que ya está
  listar    los pedidos activos propios desde hoy
  cancelar  da de baja un pedido activo propio

`conn` es la conexión de la transacción del negocio ya abierta. La persona es siempre la ficha de la sesión. Los errores
son de `reservas.ErrorReserva`. Topes: `MAX_PEDIDOS_ACTIVOS` pedidos activos por buzón y `MAX_PEDIDOS_IP_HORA` altas por
hora desde una misma IP en un negocio (contadas en la base, solo como HMAC). El `audit_log` no lleva datos personales.
"""

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from platform_audit import registrar
from turnos_negocio import ZONA_HORARIA

from web_backend import consultas_acceso as sql_acceso
from web_backend import consultas_espera as sql
from web_backend import consultas_reservas, reservas
from web_backend.huecos import FechaInvalida, parsear_fecha

MAX_PEDIDOS_ACTIVOS = 5
MAX_PEDIDOS_IP_HORA = 10

AUDIT_PEDIDO_ANOTADO = "web_lista_espera_anotada"
AUDIT_PEDIDO_BORRADO = "web_lista_espera_borrada"


class DiaInvalido(reservas.ErrorReserva):
    codigo = "fecha_invalida"
    mensaje = "La fecha no es válida: usá el formato AAAA-MM-DD."


class DiaFueraDeRango(reservas.ErrorReserva):
    codigo = "fecha_fuera_de_rango"

    def __init__(self, dias: int) -> None:
        super().__init__("día fuera de rango")
        self.mensaje = f"Solo te podés anotar para un día desde hoy y hasta {dias} días adelante."


class TopeDePedidosActivos(reservas.ErrorReserva):
    estado = 409
    codigo = "tope_de_pedidos_activos"
    mensaje = "Ya tenés el máximo de pedidos en la lista de espera. Borrá alguno para anotar otro."


class DemasiadosPedidos(reservas.ErrorReserva):
    estado = 429
    codigo = "demasiados_pedidos"
    mensaje = "Hiciste demasiados pedidos. Probá de nuevo más tarde."

    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de pedidos por hora excedido")
        self.espera_seg = espera_seg


class PedidoInexistente(reservas.ErrorReserva):
    estado = 404
    codigo = "no_encontrado"
    mensaje = "El pedido no existe."


@dataclass(frozen=True)
class Pedido:
    id: uuid.UUID
    servicio_id: uuid.UUID
    servicio: str
    profesional_id: uuid.UUID | None
    profesional: str | None
    dia: date
    franja: str
    estado: str


@dataclass(frozen=True)
class PedidoNuevo:
    """Lo que manda la persona: el día, la franja y, como en una reserva, sus datos si faltan."""

    servicio_id: uuid.UUID
    profesional_id: uuid.UUID | None  # nulo: "cualquiera"
    dia: str
    franja: str
    nombre: str | None
    telefono: str | None  # ya en E.164
    acepta_politica: bool
    version_politica: str | None


def pedido_de_fila(fila: Any) -> Pedido:
    return Pedido(
        fila["id"],
        fila["servicio_id"],
        fila["servicio"],
        fila["profesional_id"],
        fila["profesional"],
        fila["dia"],
        fila["franja"],
        fila["estado"],
    )


def hash_ip_espera(clave: str, tenant_id: uuid.UUID, ip: str) -> str:
    mensaje = "\x00".join(("ip_lista_espera", str(tenant_id), ip)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


def _como_reserva(pedido: PedidoNuevo, ahora: datetime) -> reservas.PedidoDeReserva:
    """El mismo pedido con la forma que entienden las reglas de reservar (el instante no se usa)."""
    return reservas.PedidoDeReserva(
        servicio_id=pedido.servicio_id,
        profesional_id=pedido.profesional_id,
        inicio=ahora,
        nombre=pedido.nombre,
        telefono=pedido.telefono,
        acepta_politica=pedido.acepta_politica,
        version_politica=pedido.version_politica,
    )


async def _leer(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, pedido_id: uuid.UUID) -> Pedido:
    return pedido_de_fila(await conn.fetchrow(sql.SQL_PEDIDO, tenant_id, ficha_id, pedido_id))


async def anotar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    pedido: PedidoNuevo,
    ip: str | None,
    clave: str,
    ahora: datetime,
) -> tuple[Pedido, bool]:
    """Anota el pedido. Devuelve el pedido y si es nuevo; uno repetido no escribe ni gasta cupo."""
    ficha = await conn.fetchrow(consultas_reservas.SQL_FICHA_DE_SESION, tenant_id, ficha_id)
    if ficha is None:
        raise reservas.FichaNoDisponible
    como_reserva = _como_reserva(pedido, ahora)
    de_la_persona = reservas.datos_de_la_persona(ficha, como_reserva)
    try:
        dia = parsear_fecha(pedido.dia)
    except FechaInvalida:
        raise DiaInvalido from None
    await reservas.datos_de_candidatos(conn, tenant_id, como_reserva)
    ultimo, dias = await reservas.ultimo_dia_para_reservar(conn, tenant_id, ahora)
    hoy = ahora.astimezone(ZONA_HORARIA).date()
    if not hoy <= dia <= ultimo:
        raise DiaFueraDeRango(dias)

    await conn.fetchval(sql.SQL_BLOQUEAR_ALTA, tenant_id, ficha_id)
    clave_del_pedido = (tenant_id, ficha_id, pedido.servicio_id, pedido.profesional_id, dia, pedido.franja)
    repetido = await conn.fetchrow(sql.SQL_PEDIDO_REPETIDO, *clave_del_pedido)
    if repetido is not None:
        return await _leer(conn, tenant_id, ficha_id, repetido["id"]), False
    if (await conn.fetchrow(sql.SQL_CONTAR_ACTIVOS, tenant_id, ficha_id, hoy))[0] >= MAX_PEDIDOS_ACTIVOS:
        raise TopeDePedidosActivos
    if ip is not None:
        fila = await conn.fetchrow(
            sql_acceso.SQL_TOPE_GLOBAL_EMAIL, hash_ip_espera(clave, tenant_id, ip), MAX_PEDIDOS_IP_HORA
        )
        if not fila["admitido"]:
            raise DemasiadosPedidos(int(fila["espera_seg"]))

    await conn.fetchval(sql_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
    await reservas.guardar_datos_de_la_persona(conn, tenant_id, ficha_id, de_la_persona)
    creado = await conn.fetchrow(sql.SQL_INSERTAR_PEDIDO, *clave_del_pedido)
    if creado is None:  # otra ficha se unió a esta justo ahora y trajo el mismo pedido
        existente = await conn.fetchrow(sql.SQL_PEDIDO_REPETIDO, *clave_del_pedido)
        return await _leer(conn, tenant_id, ficha_id, existente["id"]), False
    await registrar(conn, AUDIT_PEDIDO_ANOTADO, "lista_espera", creado["id"], {"franja": pedido.franja})
    return await _leer(conn, tenant_id, ficha_id, creado["id"]), True


async def listar(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, ahora: datetime) -> list[Pedido]:
    hoy = ahora.astimezone(ZONA_HORARIA).date()
    return [pedido_de_fila(f) for f in await conn.fetch(sql.SQL_PEDIDOS_ACTIVOS, tenant_id, ficha_id, hoy)]


async def cancelar(conn: Any, tenant_id: uuid.UUID, ficha_id: uuid.UUID, pedido_id: str) -> None:
    """Da de baja un pedido activo propio; uno ajeno, inexistente, cerrado o con un id que no es un id es el mismo
    `PedidoInexistente`."""
    try:
        identificador = uuid.UUID(pedido_id)
    except ValueError:
        raise PedidoInexistente from None
    await conn.fetchval(sql_acceso.SQL_FIJAR_ACTOR, str(ficha_id))
    if await conn.fetchrow(sql.SQL_CANCELAR_PEDIDO, tenant_id, identificador, ficha_id) is None:
        raise PedidoInexistente
    await registrar(conn, AUDIT_PEDIDO_BORRADO, "lista_espera", identificador, {})
