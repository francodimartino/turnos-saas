"""Cookie de la sesión de un negocio: `HttpOnly`, `Secure`, `SameSite=Strict`, 30 días.

Una cookie por negocio (el nombre lleva el id del negocio): una persona que reserva en dos negocios no pierde la sesión
de uno al entrar al otro, y el token de un negocio no se prueba en otro. El token nunca va en el cuerpo de una
respuesta. `Path=/` sin `Domain`: la cookie es solo de este servicio. `SameSite=Strict` alcanza porque la web y la
API son del mismo sitio (`agendemos.ar` y `reservas-api.agendemos.ar`).
"""

import uuid

from starlette.responses import Response

PREFIJO = "web_sesion_"
_OPCIONES = {"path": "/", "httponly": True, "secure": True, "samesite": "strict"}


def nombre(tenant_id: uuid.UUID) -> str:
    return f"{PREFIJO}{tenant_id.hex}"


def poner(respuesta: Response, tenant_id: uuid.UUID, token: str, duracion_seg: int) -> None:
    respuesta.set_cookie(nombre(tenant_id), token, max_age=duracion_seg, **_OPCIONES)  # type: ignore[arg-type]


def borrar(respuesta: Response, tenant_id: uuid.UUID) -> None:
    respuesta.delete_cookie(nombre(tenant_id), **_OPCIONES)  # type: ignore[arg-type]


def encabezado_de_borrado(tenant_id: uuid.UUID) -> str:
    """El `Set-Cookie` que borra la cookie, para las respuestas de error (una `HTTPException` solo lleva headers)."""
    vacia = Response()
    borrar(vacia, tenant_id)
    return vacia.headers["set-cookie"]
