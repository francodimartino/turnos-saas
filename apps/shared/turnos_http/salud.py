"""Cuerpo de `GET /health` común a los cinco servicios: el estado y el commit que corre, y nada más.

El commit sale de `RENDER_GIT_COMMIT`, la variable que Render inyecta en cada servicio con el SHA del deploy
(https://render.com/docs/environment-variables, "Render-provided variables"). Si falta o no parece un SHA de git
(40 caracteres hexadecimales, o 64 en repos con SHA-256), se informa `desconocido`: así un valor mal puesto nunca
se refleja en una respuesta pública.
"""

import os
import re
from collections.abc import Mapping

from pydantic import BaseModel

VARIABLE_COMMIT = "RENDER_GIT_COMMIT"
COMMIT_DESCONOCIDO = "desconocido"
# ASCII explícito: sin él, `[0-9a-f]` es igual de estricto, pero así queda dicho que no vale ningún dígito Unicode.
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}", re.ASCII)


class SaludOut(BaseModel):
    """`/health`: `estado` es `ok` (200) o `no_disponible` (503); `commit`, el SHA desplegado o `desconocido`."""

    estado: str
    commit: str


def commit_desplegado(entorno: Mapping[str, str] | None = None) -> str:
    """SHA del commit que corre, o `desconocido` si la plataforma no lo inyectó o el valor no es un SHA."""
    valor = (entorno if entorno is not None else os.environ).get(VARIABLE_COMMIT, "").strip().lower()
    return valor if _SHA.fullmatch(valor) else COMMIT_DESCONOCIDO


def cuerpo_salud(estado: str) -> dict[str, str]:
    """Cuerpo de `/health` con el estado dado y el commit desplegado: ningún otro dato."""
    return {"estado": estado, "commit": commit_desplegado()}
