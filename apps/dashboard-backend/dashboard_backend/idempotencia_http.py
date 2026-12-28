"""Adaptador HTTP de la idempotencia de las altas del panel: la cabecera `Idempotency-Key`.

Solo traduce: lee la cabecera (UUID, 422 `clave_idempotencia_invalida` si no lo es), convierte la repetición en una
`JSONResponse` con `Idempotent-Replayed: true` y los errores de dominio (`idempotencia.ErrorIdempotencia`) en su
respuesta. Las reglas, el SQL y la orquestación de la toma están en `idempotencia`, que no conoce FastAPI.
"""

import re
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from turnos_http import error_http, respuesta_error

from dashboard_backend import idempotencia
from dashboard_backend.idempotencia import ErrorIdempotencia, RespuestaGuardada

CABECERA = "Idempotency-Key"
CABECERA_REPETIDA = "Idempotent-Replayed"

# UUID en texto (8-4-4-4-12 hexadecimales). `[0-9a-fA-F]` y no `\d`: el motor de expresiones acepta otros dígitos.
_PATRON_CLAVE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def clave_de_la_cabecera(idempotency_key: Annotated[str | None, Header()] = None) -> str | None:
    """La clave de la cabecera en minúsculas, o `None` si no se mandó. Tiene que ser un UUID: 422 si no lo es."""
    if idempotency_key is None:
        return None
    if not _PATRON_CLAVE.fullmatch(idempotency_key):
        raise error_http(
            422, "clave_idempotencia_invalida", "La clave de idempotencia no es válida: tiene que ser un UUID."
        )
    return idempotency_key.lower()


ClaveIdempotencia = Annotated[str | None, Depends(clave_de_la_cabecera)]


def respuesta_repetida(previa: RespuestaGuardada) -> JSONResponse:
    return JSONResponse(status_code=previa.estado_http, content=previa.cuerpo, headers={CABECERA_REPETIDA: "true"})


def instalar(app: FastAPI) -> None:
    """Registra la traducción de los errores de dominio de la idempotencia."""

    @app.exception_handler(ErrorIdempotencia)
    async def _error_idempotencia(_request: Request, error: ErrorIdempotencia) -> JSONResponse:
        return respuesta_error(error.estado, error.codigo, error.texto, **error.extra)


async def ejecutar(
    tx: Any,
    clave: str | None,
    operacion: str,
    pedido: Any,
    accion: Callable[[], Awaitable[Any]],
    *,
    modelo: Any,
    estado_http: int,
) -> Any:
    """`idempotencia.ejecutar` sobre la transacción `tx` del endpoint: devuelve el alta, o la respuesta repetida."""
    resultado = await idempotencia.ejecutar(
        tx.conn, tx.sesion, clave, operacion, pedido, accion, modelo=modelo, estado_http=estado_http
    )
    return respuesta_repetida(resultado.repetida) if resultado.repetida is not None else resultado.valor
