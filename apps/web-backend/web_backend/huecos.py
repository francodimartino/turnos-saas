"""Dominio de los horarios libres de la web pública (ARCHITECTURE.md §2.12, §7.1): sin FastAPI.

El cálculo es el de `turnos_dominio.calcular_huecos`, el mismo que usa el bot. Acá solo se arma el rango a partir de
fechas del calendario del negocio, se acota (nadie pide un año de huecos de una sola vez) y se aplica la anticipación
mínima y la anticipación máxima de reserva del negocio, que salen de sus settings con el mismo default que el bot
(la máxima, por la lectura única de `turnos_dominio.limites`).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from turnos_dominio import Ventana, calcular_huecos, calcular_huecos_por_profesional, unir_huecos
from turnos_dominio.limites import (
    ANTICIPACION_MINIMA_MINUTOS,
    AnticipacionMaximaNoDisponible,
    anticipacion_maxima_dias,
    interpretar,
    ultimo_dia_reservable,
)
from turnos_http.fechas import en_rango
from turnos_negocio import ZONA_HORARIA

from web_backend import consultas
from web_backend.negocio import MODOS_RESERVABLES

# Días que abarca un pedido (contando el primero y el último). Hasta cuántos días desde hoy se puede mirar lo fija
# cada negocio (`anticipacion_maxima_dias`).
MAX_DIAS_RANGO = 31


class ErrorHuecos(Exception):
    """Pedido de horarios que no se puede atender. `codigo` y `mensaje` son los que ve el cliente."""

    estado = 422
    espera_seg: int | None = None
    codigo = "pedido_invalido"
    mensaje = "El pedido de horarios no es válido."


class FechaInvalida(ErrorHuecos):
    codigo = "fecha_invalida"
    mensaje = "La fecha no es válida: usá el formato AAAA-MM-DD."


class RangoInvalido(ErrorHuecos):
    codigo = "rango_invalido"
    mensaje = "La fecha final es anterior a la inicial."


class RangoDemasiadoGrande(ErrorHuecos):
    codigo = "rango_demasiado_grande"
    mensaje = f"El rango no puede abarcar más de {MAX_DIAS_RANGO} días."


class FechaFueraDeRango(ErrorHuecos):
    """Fecha pasada, o más allá de lo que el negocio deja reservar (`dias` es su límite; sin él, solo el pasado)."""

    codigo = "fecha_fuera_de_rango"

    def __init__(self, dias: int | None = None) -> None:
        super().__init__("fecha fuera de rango")
        if dias is None:
            self.mensaje = "Solo se pueden consultar horarios desde hoy."
        else:
            self.mensaje = f"Solo se pueden consultar horarios desde hoy y hasta {dias} días adelante."


class NegocioInexistente(ErrorHuecos):
    estado = 404
    codigo = "negocio_inexistente"
    mensaje = "El negocio no existe."


class AnticipacionNoDisponible(ErrorHuecos):
    estado = 503
    espera_seg = 1
    codigo = "anticipacion_maxima_no_disponible"
    mensaje = "No pudimos consultar los horarios en este momento. Probá de nuevo en unos segundos."


class ServicioOProfesionalInexistente(ErrorHuecos):
    estado = 404
    codigo = "no_encontrado"
    mensaje = "El servicio o el profesional no existe."


@dataclass(frozen=True)
class RangoAcotado:
    """Rango pedido ya recortado al límite de anticipación.

    `rango` es `None` si el pedido empieza después del último día consultable. `limite_alcanzado` es verdadero cuando
    la ventana llega al último día consultable (o lo pasa): no hay más fechas que pedir. `ultima_fecha` es ese día.
    """

    rango: Ventana | None
    limite_alcanzado: bool
    ultima_fecha: date


@dataclass(frozen=True)
class ConsultaHuecos:
    """Pedido ya validado en forma (ids, fechas, tope del rango, no pasado). El límite del negocio se aplica después.

    Sin `profesional_id` es "cualquiera": la unión de los horarios de quienes hacen el servicio.
    """

    servicio_id: uuid.UUID
    profesional_id: uuid.UUID | None
    desde: date
    hasta: date


@dataclass(frozen=True)
class ResultadoHuecos:
    huecos: list[Ventana]
    limite_alcanzado: bool
    ultima_fecha: date


async def anticipacion_del_negocio(conn: Any, tenant_id: uuid.UUID) -> int:
    """Días de anticipación máxima del negocio (lectura única del dominio). Una falla es un error de dominio."""
    try:
        return await anticipacion_maxima_dias(conn, tenant_id)
    except AnticipacionMaximaNoDisponible as error:
        raise (NegocioInexistente() if error.codigo == "negocio_inexistente" else AnticipacionNoDisponible()) from None


def parsear_fecha(texto: str) -> date:
    """`AAAA-MM-DD` del calendario del negocio; un día que no existe (30 de febrero) es `FechaInvalida`."""
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise FechaInvalida from None


def validar_rango(desde: date, hasta: date, ahora: datetime) -> date:
    """Lo que no depende del negocio: orden, tamaño, que no empiece en el pasado y que no pase del último año admitido
    (`turnos_http.fechas`). Devuelve "hoy" del negocio."""
    if hasta < desde:
        raise RangoInvalido
    if (hasta - desde).days + 1 > MAX_DIAS_RANGO:
        raise RangoDemasiadoGrande
    hoy = ahora.astimezone(ZONA_HORARIA).date()
    if desde < hoy or not en_rango(hasta):
        raise FechaFueraDeRango
    return hoy


def ventana_del_dia(dia: date) -> Ventana:
    """Medianoche local de `dia` a la del día siguiente."""
    return Ventana(
        datetime.combine(dia, time.min, tzinfo=ZONA_HORARIA),
        datetime.combine(dia + timedelta(days=1), time.min, tzinfo=ZONA_HORARIA),
    )


def acotar_rango(desde: date, hasta: date, hoy: date, dias_maximos: int) -> RangoAcotado:
    """Recorta el rango al último día consultable (hoy + `dias_maximos`); si el pedido empieza después, no hay rango."""
    ultima = ultimo_dia_reservable(hoy, dias_maximos)
    if desde > ultima:
        return RangoAcotado(None, True, ultima)
    hasta = min(hasta, ultima)
    rango = Ventana(
        datetime.combine(desde, time.min, tzinfo=ZONA_HORARIA),
        datetime.combine(hasta + timedelta(days=1), time.min, tzinfo=ZONA_HORARIA),
    )
    return RangoAcotado(rango, hasta == ultima, ultima)


def armar_rango(desde: date, hasta: date, ahora: datetime, dias_maximos: int) -> RangoAcotado:
    """Rango [medianoche local de `desde`, medianoche local del día siguiente a `hasta`), recortado al límite.

    `hasta` es inclusive. Las fechas son del calendario del negocio, no UTC: a las 22:30 del 2 de noviembre en
    Buenos Aires el 2 todavía es hoy aunque en UTC ya sea el 3. Lo que pasa del último día consultable
    (hoy + `dias_maximos`, el límite del negocio) se recorta; si el pedido empieza después, no hay rango y se avisa
    que es el final. Pedir una fecha anterior a hoy sí es un error.
    """
    hoy = validar_rango(desde, hasta, ahora)
    return acotar_rango(desde, hasta, hoy, dias_maximos)


def armar_consulta(
    servicio_id: str, profesional_id: str | None, desde: str, hasta: str, ahora: datetime
) -> ConsultaHuecos:
    """Valida el pedido ya con la forma correcta (ids y fechas con su largo y formato), sin tocar la base."""
    inicio, fin = parsear_fecha(desde), parsear_fecha(hasta)
    validar_rango(inicio, fin, ahora)
    elegido = None if profesional_id is None else uuid.UUID(profesional_id)
    return ConsultaHuecos(uuid.UUID(servicio_id), elegido, inicio, fin)


async def profesionales_reservables(conn: Any, tenant_id: uuid.UUID, servicio_id: uuid.UUID) -> list[Any]:
    """Las filas de quienes hacen el servicio y la web puede reservar (ninguna si no existe o es de otro negocio)."""
    return await conn.fetch(consultas.SQL_PROFESIONALES_RESERVABLES, tenant_id, servicio_id, list(MODOS_RESERVABLES))


async def buscar_huecos(conn: Any, tenant_id: uuid.UUID, consulta: ConsultaHuecos, ahora: datetime) -> ResultadoHuecos:
    """Huecos libres del profesional (o de cualquiera) para el servicio. `conn` ya tiene el contexto de `tenant_id`.

    El límite de anticipación se lee del negocio en cada consulta: un cambio del owner rige desde la siguiente.
    """
    candidatos: list[uuid.UUID] = []
    if consulta.profesional_id is None:
        candidatos = [
            f["profesional_id"] for f in await profesionales_reservables(conn, tenant_id, consulta.servicio_id)
        ]
        existe = bool(candidatos)
    else:
        par = await conn.fetchrow(
            consultas.SQL_PAR_RESERVABLE,
            tenant_id,
            consulta.servicio_id,
            consulta.profesional_id,
            list(MODOS_RESERVABLES),
        )
        existe = par is not None
    if not existe:
        raise ServicioOProfesionalInexistente
    dias = await anticipacion_del_negocio(conn, tenant_id)
    acotado = acotar_rango(consulta.desde, consulta.hasta, validar_rango(consulta.desde, consulta.hasta, ahora), dias)
    if acotado.rango is None:
        return ResultadoHuecos([], True, acotado.ultima_fecha)  # posterior al límite: no hay nada que calcular
    fila = await conn.fetchrow(consultas.SQL_AVISO_MINIMO, tenant_id)
    minutos = interpretar(None if fila is None else fila["aviso_minimo"], ANTICIPACION_MINIMA_MINUTOS)
    no_antes_de = ahora + timedelta(minutes=minutos)
    if consulta.profesional_id is None:
        libres = unir_huecos(
            await calcular_huecos_por_profesional(
                conn, candidatos, consulta.servicio_id, acotado.rango, no_antes_de=no_antes_de
            )
        )
    else:
        libres = await calcular_huecos(
            conn, consulta.profesional_id, consulta.servicio_id, acotado.rango, no_antes_de=no_antes_de
        )
    return ResultadoHuecos(libres, acotado.limite_alcanzado, acotado.ultima_fecha)
