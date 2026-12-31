"""Las respuestas de error del servicio, declaradas para el contrato OpenAPI, sin FastAPI.

Toda respuesta de error tiene la misma forma, la de `turnos_http`: `{"detail": {"codigo", "mensaje"}}`. El `codigo` es
estable y lo usa la web; el `mensaje` es texto para la persona. Cuatro respuestas llevan además un dato propio, y cada
una tiene su modelo, que extiende la forma común sin cambiarla (el `codigo` va fijo, para que quien lee el contrato
distinga el caso):

  parametros_invalidos  `campos`: los nombres de los parámetros con problema (422)
  fuera_de_plazo        `horas_plazo`: el plazo del negocio para cambiar un turno (409)
  slug_redirigido       `slug_vigente`: la dirección actual del negocio (301, con el encabezado `Location`)
  horario_ocupado       `alternativas` y `de_otros_profesionales`: al reservar o mover, hasta tres horarios libres (409)

`errores` arma el `responses=` de cada ruta: los errores que cualquier pedido puede recibir (el negocio no existe, un
parámetro fuera de tope, una URL o un cuerpo demasiado grandes, demasiados pedidos a la vez desde la red, la base
ocupada) más los propios de esa ruta; las que escriben, además, el origen ajeno y el cuerpo que no llega.
"""

from typing import Any, Literal

from pydantic import BaseModel

from web_backend.respuestas_reservas import AlternativaOut


class DetalleErrorOut(BaseModel):
    codigo: str
    mensaje: str


class ErrorOut(BaseModel):
    detail: DetalleErrorOut


class DetalleParametrosOut(DetalleErrorOut):
    codigo: Literal["parametros_invalidos"]
    campos: list[str]


class ErrorParametrosOut(BaseModel):
    detail: DetalleParametrosOut


class DetalleFueraDePlazoOut(DetalleErrorOut):
    codigo: Literal["fuera_de_plazo"]
    horas_plazo: int


class ErrorFueraDePlazoOut(BaseModel):
    detail: DetalleFueraDePlazoOut


class DetalleHorarioOcupadoOut(DetalleErrorOut):
    codigo: Literal["horario_ocupado"]
    alternativas: list[AlternativaOut]
    # Verdadero: el profesional elegido no tiene ningún horario libre y las alternativas son de otros.
    de_otros_profesionales: bool


class ErrorHorarioOcupadoOut(BaseModel):
    detail: DetalleHorarioOcupadoOut


def datos_de_horario_ocupado(alternativas) -> dict[str, Any]:
    """El dato propio del 409 `horario_ocupado`, listo para el cuerpo (`Ofrecidas` -> JSON)."""
    return {
        "alternativas": [
            AlternativaOut(
                inicio=a.inicio, fin=a.fin, profesional_id=a.profesional_id, profesional=a.profesional
            ).model_dump(mode="json")
            for a in alternativas.horarios
        ],
        "de_otros_profesionales": alternativas.de_otros,
    }


class DetalleRedirigidoOut(DetalleErrorOut):
    codigo: Literal["slug_redirigido"]
    slug_vigente: str


class ErrorRedirigidoOut(BaseModel):
    detail: DetalleRedirigidoOut


_ESPERA = {
    "Retry-After": {
        "description": "Segundos que hay que esperar antes de reintentar.",
        "schema": {"type": "integer"},
    }
}
COOKIE_DE_SESION = {
    "Set-Cookie": {
        "description": "La cookie de sesión de este negocio (`HttpOnly`): el token nunca viaja en el cuerpo.",
        "schema": {"type": "string"},
    }
}
COOKIE_BORRADA = {
    "Set-Cookie": {"description": "Borra la cookie de sesión de este negocio.", "schema": {"type": "string"}}
}
UBICACION = {"Location": {"description": "El mismo pedido hecho a la dirección vigente.", "schema": {"type": "string"}}}

_DESCRIPCIONES = {
    301: "El negocio cambió su dirección: el cuerpo trae la vigente.",
    400: "El captcha no es válido.",
    401: "No hay una sesión vigente de este negocio (`sesion_invalida`, que borra la cookie) o el código no sirve.",
    403: "El origen del pedido no es el de la web, o hace falta verificar un código reciente.",
    404: "El negocio, el turno o el recurso pedido no existe o no es de esta persona.",
    408: "El cuerpo no terminó de llegar dentro del plazo (`pedido_incompleto`).",
    409: "El pedido choca con el estado actual (horario ocupado, turno que ya no se puede cambiar, fuera de plazo...).",
    413: "El cuerpo supera el tope, o la ruta no admite cuerpo.",
    414: "La dirección del pedido supera el largo permitido.",
    422: "Un parámetro o el cuerpo no es válido; el cuerpo trae los nombres de los campos, nunca lo recibido.",
    429: "Demasiados pedidos o intentos: esperar lo que indica `Retry-After`.",
    500: "Error interno, sin detalles.",
    503: "El servicio, la base o un proveedor externo no están disponibles; reintentar en unos segundos.",
}

ESTADOS_COMUNES = (404, 413, 414, 422, 429, 500, 503)


def errores(
    *propios: int,
    escribe: bool = False,
    cambio_de_turno: bool = False,
    borra_cookie_en_401: bool = True,
    sin_404: bool = False,
    horario_ocupado: bool = False,
) -> dict[int | str, dict[str, Any]]:
    """El `responses=` de una ruta: los errores comunes, los `propios` y, si `escribe`, el de origen ajeno (403).

    `cambio_de_turno` agrega al 409 la forma del fuera de plazo (con las horas del plazo del negocio).
    `horario_ocupado` agrega al 409 la forma con los horarios alternativos.
    `borra_cookie_en_401` declara el `Set-Cookie` del 401 `sesion_invalida`; una ruta cuyo 401 no es ese (el código
    equivocado al ingresar) no lo declara. `sin_404` quita el 404 de una ruta que responde igual exista o no el negocio.
    """
    estados = {*ESTADOS_COMUNES, *propios}
    if sin_404:
        estados.discard(404)
    if escribe:
        estados.update((403, 408))
    resultado: dict[int | str, dict[str, Any]] = {}
    for estado in sorted(estados):
        modelo: Any = ErrorOut
        if estado == 422:
            modelo = ErrorOut | ErrorParametrosOut
        elif estado == 409:
            if cambio_de_turno:
                modelo = modelo | ErrorFueraDePlazoOut
            if horario_ocupado:
                modelo = modelo | ErrorHorarioOcupadoOut
        elif estado == 301:
            modelo = ErrorRedirigidoOut
        respuesta: dict[str, Any] = {"model": modelo, "description": _DESCRIPCIONES[estado]}
        if estado in (429, 503):
            respuesta["headers"] = _ESPERA
        elif estado == 401 and borra_cookie_en_401:
            respuesta["headers"] = COOKIE_BORRADA
        elif estado == 301:
            respuesta["headers"] = UBICACION
        resultado[estado] = respuesta
    return resultado
