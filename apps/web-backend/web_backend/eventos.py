"""Los eventos de seguridad del web-backend (ARCHITECTURE.md §6.3), sin FastAPI.

Cada función emite un evento del catálogo de `turnos_observabilidad` con los datos de este servicio: el negocio, quién
actuó (un seudónimo, nunca el email ni la IP) y qué se tocó. Los emite el lugar que conoce el resultado, una sola vez
por hecho:

  login_ok                   el canje del código en `POST /sesion` (actor: la ficha, la misma de los eventos que siguen)
  login_fallido              el canje fallido (actor: el email, seudonimizado: todavía no hay un identificador estable)
  login_ok / mfa_fallido     la reautenticación con un código nuevo, el paso previo a ver o borrar los datos (actor: la
                             ficha de la sesión)
  acceso_denegado            el 401 `sesion_invalida`, el 403 `requiere_codigo_reciente` (salvo al solo leer los
                             datos propios) y el 404 de un turno ajeno (los emite el manejador de errores de `app.py`;
                             actor: la ficha de la sesión, si la hay) y el 403 de `MiddlewareOrigen` y de la cabecera
                             secreta de Cloudflare (los emiten esos middlewares, antes de llegar a una ruta: recurso
                             `origen`, sin actor)
  borrado_datos              el borrado de los propios datos, hecho o fallido
  pedido_codigo              cada pedido de código de ingreso que llega, antes de verificar el captcha (alimenta la
                             alerta de pico de pedidos; actor: el email, seudonimizado)
  login_fallido              también el captcha rechazado al pedir el código (motivo `turnstile_invalido`)
  fallo_integracion          Turnstile, el email, la base: lo que no respondió

`cambio_permisos`, `baja_staff`, `acceso_admin_negocio` y `ejecucion_job` no ocurren en este servicio.
"""

import uuid
from typing import Any

from turnos_observabilidad import (
    ActorEvento,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    actor_de,
    emitir_evento_seguridad,
)

from web_backend.acceso import IP_DESCONOCIDA

RECURSO_SESION = "sesion"
RECURSO_CODIGO = "codigo"
RECURSO_REAUTENTICACION = "reautenticacion"
RECURSO_DATOS_PROPIOS = "datos_propios"
RECURSO_RESERVA = "reserva"

# Donde el pedido deja a la ficha de la sesión ya validada, para que el evento de un acceso denegado la nombre.
CLAVE_ACTOR_EN_SCOPE = "ficha_de_la_sesion"
# Un pedido que sondea si hay sesión (`GET /sesion`) no es un acceso denegado cuando no la hay.
CLAVE_SIN_EVENTO_DE_DENEGACION = "sin_evento_de_denegacion"


def _ip(ip: str | None) -> str | None:
    return None if ip is None or ip == IP_DESCONOCIDA else ip


def login_ok(tenant_id: uuid.UUID, ficha_id: uuid.UUID, ip: str | None, *, recurso: str = RECURSO_SESION) -> None:
    """El actor es la ficha (ya existe: el canje la crea o la encuentra), la misma de los eventos que siguen."""
    emitir_evento_seguridad(
        TipoEvento.LOGIN_OK,
        resultado=Resultado.OK,
        recurso=recurso,
        actor=ActorEvento(TipoIdentidad.FICHA_CLIENTE, ficha_id),
        tenant_id=tenant_id,
        ip=_ip(ip),
    )


def pedido_codigo(tenant_id: uuid.UUID, email: str, ip: str | None) -> None:
    emitir_evento_seguridad(
        TipoEvento.PEDIDO_CODIGO,
        resultado=Resultado.OK,
        recurso=RECURSO_CODIGO,
        actor=ActorEvento(TipoIdentidad.EMAIL, email),
        tenant_id=tenant_id,
        ip=_ip(ip),
    )


def login_fallido(tenant_id: uuid.UUID, email: str, ip: str | None, motivo: str) -> None:
    emitir_evento_seguridad(
        TipoEvento.LOGIN_FALLIDO,
        resultado=Resultado.FALLIDO,
        recurso=RECURSO_SESION,
        actor=ActorEvento(TipoIdentidad.EMAIL, email),
        tenant_id=tenant_id,
        ip=_ip(ip),
        motivo=motivo,
    )


def reautenticacion_fallida(tenant_id: uuid.UUID, ficha_id: uuid.UUID, ip: str | None, motivo: str) -> None:
    emitir_evento_seguridad(
        TipoEvento.MFA_FALLIDO,
        resultado=Resultado.FALLIDO,
        recurso=RECURSO_REAUTENTICACION,
        actor=actor_de(TipoIdentidad.FICHA_CLIENTE, ficha_id),
        tenant_id=tenant_id,
        ip=_ip(ip),
        motivo=motivo,
    )


def acceso_denegado(
    tenant_id: Any, *, recurso: str, motivo: str, ficha_id: Any = None, recurso_id: Any = None, ip: str | None = None
) -> None:
    emitir_evento_seguridad(
        TipoEvento.ACCESO_DENEGADO,
        resultado=Resultado.DENEGADO,
        recurso=recurso,
        recurso_id=recurso_id,
        actor=actor_de(TipoIdentidad.FICHA_CLIENTE, ficha_id),
        tenant_id=tenant_id,
        ip=_ip(ip),
        motivo=motivo,
    )


def borrado_datos(tenant_id: uuid.UUID, ficha_id: uuid.UUID, *, hecho: bool) -> None:
    emitir_evento_seguridad(
        TipoEvento.BORRADO_DATOS,
        resultado=Resultado.OK if hecho else Resultado.FALLIDO,
        recurso=RECURSO_DATOS_PROPIOS,
        actor=actor_de(TipoIdentidad.FICHA_CLIENTE, ficha_id),
        tenant_id=tenant_id,
        motivo=None if hecho else "borrado_no_disponible",
    )


def fallo_integracion(tenant_id: Any, integracion: str, motivo: str) -> None:
    """`integracion`: `turnstile`, `email` o `base_de_datos`."""
    emitir_evento_seguridad(
        TipoEvento.FALLO_INTEGRACION,
        resultado=Resultado.FALLIDO,
        recurso=integracion,
        tenant_id=tenant_id,
        motivo=motivo,
    )
