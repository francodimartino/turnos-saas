"""Visitas de un cliente: único lugar donde se definen la visita, el intervalo habitual y quién es para recuperar.

- **Visita:** un día con al menos un turno confirmado o completado que ya terminó. Varios turnos del mismo día son una
  sola visita.
- **Próximo turno:** el primero por empezar o en curso que sigue en pie: confirmado, o pendiente sin vencer.
- **Intervalo habitual:** la mediana de los días entre visitas; solo con al menos `MIN_VISITAS_INTERVALO`.
- **Para recuperar:** tiene intervalo, pasaron más de `FACTOR_RECUPERAR` intervalos desde la última visita y no tiene
  próximo turno. Una ficha anonimizada nunca.

Los días se cuentan entre fechas del calendario en la zona del negocio, no en bloques de 24 horas.
"""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from itertools import pairwise
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

from turnos_negocio import ZONA_HORARIA

MIN_VISITAS_INTERVALO = 3
FACTOR_RECUPERAR = 1.5

_ESTADOS_DE_VISITA = ("confirmed", "completed")

# Los cancelados no cuentan para nada: se descartan en la base. El resto de la regla está en `resumir_visitas`.
SQL_TURNOS_DE_CLIENTES = """
select end_customer_id, lower(time_range) as inicio, upper(time_range) as fin, status, pending_expires_at
from public.bookings
where tenant_id = $1 and end_customer_id = any($2::uuid[]) and status <> 'cancelled'
"""


@dataclass(frozen=True)
class ResumenVisitas:
    visitas: int
    ultima_visita: date | None
    proximo_turno: datetime | None
    # La mediana exacta (puede tener medio día); para mostrarla está `intervalo_dias`.
    intervalo: float | None
    para_recuperar: bool

    @property
    def intervalo_dias(self) -> int | None:
        """El intervalo en días enteros, con el medio día hacia arriba."""
        return None if self.intervalo is None else int(self.intervalo + 0.5)


def _sigue_en_pie(turno: Mapping[str, Any], ahora: datetime) -> bool:
    if turno["status"] == "confirmed":
        return True
    return turno["status"] == "pending" and turno["pending_expires_at"] > ahora


def resumir_visitas(
    turnos: Iterable[Mapping[str, Any]],
    ahora: datetime,
    *,
    anonimizado: bool = False,
    zona: ZoneInfo = ZONA_HORARIA,
) -> ResumenVisitas:
    """Aplica la regla a los turnos de un cliente (`inicio`, `fin`, `status` y `pending_expires_at` de cada uno)."""
    dias: set[date] = set()
    proximos: list[datetime] = []
    for turno in turnos:
        if turno["fin"] > ahora:
            if _sigue_en_pie(turno, ahora):
                proximos.append(turno["inicio"])
        elif turno["status"] in _ESTADOS_DE_VISITA:
            dias.add(turno["inicio"].astimezone(zona).date())
    fechas = sorted(dias)
    proximo = min(proximos, default=None)

    intervalo = None
    if len(fechas) >= MIN_VISITAS_INTERVALO:
        intervalo = float(median((b - a).days for a, b in pairwise(fechas)))
    para_recuperar = (
        not anonimizado
        and proximo is None
        and intervalo is not None
        and (ahora.astimezone(zona).date() - fechas[-1]).days > FACTOR_RECUPERAR * intervalo
    )
    return ResumenVisitas(
        visitas=len(fechas),
        ultima_visita=fechas[-1] if fechas else None,
        proximo_turno=proximo,
        intervalo=intervalo,
        para_recuperar=para_recuperar,
    )


async def turnos_por_cliente(
    conn: Any, tenant_id: uuid.UUID, clientes: list[uuid.UUID]
) -> dict[uuid.UUID, list[Mapping[str, Any]]]:
    """Los turnos no cancelados de todos esos clientes, en una sola consulta. Quien no tiene, no aparece.

    La conexión debe venir de una transacción con el tenant fijado; el filtro por `tenant_id` además es explícito.
    """
    agrupados: dict[uuid.UUID, list[Mapping[str, Any]]] = {}
    if not clientes:
        return agrupados
    for fila in await conn.fetch(SQL_TURNOS_DE_CLIENTES, tenant_id, clientes):
        agrupados.setdefault(fila["end_customer_id"], []).append(fila)
    return agrupados
