"""Denegar por defecto: una ruta nueva sin autenticación declarada responde 401 a quien no tiene sesión.

Cada backend se arma con `FastAPI(dependencies=[Depends(guardia)])`. FastAPI aplica las dependencias de la app a toda
ruta, también a las que se agregan después de armarla, así que olvidarse de pedir sesión en un endpoint nuevo no lo deja
abierto: el guardia lo frena antes de que corra el endpoint.

Tres clases de ruta:

  - **Públicas** (`publicas`): lista explícita y cerrada de `(MÉTODO, plantilla de ruta)`. Pasan sin sesión.
  - **Con autenticación propia** (`con_autenticacion_propia`): el endpoint verifica por su cuenta una credencial que no
    es la sesión común (el refresh token, el secreto de un webhook, el segundo factor de quien aún no lo tiene). También
    pasan el guardia y su prueba exige que un anónimo igual reciba 401 o 403.
  - **Todas las demás**: el guardia corre `autenticar(request)` (lo que cada servicio define como "tener sesión", sin
    tocar la base) y, si falla, responde 401. Sin `autenticar`, esas rutas responden siempre 401.

El guardia solo exige una sesión mínima: la autorización fina (permiso, owner, negocio) sigue siendo de la dependencia
que declara cada endpoint.
"""

import inspect
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.routing import APIRoute

from .errores import error_http

ClaveDeRuta = tuple[str, str]
Autenticar = Callable[[Request], Awaitable[Any] | Any]

CODIGO_NO_AUTENTICADO = "no_autenticado"
MENSAJE_NO_AUTENTICADO = "Necesitás iniciar sesión."


def clave_de_ruta(metodo: str, plantilla: str) -> ClaveDeRuta:
    return (metodo.upper(), plantilla)


def claves_de_rutas(app: FastAPI) -> set[ClaveDeRuta]:
    """Todas las `(MÉTODO, plantilla)` publicadas por la app.

    Se leen del esquema OpenAPI armado en proceso (los backends no lo sirven) porque los routers incluidos no siempre
    quedan como `APIRoute` en `app.routes`; las rutas que tienen su propio `APIRoute` se suman por si alguna se excluyó
    del esquema.
    """
    claves: set[ClaveDeRuta] = set()
    for plantilla, operaciones in app.openapi()["paths"].items():
        claves.update(clave_de_ruta(metodo, plantilla) for metodo in operaciones)
    for ruta in app.routes:
        if isinstance(ruta, APIRoute):
            claves.update(clave_de_ruta(metodo, ruta.path) for metodo in ruta.methods or ())
    return claves


def sin_sesion(codigo: str = CODIGO_NO_AUTENTICADO, mensaje: str = MENSAJE_NO_AUTENTICADO):
    """El 401 del guardia, con el esquema `Bearer` anunciado."""
    error = error_http(401, codigo, mensaje)
    error.headers = {"WWW-Authenticate": "Bearer"}
    return error


def crear_guardia(
    *,
    publicas: Iterable[ClaveDeRuta],
    con_autenticacion_propia: Iterable[ClaveDeRuta] = (),
    autenticar: Autenticar | None = None,
) -> Callable[[Request], Awaitable[None]]:
    """La dependencia global de la app (ver el docstring del módulo)."""
    exentas = frozenset(clave_de_ruta(*c) for c in (*publicas, *con_autenticacion_propia))

    async def guardia(request: Request) -> None:
        ruta = request.scope.get("route")
        plantilla = getattr(ruta, "path", None)
        if plantilla is None:
            # Sin ruta resuelta no hay forma de saber si es pública: se deniega.
            raise sin_sesion()
        if (request.method.upper(), plantilla) in exentas:
            return
        if autenticar is None:
            raise sin_sesion()
        resultado = autenticar(request)
        if inspect.isawaitable(resultado):
            await resultado

    return guardia
