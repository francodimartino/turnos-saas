"""Los horarios cercanos que se ofrecen cuando el elegido está ocupado, con el nombre de quién atiende: sin FastAPI.

Cuáles son y a quién le tocan lo decide `turnos_dominio.asignacion`; acá solo se les pone el nombre y la hora del
negocio, para reservar y para mover.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from turnos_dominio.asignacion import Alternativa
from turnos_negocio import ZONA_HORARIA

from web_backend import consultas


@dataclass(frozen=True)
class AlternativaOfrecida:
    inicio: datetime
    fin: datetime
    profesional_id: uuid.UUID
    profesional: str


async def con_nombres(
    conn: Any, tenant_id: uuid.UUID, alternativas: Sequence[Alternativa]
) -> tuple[AlternativaOfrecida, ...]:
    if not alternativas:
        return ()
    ids = sorted({a.profesional_id for a in alternativas}, key=str)
    filas = await conn.fetch(consultas.SQL_NOMBRES_DE_PROFESIONALES, tenant_id, ids)
    nombres = {f["id"]: f["name"] for f in filas}
    return tuple(
        AlternativaOfrecida(
            a.inicio.astimezone(ZONA_HORARIA),
            a.fin.astimezone(ZONA_HORARIA),
            a.profesional_id,
            nombres[a.profesional_id],
        )
        for a in alternativas
    )
