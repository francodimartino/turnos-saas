"""Los horarios cercanos que se ofrecen cuando el elegido está ocupado, con el nombre de quién atiende: sin FastAPI.

Cuáles son y a quién le tocan lo decide `turnos_dominio.asignacion`; acá solo se les pone el nombre y la hora del
negocio, para reservar y para mover.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from turnos_dominio.asignacion import Alternativas
from turnos_negocio import ZONA_HORARIA

from web_backend import consultas


@dataclass(frozen=True)
class AlternativaOfrecida:
    inicio: datetime
    fin: datetime
    profesional_id: uuid.UUID
    profesional: str


@dataclass(frozen=True)
class Ofrecidas:
    """Lo que lleva el 409: los horarios y si son de otro profesional que el elegido (`Alternativas.de_otros`)."""

    horarios: tuple[AlternativaOfrecida, ...] = ()
    de_otros: bool = False


async def con_nombres(conn: Any, tenant_id: uuid.UUID, encontradas: Alternativas) -> Ofrecidas:
    alternativas = encontradas.horarios
    if not alternativas:
        return Ofrecidas()
    ids = sorted({a.profesional_id for a in alternativas}, key=str)
    filas = await conn.fetch(consultas.SQL_NOMBRES_DE_PROFESIONALES, tenant_id, ids)
    nombres = {f["id"]: f["name"] for f in filas}
    horarios = tuple(
        AlternativaOfrecida(
            a.inicio.astimezone(ZONA_HORARIA),
            a.fin.astimezone(ZONA_HORARIA),
            a.profesional_id,
            nombres[a.profesional_id],
        )
        for a in alternativas
    )
    return Ofrecidas(horarios, encontradas.de_otros)
