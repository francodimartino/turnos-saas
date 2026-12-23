"""Esquema de los `params` de una fila del outbox (Pydantic). Se validan antes de armar o enviar nada.

Los escribe el propio sistema al encolar (`{booking_id, inicio}`, más `inicio_propuesto` en un cambio de horario; la
sincronización con Calendar lleva solo `booking_id`), pero la columna es un `jsonb` libre: una fila escrita a mano, por
una versión anterior o corrupta no puede romper al enviador ni gastarle reintentos.

Elección de `extra`: se IGNORAN los campos de más (quien encola puede sumar un campo sin romper a quien lee). Se
RECHAZAN los tipos incorrectos (un `booking_id` que no es un UUID, un `inicio` que no es una fecha con zona horaria) y
el `booking_id` ausente. El tope de tamaño es el del CHECK de la tabla (4000 caracteres). El error nombra los campos
con problema pero nunca trae sus valores: un `params` no debe llegar a un log ni a un reporte.
"""

import json
import uuid
from typing import Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, field_validator

MAX_CARACTERES_PARAMS = 4000
MAX_CAMPOS_REPORTADOS = 10


class ParametrosDeAvisoInvalidos(ValueError):
    """Los `params` no cumplen el esquema. `campos`: caminos de los campos con problema, sin sus valores."""

    def __init__(self, campos: list[str]) -> None:
        self.campos = campos
        super().__init__("params del aviso inválidos: " + ", ".join(campos))


class ParametrosAviso(BaseModel):
    model_config = ConfigDict(extra="ignore")

    booking_id: uuid.UUID
    inicio: AwareDatetime | None = None  # el del aviso; sin él se usa el del turno
    inicio_propuesto: AwareDatetime | None = None  # solo en los avisos de un cambio de horario
    # solo en el aviso agrupado de cancelación (formato compacto de `turnos_cancelados`)
    servicios: list[str] | None = Field(default=None, max_length=50)
    turnos: list[tuple[int, int]] | None = Field(default=None, max_length=50)

    @field_validator("turnos")
    @classmethod
    def _turnos_coherentes(
        cls, turnos: list[tuple[int, int]] | None, info: ValidationInfo
    ) -> list[tuple[int, int]] | None:
        if turnos is None:
            return None
        servicios = info.data.get("servicios")
        if not turnos or servicios is None or any(not 0 <= posicion < len(servicios) for _, posicion in turnos):
            raise ValueError("turnos incoherentes")
        return turnos


def validar_parametros_del_aviso(fila: Any) -> ParametrosAviso:
    """Los `params` de la fila (texto JSON o ya decodificados) tipados, o `ParametrosDeAvisoInvalidos`."""
    crudo = fila["params"]
    try:
        texto = crudo if isinstance(crudo, str) else json.dumps(crudo)
    except (TypeError, ValueError, RecursionError):
        raise ParametrosDeAvisoInvalidos(["params"]) from None
    if len(texto) > MAX_CARACTERES_PARAMS:
        raise ParametrosDeAvisoInvalidos(["params"])
    try:
        # estricto: ni un número ni un booleano se convierten en fecha o en UUID
        return ParametrosAviso.model_validate_json(texto, strict=True)
    except ValidationError as error:
        campos: list[str] = []
        for detalle in error.errors(include_input=False, include_url=False):
            camino = ".".join(str(parte) for parte in detalle["loc"]) or "params"
            if camino not in campos:
                campos.append(camino)
        raise ParametrosDeAvisoInvalidos(campos[:MAX_CAMPOS_REPORTADOS]) from None
