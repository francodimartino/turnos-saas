"""Cookie de la sesión de un negocio: `HttpOnly`, `Secure`, `SameSite=Strict`, 30 días.

Una cookie por negocio: una persona que reserva en dos negocios no pierde la sesión de uno al entrar al otro. El nombre
lleva un identificador opaco derivado del negocio (un hash, no el id ni el slug), así que mirar los encabezados no
revela de qué negocio es. Lo que ata la sesión al negocio no es el nombre sino el servidor: busca el token en el
negocio del pedido, y el de otro negocio no existe ahí (401). Las cookies con el nombre anterior
(`web_sesion_<id del negocio>`) ya no se leen: esas sesiones quedan sin efecto y la persona entra de nuevo con un
código; vencen solas a los 30 días. El token nunca va en el cuerpo de una
respuesta. `Path=/` sin `Domain`: la cookie es solo de este servicio. `SameSite=Strict` alcanza porque la web y la
API son del mismo sitio (`agendemos.ar` y `reservas-api.agendemos.ar`).
"""

import hashlib
import uuid

from starlette.responses import Response

PREFIJO = "web_sesion_"
_LARGO_HUELLA = 16
_OPCIONES = {"path": "/", "httponly": True, "secure": True, "samesite": "strict"}


def nombre(tenant_id: uuid.UUID) -> str:
    huella = hashlib.sha256(f"{PREFIJO}{tenant_id.hex}".encode()).hexdigest()[:_LARGO_HUELLA]
    return f"{PREFIJO}{huella}"


def poner(respuesta: Response, tenant_id: uuid.UUID, token: str, duracion_seg: int) -> None:
    respuesta.set_cookie(nombre(tenant_id), token, max_age=duracion_seg, **_OPCIONES)  # type: ignore[arg-type]


def borrar(respuesta: Response, tenant_id: uuid.UUID) -> None:
    respuesta.delete_cookie(nombre(tenant_id), **_OPCIONES)  # type: ignore[arg-type]


def encabezado_de_borrado(tenant_id: uuid.UUID) -> str:
    """El `Set-Cookie` que borra la cookie, para las respuestas de error (una `HTTPException` solo lleva headers)."""
    vacia = Response()
    borrar(vacia, tenant_id)
    return vacia.headers["set-cookie"]
