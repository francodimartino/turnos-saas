"""El error de validación de los backends: un 422 con la forma de error de dominio y nada de lo recibido.

FastAPI responde un 422 que lista, por cada problema, `loc`, `type`, `msg` y (según la versión) el valor recibido y
su contexto. Acá el 422 es siempre `{"detail": {"codigo": "parametros_invalidos", "mensaje": ...}}`: código estable y
mensaje fijo, sin nombres de campos internos ni el valor que mandó la persona (una contraseña, por ejemplo).
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from .errores import respuesta_error

CODIGO_PARAMETROS_INVALIDOS = "parametros_invalidos"
MENSAJE_PARAMETROS_INVALIDOS = "Los parámetros del pedido no son válidos."
DESCRIPCION_422 = "Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido."

_PLANTILLA_REF = "#/components/schemas/{model}"
_ESQUEMAS_DE_FASTAPI = ("HTTPValidationError", "ValidationError")


class DetalleErrorOut(BaseModel):
    codigo: str
    mensaje: str


class ErrorOut(BaseModel):
    detail: DetalleErrorOut


def respuesta_parametros_invalidos() -> JSONResponse:
    """422 `parametros_invalidos` con el mensaje fijo."""
    return respuesta_error(422, CODIGO_PARAMETROS_INVALIDOS, MENSAJE_PARAMETROS_INVALIDOS)


def es_cuerpo_ilegible(error: StarletteHTTPException) -> bool:
    """El 400 de FastAPI cuando el cuerpo no se puede leer (bytes que no son UTF-8): detalle de texto, sin código."""
    return error.status_code == 400 and not isinstance(error.detail, dict)


def _referencias(valor: Any, nombre: str) -> bool:
    """Si en algún lugar del documento hay un `$ref` al esquema `nombre`."""
    destino = _PLANTILLA_REF.format(model=nombre)
    if isinstance(valor, dict):
        return valor.get("$ref") == destino or any(_referencias(v, nombre) for v in valor.values())
    if isinstance(valor, list):
        return any(_referencias(v, nombre) for v in valor)
    return False


def _con_error_de_dominio(esquema: dict[str, Any]) -> dict[str, Any]:
    """Cambia el 422 de FastAPI (`HTTPValidationError`) por el error de dominio en cada operación."""
    for ruta in esquema.get("paths", {}).values():
        for operacion in ruta.values():
            if not isinstance(operacion, dict):
                continue
            respuesta = operacion.get("responses", {}).get("422")
            if respuesta and _referencias(respuesta, "HTTPValidationError"):
                operacion["responses"]["422"] = {
                    "description": DESCRIPCION_422,
                    "content": {"application/json": {"schema": {"$ref": _PLANTILLA_REF.format(model="ErrorOut")}}},
                }
    componentes = esquema.setdefault("components", {}).setdefault("schemas", {})
    for nombre in _ESQUEMAS_DE_FASTAPI:
        componentes.pop(nombre, None)
    if _referencias(esquema, "ErrorOut"):
        propio = ErrorOut.model_json_schema(ref_template=_PLANTILLA_REF)
        componentes.update(propio.pop("$defs", {}))
        componentes["ErrorOut"] = propio
    return esquema


def instalar_validacion(app: FastAPI) -> None:
    """Todo 422 de validación sale como error de dominio, y el contrato OpenAPI lo declara así."""

    @app.exception_handler(RequestValidationError)
    async def _validacion(_request: Request, _error: RequestValidationError) -> JSONResponse:
        # No se mira el contenido del error ni se registra: lo recibido puede ser un secreto.
        return respuesta_parametros_invalidos()

    generar = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            _con_error_de_dominio(generar())
        return app.openapi_schema or {}

    app.openapi = openapi  # type: ignore[method-assign]
