"""Lo común de las rutas que exigen la sesión del acceso por código (ARCHITECTURE.md §2.12).

  sin_sesion          el 401 `sesion_invalida`, que además borra la cookie de este negocio
  sesion_de_la_cookie la sesión vigente de la cookie de este negocio, o ese 401
  leer_cuerpo         el cuerpo JSON validado contra un modelo, recién después de saber quién es la persona

La sesión se comprueba antes que el cuerpo: un pedido sin sesión es 401 aunque su cuerpo sea inválido, y no recibe
ninguna pista sobre lo que la ruta espera.
"""

from typing import Any, TypeVar

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from turnos_http import error_http

from web_backend import acceso, cookie_sesion
from web_backend.negocio import SlugResuelto

Modelo = TypeVar("Modelo", bound=BaseModel)


def sin_sesion(resuelto: SlugResuelto) -> HTTPException:
    error = error_http(401, "sesion_invalida", "La sesión no es válida o venció. Ingresá de nuevo.")
    error.headers = {"Set-Cookie": cookie_sesion.encabezado_de_borrado(resuelto.tenant_id)}
    return error


async def sesion_de_la_cookie(conn: Any, request: Request, resuelto: SlugResuelto) -> acceso.SesionVigente:
    token = request.cookies.get(cookie_sesion.nombre(resuelto.tenant_id))
    sesion = await acceso.sesion_vigente(conn, resuelto.tenant_id, token)
    if sesion is None:
        raise sin_sesion(resuelto)
    return sesion


async def leer_cuerpo(request: Request, modelo: type[Modelo]) -> Modelo:
    """El cuerpo del pedido como `modelo`. Si no es JSON o no cumple, 422 `parametros_invalidos` con los nombres de los
    campos (el mismo formato de toda validación de la app), sin repetir lo recibido."""
    try:
        return modelo.model_validate_json(await request.body())
    except ValidationError as error:
        raise RequestValidationError(error.errors(include_input=False, include_context=False)) from None
