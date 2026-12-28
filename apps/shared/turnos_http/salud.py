"""Cuerpo de `GET /health` común a los cinco servicios: el estado y el commit que corre, y nada más.

El commit sale de `RENDER_GIT_COMMIT`, la variable que Render inyecta en cada servicio con el SHA del deploy
(https://render.com/docs/environment-variables, "Render-provided variables"). Si falta o no parece un SHA de git
(40 caracteres hexadecimales, o 64 en repos con SHA-256), se informa `desconocido`: así un valor mal puesto nunca
se refleja en una respuesta pública.
"""

import asyncio
import os
import re
import time
from collections.abc import Awaitable, Callable, Mapping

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


VIGENCIA_SONDEO_SEG = 5.0


class SondeoCacheado:
    """Resultado del sondeo de la base de `/health`, compartido entre los pedidos de unos segundos.

    `/health` es público (la plataforma lo consulta directo), así que cada pedido no puede costar una conexión: con
    cientos de sondeos concurrentes el pool se agotaría y las reservas reales recibirían 503. Acá un solo sondeo real
    corre a la vez; los demás pedidos esperan ese mismo resultado, y mientras sea reciente (`vigencia_seg`) se
    reutiliza, tanto si fue sano como si falló: así un flood cuesta una consulta por ventana y la base caída no se
    golpea. Un sondeo cancelado no deja resultado guardado.
    """

    def __init__(self, vigencia_seg: float | None = None, reloj: Callable[[], float] = time.monotonic) -> None:
        vigencia = VIGENCIA_SONDEO_SEG if vigencia_seg is None else vigencia_seg
        if vigencia < 0:
            raise ValueError("la vigencia del sondeo no puede ser negativa")
        self._vigencia = vigencia
        self._reloj = reloj
        self._cerrojo = asyncio.Lock()
        self._vence = 0.0
        self._falla: Exception | None = None

    def _vigente(self) -> bool:
        return self._vigencia > 0 and self._reloj() < self._vence

    def _resultado(self) -> None:
        if self._falla is not None:
            raise self._falla

    async def ejecutar(self, sondeo: Callable[[], Awaitable[None]]) -> None:
        """Corre `sondeo` (o reutiliza su último resultado reciente). Si el sondeo falló, levanta su misma excepción."""
        if self._vigente():
            self._resultado()
            return
        async with self._cerrojo:
            if self._vigente():  # el sondeo que esperábamos ya dejó su resultado
                self._resultado()
                return
            try:
                await sondeo()
            except Exception as error:
                self._guardar(error)
                raise
            self._guardar(None)

    def _guardar(self, falla: Exception | None) -> None:
        self._falla = falla
        self._vence = self._reloj() + self._vigencia
