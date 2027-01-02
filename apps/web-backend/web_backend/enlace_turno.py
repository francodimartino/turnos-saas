"""El enlace privado de un turno: verlo, confirmar la asistencia, cancelar y cambiar de horario (ARCHITECTURE.md §2.12),
sin FastAPI.

  abrir       el turno del enlace, para leerlo
  tomar       lo mismo, con la ficha bloqueada, para escribir
  ver         los datos de ese turno: ni el nombre, ni el teléfono, ni el email de la persona
  confirmar   anota que va a asistir (una sola vez)
  cancelar, mover, ventana_para_mover   los de `cambios_turno`, con el canal `enlace`; solo cambian día y hora

No hay sesión: quien tiene el enlace actúa como la ficha de ese turno, y solo sobre ese turno. El código corto del
turno no sirve para entrar. La verificación del token es de `turnos_dominio.enlace_turno`; un enlace inexistente, mal
formado, revocado, vencido, de otro negocio, de un turno que ya empezó o de una ficha anonimizada da lo mismo (`None`)
y cuenta para el tope por IP de `tope_enlaces`. Como el intento se anota en la transacción, quien llama la confirma y
recién después responde el error. El token no se guarda ni se loguea.

Orden de bloqueo al escribir: ficha, turno y después enlace o confirmación.
"""

import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal, TypeVar

from platform_audit import registrar
from turnos_dominio import TurnoNoModificable, Ventana, exigir_modificable
from turnos_dominio.cambios import plazo_cancelacion_horas
from turnos_dominio.enlace_turno import EnlaceVigente, buscar_enlace_vigente
from turnos_negocio import ZONA_HORARIA

from web_backend import cambios_turno, huecos
from web_backend import consultas_enlace as sql
from web_backend import consultas_espera as sql_espera
from web_backend.tope_enlaces import anotar_fallo

CANAL: Literal["enlace"] = "enlace"
AUDIT_TURNO_CONFIRMADO = "web_turno_confirmado_por_enlace"
SQLSTATE_CHECK = "23514"
MAX_LARGO_CONTACTO = 300

_T = TypeVar("_T")


class EnlaceNoDisponible(cambios_turno.ErrorCambio):
    estado = 404
    codigo = "enlace_no_disponible"
    mensaje = "Ese enlace ya no está disponible."


@dataclass(frozen=True)
class TurnoDelEnlace:
    codigo: str
    servicio: str
    profesional: str
    inicio: datetime
    fin: datetime
    estado: str
    confirmado: bool
    inicio_propuesto: datetime | None
    fin_propuesto: datetime | None
    cambio_vence_en: datetime | None
    en_plazo: bool  # todavía se puede cancelar o cambiar de horario por acá
    horas_plazo: int
    contacto: str | None  # el del local, solo cuando ya no está en plazo
    # quién lo atendía, solo si el turno se pasó, esa persona ya no atiende y el turno no empezó
    atendia_antes: str | None
    profesional_atiende: bool  # falso: quien figura en el turno ya no atiende


async def abrir(
    conn: Any, *, tenant_id: uuid.UUID, token: str, ip: str, clave: str, ahora: datetime
) -> EnlaceVigente | None:
    """El turno del enlace, o `None` (y el intento anotado) si no sirve. Si sirve no se escribe nada."""
    enlace = await buscar_enlace_vigente(conn, tenant_id=tenant_id, token=token, ahora=ahora)
    if enlace is None:
        await anotar_fallo(conn, tenant_id, clave, ip, "turno")
    return enlace


async def tomar(
    conn: Any, *, tenant_id: uuid.UUID, token: str, ip: str, clave: str, ahora: datetime
) -> EnlaceVigente | None:
    """Como `abrir`, con la ficha bloqueada antes de tocar el turno (el mismo orden que anonimizar y unir).

    El enlace se vuelve a leer con la ficha tomada: lo que anonimizó, unió o canceló mientras tanto ya se ve.
    """
    enlace = await buscar_enlace_vigente(conn, tenant_id=tenant_id, token=token, ahora=ahora)
    if enlace is not None:
        ficha = await conn.fetchrow(sql_espera.SQL_BLOQUEAR_FICHA, tenant_id, enlace.end_customer_id)
        enlace = None
        if ficha is not None:
            enlace = await buscar_enlace_vigente(conn, tenant_id=tenant_id, token=token, ahora=ahora)
    if enlace is None:
        await anotar_fallo(conn, tenant_id, clave, ip, "turno")
    return enlace


async def contacto_del_local(conn: Any, tenant_id: uuid.UUID) -> str | None:
    """`local_contacto` (texto libre que carga el negocio), en una línea y recortado; `None` si no lo cargó."""
    valor = await conn.fetchval(sql.SQL_CONTACTO, tenant_id)
    if not isinstance(valor, str):
        return None
    return " ".join(valor.split())[:MAX_LARGO_CONTACTO] or None


def _local(instante: datetime | None) -> datetime | None:
    return None if instante is None else instante.astimezone(ZONA_HORARIA)


async def _leer_turno(conn: Any, tenant_id: uuid.UUID, enlace: EnlaceVigente, ahora: datetime) -> Any:
    fila = await conn.fetchrow(sql.SQL_TURNO_DEL_ENLACE, tenant_id, enlace.booking_id, ahora)
    if fila is None:
        raise EnlaceNoDisponible
    return fila


async def ver(conn: Any, *, tenant_id: uuid.UUID, enlace: EnlaceVigente, ahora: datetime) -> TurnoDelEnlace:
    fila = await _leer_turno(conn, tenant_id, enlace, ahora)
    horas = await plazo_cancelacion_horas(conn, tenant_id)
    en_plazo = fila["inicio"] - ahora >= timedelta(hours=horas)
    return TurnoDelEnlace(
        codigo=fila["codigo"],
        servicio=fila["servicio"],
        profesional=fila["profesional"],
        inicio=fila["inicio"].astimezone(ZONA_HORARIA),
        fin=fila["fin"].astimezone(ZONA_HORARIA),
        estado=fila["status"],
        confirmado=fila["confirmado"],
        inicio_propuesto=_local(fila["inicio_propuesto"]),
        fin_propuesto=_local(fila["fin_propuesto"]),
        cambio_vence_en=_local(fila["cambio_vence_en"]),
        en_plazo=en_plazo,
        horas_plazo=horas,
        contacto=None if en_plazo else await contacto_del_local(conn, tenant_id),
        atendia_antes=fila["atendia_antes"],
        profesional_atiende=fila["profesional_atiende"],
    )


async def confirmar(conn: Any, *, tenant_id: uuid.UUID, enlace: EnlaceVigente, ahora: datetime) -> TurnoDelEnlace:
    """Anota que la persona va a asistir y devuelve el turno. Repetirlo no cambia nada ni vuelve a auditar."""
    fila = await _leer_turno(conn, tenant_id, enlace, ahora)
    try:
        exigir_modificable(fila, ahora)
    except TurnoNoModificable:
        raise cambios_turno.TurnoNoVigente from None
    await cambios_turno.fijar_actor(conn, enlace.end_customer_id)
    try:
        nueva = await conn.fetchrow(sql.SQL_CONFIRMAR, tenant_id, enlace.booking_id)
    except Exception as error:
        # El turno empezó, se canceló o la ficha se anonimizó entre la lectura y el alta: lo dice la base.
        if getattr(error, "sqlstate", None) == SQLSTATE_CHECK:
            raise cambios_turno.TurnoNoVigente from None
        raise
    if nueva is not None:
        await registrar(conn, AUDIT_TURNO_CONFIRMADO, "bookings", enlace.booking_id, {"canal": CANAL})
    return await ver(conn, tenant_id=tenant_id, enlace=enlace, ahora=ahora)


async def _con_contacto(conn: Any, tenant_id: uuid.UUID, operacion: Awaitable[_T]) -> _T:
    """El error de fuera de plazo lleva el contacto del local; un turno que ya no está es el enlace que no sirve."""
    try:
        return await operacion
    except cambios_turno.FueraDePlazo as error:
        error.extra = {**error.extra, "contacto": await contacto_del_local(conn, tenant_id)}
        raise
    except cambios_turno.TurnoInexistente:
        raise EnlaceNoDisponible from None


async def cancelar(
    conn: Any, *, tenant_id: uuid.UUID, enlace: EnlaceVigente, ahora: datetime
) -> cambios_turno.TurnoCanceladoPropio:
    return await _con_contacto(
        conn,
        tenant_id,
        cambios_turno.cancelar(
            conn,
            tenant_id=tenant_id,
            ficha_id=enlace.end_customer_id,
            turno_id=enlace.booking_id,
            ahora=ahora,
            canal=CANAL,
        ),
    )


async def mover(
    conn: Any, *, tenant_id: uuid.UUID, enlace: EnlaceVigente, nuevo_inicio: datetime, ahora: datetime
) -> cambios_turno.TurnoMovidoPropio:
    return await _con_contacto(
        conn,
        tenant_id,
        cambios_turno.mover(
            conn,
            tenant_id=tenant_id,
            ficha_id=enlace.end_customer_id,
            turno_id=enlace.booking_id,
            nuevo_inicio=nuevo_inicio,
            ahora=ahora,
            canal=CANAL,
        ),
    )


async def ventana_para_mover(
    conn: Any, *, tenant_id: uuid.UUID, enlace: EnlaceVigente, desde: date, hasta: date, ahora: datetime
) -> tuple[list[Ventana], huecos.RangoAcotado]:
    return await _con_contacto(
        conn,
        tenant_id,
        cambios_turno.ventana_para_mover(
            conn,
            tenant_id=tenant_id,
            ficha_id=enlace.end_customer_id,
            turno_id=enlace.booking_id,
            desde=desde,
            hasta=hasta,
            ahora=ahora,
        ),
    )
