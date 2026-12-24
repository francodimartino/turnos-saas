"""Límites anti-abuso opcionales del alta de turnos. Único lugar donde viven los defaults.

Cada tenant puede sobrescribirlos en `tenants.settings` (la base valida los rangos con el trigger
`tenants_validar_settings`); si la clave falta, rige el default: no se guarda en la base.
Es una regla opcional: el canal que la quiere (el bot) pasa `LimitesReserva` a `crear_turno`; el canal que no
(el staff desde el panel) no la pasa y no se aplica ninguno.
"""

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from turnos_negocio import ZONA_HORARIA

from turnos_dominio.settings_tenant import (
    ANTICIPACION_MAXIMA_DEFECTO_DIAS,
    CLAVE_ANTICIPACION_MAXIMA,
    RANGOS_ENTEROS_SETTINGS,
)

# (clave en tenants.settings, mínimo, máximo, default)
MAX_ACTIVOS_POR_CLIENTE = ("booking_max_active_per_customer", 1, 50, 5)
MAX_POR_HORA = ("booking_max_per_hour", 1, 60, 3)
ANTICIPACION_MINIMA_MINUTOS = ("booking_min_notice_minutes", 0, 1440, 30)
# Hasta cuántos días adelante se puede reservar o mover un turno. Rango y default salen de `settings_tenant`.
ANTICIPACION_MAXIMA_DIAS = (
    CLAVE_ANTICIPACION_MAXIMA,
    *RANGOS_ENTEROS_SETTINGS[CLAVE_ANTICIPACION_MAXIMA],
    ANTICIPACION_MAXIMA_DEFECTO_DIAS,
)

VENTANA_POR_HORA_MINUTOS = 60

MOTIVO_TOPE_ACTIVOS = "tope_activos"
MOTIVO_LIMITE_POR_HORA = "limite_por_hora"
MOTIVO_ANTICIPACION = "anticipacion"


@dataclass(frozen=True)
class LimitesReserva:
    max_activos_por_cliente: int = MAX_ACTIVOS_POR_CLIENTE[3]
    max_por_hora: int = MAX_POR_HORA[3]
    anticipacion_minutos: int = ANTICIPACION_MINIMA_MINUTOS[3]
    anticipacion_maxima_dias: int = ANTICIPACION_MAXIMA_DIAS[3]


def interpretar(valor: object, regla: tuple[str, int, int, int]) -> int:
    """Entero del setting si es válido y está en rango; si no (falta o es basura), el default."""
    _, minimo, maximo, defecto = regla
    # `settings ->> clave` de un número jsonb con escala (30.0, que la base acepta por ser entero) llega como "30.0".
    entero = re.fullmatch(r"(\d{1,5})(?:\.0{1,6})?", valor) if isinstance(valor, str) else None
    if entero is not None and minimo <= int(entero.group(1)) <= maximo:
        return int(entero.group(1))
    return defecto


def interpretar_de_json(valor: object, regla: tuple[str, int, int, int]) -> int:
    """Igual que `interpretar`, pero sobre un valor ya decodificado de `tenants.settings` (int, float, texto, None).

    Da el mismo resultado que leer la clave con `settings ->> clave`: 30 y 30.0 valen 30; un texto, un booleano o un
    número fuera de rango cae al default.
    """
    if valor is None or isinstance(valor, bool):
        return regla[3]
    return interpretar(valor if isinstance(valor, str) else json.dumps(valor), regla)


SQL_ANTICIPACION_MAXIMA = "select settings ->> 'booking_max_advance_days' from public.tenants where id = $1"


CODIGO_NEGOCIO_INEXISTENTE = "negocio_inexistente"
CODIGO_ANTICIPACION_NO_DISPONIBLE = "anticipacion_maxima_no_disponible"


class AnticipacionMaximaNoDisponible(Exception):  # noqa: N818
    """No se pudo leer la anticipación máxima. `codigo` es estable: `negocio_inexistente` o
    `anticipacion_maxima_no_disponible` (la base no respondió: timeout, caída, error)."""

    def __init__(self, codigo: str) -> None:
        super().__init__(codigo)
        self.codigo = codigo


async def anticipacion_maxima_dias(conn: Any, tenant_id: uuid.UUID) -> int:
    """`booking_max_advance_days` del tenant (1 a 365), o 90 si la clave falta o no es un entero válido.

    Única lectura de esta regla. Un negocio que no existe NO cae al default (sería ofrecer reservas a un negocio
    inexistente): levanta `AnticipacionMaximaNoDisponible("negocio_inexistente")`. Una falla de la conexión
    levanta `AnticipacionMaximaNoDisponible("anticipacion_maxima_no_disponible")` en vez de subir cruda. Cada
    llamada es una lectura independiente y sin estado: dos llamadas concurrentes o repetidas no se afectan.
    """
    try:
        fila = await conn.fetchrow(SQL_ANTICIPACION_MAXIMA, tenant_id)
    except Exception as error:
        raise AnticipacionMaximaNoDisponible(CODIGO_ANTICIPACION_NO_DISPONIBLE) from error
    if fila is None:
        raise AnticipacionMaximaNoDisponible(CODIGO_NEGOCIO_INEXISTENTE)
    return interpretar(fila[0], ANTICIPACION_MAXIMA_DIAS)


def ultimo_dia_reservable(hoy: date, dias: int) -> date:
    """Último día (del calendario del negocio) en que se puede reservar o mover un turno: hoy + `dias`."""
    return hoy + timedelta(days=dias)


def supera_anticipacion_maxima(inicio: datetime, ahora: datetime, dias: int) -> bool:
    """El turno queda en un día posterior al último reservable (`ultimo_dia_reservable`).

    Única regla de este borde, para el bot y la web: se compara por día del calendario del negocio, no por instante.
    Todo el último día se acepta, a cualquier hora; el primer instante del día siguiente se rechaza.
    """
    hoy = ahora.astimezone(ZONA_HORARIA).date()
    return inicio.astimezone(ZONA_HORARIA).date() > ultimo_dia_reservable(hoy, dias)


class ReservaRechazada(Exception):
    """Un límite impidió crear el turno. `motivo` es una de las constantes MOTIVO_*."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo
