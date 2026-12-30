"""El enlace de un aviso de hueco: leerlo y tomarlo (ARCHITECTURE.md §2.12): sin FastAPI.

  leer        servicio, profesional y horario del hueco, sin escribir nada
  confirmar   crea el turno con las reglas de reservar, usa el aviso y deja el pedido como cumplido

`conn` es la conexión de la transacción del negocio ya abierta. El enlace solo no confirma nada: hace falta la sesión
del acceso por código, y tiene que ser la de la ficha del pedido. Un token inexistente, mal formado, vencido, revocado,
usado, de un pedido cerrado, de otro negocio o de un profesional que el pedido no eligió da lo mismo: `None`.

Tope: `MAX_FALLOS_ENLACE_IP_HORA` intentos con un enlace que no sirve por hora, IP y negocio (se cuentan en
`fallos_codigo_web` con un HMAC propio, así no se mezclan con los del código de ingreso). Un intento que sirve no
escribe nada. Como el intento fallido se anota en la transacción, quien llama confirma la transacción y recién después
responde el error. El token no se guarda ni se loguea: a la base solo llega su hash.

Orden de bloqueo al confirmar: ficha, aviso, pedido (el mismo de anonimizar y unir), y después los de reservar.
"""

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from platform_audit import registrar
from turnos_dominio.lista_espera import PATRON_CLAVE_DE_ENLACE, huella_de_clave_de_enlace, profesional_compatible
from turnos_negocio import ZONA_HORARIA

from web_backend import consultas_acceso as sql_acceso
from web_backend import consultas_espera as sql
from web_backend import consultas_reservas, reservas
from web_backend.negocio import MODOS_RESERVABLES

MAX_FALLOS_ENLACE_IP_HORA = 10
AUDIT_HUECO_TOMADO = "web_hueco_tomado"


class DemasiadosIntentos(reservas.ErrorReserva):
    estado = 429
    codigo = "demasiados_intentos"
    mensaje = "Hubo demasiados intentos. Probá de nuevo más tarde."

    def __init__(self, espera_seg: int) -> None:
        super().__init__("tope de intentos con enlaces excedido")
        self.espera_seg = espera_seg


class HuecoNoDisponible(reservas.ErrorReserva):
    estado = 404
    codigo = "hueco_no_disponible"
    mensaje = "Ese enlace ya no está disponible."


class HuecoDeOtroEmail(reservas.ErrorReserva):
    estado = 403
    codigo = "hueco_de_otro_email"
    mensaje = "Ingresá con el mismo email con el que te anotaste en la lista de espera."


@dataclass(frozen=True)
class HuecoOfrecido:
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime


@dataclass(frozen=True)
class DatosParaTomar:
    """Lo mismo que puede hacer falta en una reserva común."""

    nombre: str | None
    telefono: str | None  # ya en E.164
    acepta_politica: bool
    version_politica: str | None


def _hmac(clave: str, dominio: str, *partes: str) -> str:
    mensaje = "\x00".join((dominio, *partes)).encode()
    return hmac.new(clave.encode(), mensaje, hashlib.sha256).hexdigest()


async def _exigir_cupo(conn: Any, tenant_id: uuid.UUID, ip_hash: str) -> None:
    """Lock por (negocio, IP) antes de contar: los intentos simultáneos no pasan todos el tope."""
    await conn.fetchval(sql_acceso.SQL_BLOQUEAR_PEDIDOS, f"enlace:{tenant_id}:{ip_hash}")
    fila = await conn.fetchrow(sql_acceso.SQL_ESPERA_TOPE_FALLOS_HORA, tenant_id, ip_hash, MAX_FALLOS_ENLACE_IP_HORA)
    if fila is not None:
        raise DemasiadosIntentos(int(fila["espera_seg"]))


async def _anotar_fallo(conn: Any, tenant_id: uuid.UUID, clave: str, ip_hash: str) -> None:
    await conn.fetchval(
        sql_acceso.SQL_REGISTRAR_FALLO, tenant_id, _hmac(clave, "enlace_hueco", str(tenant_id)), ip_hash
    )


async def _buscar(conn: Any, tenant_id: uuid.UUID, token: str) -> Any:
    if not PATRON_CLAVE_DE_ENLACE.fullmatch(token):
        return None
    return await conn.fetchrow(sql.SQL_AVISO_POR_TOKEN, tenant_id, huella_de_clave_de_enlace(token))


def _ofrecible(aviso: Any) -> bool:
    """Vigente, del profesional que la persona eligió y de un pedido que no se dio de baja. Que ya se haya usado se
    mira aparte: a la persona del pedido se le responde que el horario ya no está."""
    return (
        aviso is not None
        and aviso["vigente"]
        and aviso["estado"] != "cancelado"
        and profesional_compatible(aviso["profesional_pedido"], aviso["professional_id"])
    )


async def leer(conn: Any, *, tenant_id: uuid.UUID, token: str, ip: str, clave: str) -> HuecoOfrecido | None:
    """El hueco del enlace, o `None` (y el intento anotado) si no sirve. Si sirve no se escribe nada."""
    ip_hash = _hmac(clave, "ip_enlace_hueco", str(tenant_id), ip)
    await _exigir_cupo(conn, tenant_id, ip_hash)
    aviso = await _buscar(conn, tenant_id, token)
    datos = None
    if _ofrecible(aviso) and not aviso["usado"] and aviso["estado"] == "activo":
        datos = await conn.fetchrow(
            consultas_reservas.SQL_DATOS_RESERVA,
            tenant_id,
            aviso["professional_id"],
            aviso["service_id"],
            list(MODOS_RESERVABLES),
        )
    if datos is None:
        await _anotar_fallo(conn, tenant_id, clave, ip_hash)
        return None
    inicio = aviso["inicio"].astimezone(ZONA_HORARIA)
    return HuecoOfrecido(
        datos["servicio"], datos["profesional"], inicio, inicio + timedelta(minutes=datos["duration_minutes"])
    )


async def _bloquear(conn: Any, tenant_id: uuid.UUID, token: str, aviso: Any) -> Any:
    """Toma la ficha, el aviso y el pedido, en ese orden, y vuelve a leer el enlace ya con todo quieto."""
    if await conn.fetchrow(sql.SQL_BLOQUEAR_FICHA, tenant_id, aviso["end_customer_id"]) is None:
        raise reservas.FichaNoDisponible
    if await conn.fetchrow(sql.SQL_BLOQUEAR_AVISO, tenant_id, aviso["id"]) is None:
        return None
    if await conn.fetchrow(sql.SQL_BLOQUEAR_PEDIDO, tenant_id, aviso["lista_espera_id"]) is None:
        return None
    return await _buscar(conn, tenant_id, token)


async def confirmar(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    ficha_id: uuid.UUID,
    token: str,
    datos: DatosParaTomar,
    ip: str | None,
    ip_del_enlace: str,
    clave: str,
    limite_por_ip: int,
    ahora: datetime,
) -> reservas.ReservaCreada | None:
    """Toma el hueco para la ficha de la sesión. `None` si el enlace no sirve (con el intento anotado).

    `ip` es la del tope de reservas (`None` si no se conoce) e `ip_del_enlace` la del tope de intentos con enlaces.
    Si el horario ya se tomó (o este enlace ya se usó), `reservas.HorarioOcupado` con los horarios cercanos; todo error
    deshace la transacción entera: el aviso queda sin usar y el pedido activo.
    """
    ip_hash = _hmac(clave, "ip_enlace_hueco", str(tenant_id), ip_del_enlace)
    await _exigir_cupo(conn, tenant_id, ip_hash)
    aviso = await _buscar(conn, tenant_id, token)
    if not _ofrecible(aviso):
        await _anotar_fallo(conn, tenant_id, clave, ip_hash)
        return None
    if aviso["end_customer_id"] != ficha_id:
        raise HuecoDeOtroEmail
    aviso = await _bloquear(conn, tenant_id, token, aviso)
    if not _ofrecible(aviso) or aviso["end_customer_id"] != ficha_id:
        raise HuecoNoDisponible
    pedido = reservas.PedidoDeReserva(
        servicio_id=aviso["service_id"],
        profesional_id=aviso["professional_id"],
        inicio=aviso["inicio"].astimezone(ZONA_HORARIA),
        nombre=datos.nombre,
        telefono=datos.telefono,
        acepta_politica=datos.acepta_politica,
        version_politica=datos.version_politica,
    )
    if aviso["usado"] or aviso["estado"] != "activo":
        raise await reservas.horario_ocupado(conn, tenant_id, pedido, ahora)
    creada = await reservas.reservar(
        conn,
        tenant_id=tenant_id,
        ficha_id=ficha_id,
        pedido=pedido,
        ip=ip,
        clave=clave,
        limite_por_ip=limite_por_ip,
        ahora=ahora,
    )
    # Primero el aviso: la base solo deja cumplir un pedido con un aviso usado.
    await conn.fetchrow(sql.SQL_USAR_AVISO, tenant_id, aviso["id"])
    await conn.fetchrow(sql.SQL_CUMPLIR_PEDIDO, tenant_id, aviso["lista_espera_id"])
    await registrar(conn, AUDIT_HUECO_TOMADO, "lista_espera", aviso["lista_espera_id"], {"turno_id": str(creada.id)})
    return creada
