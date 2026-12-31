"""Eventos de seguridad de `/auth/*` y de los accesos denegados de los backends con sesión de panel (dashboard y admin).

Cada función emite un evento del catálogo de `turnos_observabilidad` (formato fijo, sin datos personales). Cada backend
fija la clave de los seudónimos al armar su app (`configurar_clave_eventos`).

El `actor_id` es siempre el seudónimo del **id de usuario de Supabase Auth** (el `sub` del token), el mismo que usan
los eventos propios de cada backend. Una única excepción: `login_fallido` por credenciales incorrectas (y los fallos
del proveedor ante un login) no tiene usuario todavía, así que el actor es el email normalizado que se intentó
(`TipoIdentidad.EMAIL`, seudonimizado, nunca en claro); sin email (el límite por IP, Turnstile) no hay actor. El
criterio completo está en `turnos_observabilidad.eventos_seguridad`.

  login_ok         el primer paso del ingreso (`motivo` es el siguiente paso), el segundo factor (recurso `mfa`) y
                   la aceptación de una invitación (recurso `invitacion`)
  login_fallido    credenciales incorrectas, cuenta sin acceso, límite de intentos, Turnstile inválido
  mfa_fallido      código de verificación incorrecto o límite de intentos del segundo factor
  sesion_refrescada / sesion_cerrada   el refresco y el logout: no son de ningún negocio
  acceso_denegado  el 401, el 403 y (si el backend lo pide) el 404 de un pedido con código de error propio
  fallo_integracion  Supabase Auth o Turnstile sin responder

Un pedido rechazado por la comprobación de origen o de la cabecera secreta de Cloudflare nunca llega a una ruta ni a un
manejador de errores: lo emiten esos middlewares (`turnos_seguridad_http.rechazos`: recurso `origen`, motivo corto, sin
actor y con la IP solo como seudónimo).
"""

import ipaddress
import re
import uuid
from typing import Any

from fastapi import Request
from platform_auth import IdentidadJWT
from turnos_observabilidad import (
    ActorEvento,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    actor_de,
    emitir_evento_seguridad,
)
from turnos_proteccion_login import ip_real
from turnos_proteccion_login.ip import IP_DESCONOCIDA

RECURSO_SESION = "sesion"
RECURSO_MFA = "mfa"
RECURSO_CUENTA = "cuenta"
RECURSO_INVITACION = "invitacion"
RECURSO_GENERICO = "recurso"

MOTIVO_404 = "recurso_ajeno_o_inexistente"
# Lo que una ruta deja en el scope cuando el rechazo ya tiene su propio evento (el 403 de un login sin acceso es un
# `login_fallido`): el manejador de errores no emite además un `acceso_denegado` del mismo hecho.
CLAVE_SIN_EVENTO_DE_DENEGACION = "sin_evento_de_denegacion"
_SEGMENTO = re.compile(r"[a-z][a-z0-9_]{0,39}")


def ip_de(request: Request, config_ip: Any) -> str | None:
    """La IP real del pedido si es una dirección válida; `None` si no se conoce (nunca rompe el pedido)."""
    try:
        ip = ip_real(request) if config_ip is None else ip_real(request, config_ip)
        if ip == IP_DESCONOCIDA:
            return None
        ipaddress.ip_address(ip.strip())
    except ValueError:
        return None
    return ip


def login_ok(
    identidad: IdentidadJWT, ip: str | None, *, recurso: str = RECURSO_SESION, motivo: str | None = None
) -> None:
    emitir_evento_seguridad(
        TipoEvento.LOGIN_OK,
        resultado=Resultado.OK,
        recurso=recurso,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, identidad.user_id),
        ip=ip,
        motivo=motivo,
    )


def _actor_de_login(identidad: IdentidadJWT | None, email: str | None) -> ActorEvento | None:
    if identidad is not None:
        return ActorEvento(TipoIdentidad.USUARIO_AUTH, identidad.user_id)
    return actor_de(TipoIdentidad.EMAIL, email)


def login_fallido(
    motivo: str, ip: str | None, *, email: str | None = None, identidad: IdentidadJWT | None = None
) -> None:
    """`identidad` si el token ya se verificó (cuenta sin acceso); si no, `email` (puede faltar: el límite por IP)."""
    emitir_evento_seguridad(
        TipoEvento.LOGIN_FALLIDO,
        resultado=Resultado.FALLIDO,
        recurso=RECURSO_SESION,
        actor=_actor_de_login(identidad, email),
        ip=ip,
        motivo=motivo,
    )


def _de_la_sesion(tipo: TipoEvento, identidad: IdentidadJWT, ip: str | None) -> None:
    emitir_evento_seguridad(
        tipo,
        resultado=Resultado.OK,
        recurso=RECURSO_SESION,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, identidad.user_id),
        ip=ip,
    )


def sesion_refrescada(identidad: IdentidadJWT, ip: str | None) -> None:
    _de_la_sesion(TipoEvento.SESION_REFRESCADA, identidad, ip)


def sesion_cerrada(identidad: IdentidadJWT, ip: str | None) -> None:
    _de_la_sesion(TipoEvento.SESION_CERRADA, identidad, ip)


def cambio_credenciales(
    user_id: Any, motivo: str, *, ok: bool = False, ip: str | None = None, tenant_id: Any = None
) -> None:
    """El cambio de contraseña (o de email) de quien actúa: `ok` si se hizo, fallido si se rechazó por `motivo`."""
    emitir_evento_seguridad(
        TipoEvento.CAMBIO_CREDENCIALES,
        resultado=Resultado.OK if ok else Resultado.FALLIDO,
        recurso=RECURSO_CUENTA,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, user_id),
        tenant_id=tenant_id,
        ip=ip,
        motivo=motivo,
    )


def mfa_fallido(motivo: str, ip: str | None, *, sesion: Any = None) -> None:
    """`sesion`: la sesión (algo con `user_id`, y `tenant_id` si el backend lo usa); `None` si aún no se la conoce."""
    emitir_evento_seguridad(
        TipoEvento.MFA_FALLIDO,
        resultado=Resultado.FALLIDO,
        recurso=RECURSO_MFA,
        actor=actor_de(TipoIdentidad.USUARIO_AUTH, getattr(sesion, "user_id", None)),
        tenant_id=getattr(sesion, "tenant_id", None),
        ip=ip,
        motivo=motivo,
    )


def fallo_integracion(integracion: str, motivo: str, tenant_id: Any = None) -> None:
    """`integracion`: `supabase_auth` o `turnstile`."""
    emitir_evento_seguridad(
        TipoEvento.FALLO_INTEGRACION,
        resultado=Resultado.FALLIDO,
        recurso=integracion,
        tenant_id=tenant_id,
        motivo=motivo,
    )


def _identidad_del_pedido(request: Request, verificador: Any) -> IdentidadJWT | None:
    """Quién es, si el pedido trae un token que verifica (el middleware de sesión pasa la cookie como `Bearer`)."""
    cabecera = request.headers.get("authorization") or ""
    esquema, _, token = cabecera.partition(" ")
    if esquema.lower() != "bearer" or not token.strip() or verificador is None:
        return None
    try:
        return verificador.verificar(token.strip())
    except Exception:  # noqa: BLE001 - token vencido, firma mala o JWKS caído: no hay actor, y el evento sale igual
        return None


def _recurso_de_la_ruta(request: Request) -> str:
    """El tipo de recurso: el primer tramo fijo de la ruta declarada (nunca lo que escribió quien hizo el pedido)."""
    ruta = getattr(request.scope.get("route"), "path", "") or ""
    for tramo in ruta.split("/"):
        if tramo and not tramo.startswith("{"):
            tramo = tramo.replace("-", "_").lower()
            return tramo if _SEGMENTO.fullmatch(tramo) else RECURSO_GENERICO
    return RECURSO_GENERICO


def _id_del_recurso(request: Request) -> uuid.UUID | None:
    """El primer parámetro del camino que es un uuid (`emitir_evento_seguridad` descartaría un id que no lo sea)."""
    for valor in request.path_params.values():
        try:
            return uuid.UUID(str(valor))
        except ValueError:
            continue
    return None


def acceso_denegado_de_pedido(request: Request, estado: int, detalle: Any, *, incluir_404: bool) -> None:
    """Emite `acceso_denegado` si el rechazo lo es: 401 y 403 con código de error propio y, con `incluir_404`, un 404
    con código (el recurso es de otro dueño o no existe: se responde igual). El actor sale del token; el negocio, del
    que se haya validado en vivo para este pedido (`request.state.negocio_activo`), nunca del header."""
    if not isinstance(detalle, dict) or not isinstance(detalle.get("codigo"), str):
        return
    if estado not in (401, 403) and not (incluir_404 and estado == 404):
        return
    if request.scope.get(CLAVE_SIN_EVENTO_DE_DENEGACION):
        return
    estado_app = request.app.state
    servicios = getattr(estado_app, "auth", None)
    identidad = _identidad_del_pedido(request, getattr(servicios, "verificador", None))
    recurso = RECURSO_SESION if estado == 401 else _recurso_de_la_ruta(request)
    motivo = MOTIVO_404 if estado == 404 else detalle["codigo"]
    emitir_evento_seguridad(
        TipoEvento.ACCESO_DENEGADO,
        resultado=Resultado.DENEGADO,
        recurso=recurso,
        recurso_id=_id_del_recurso(request) if estado != 401 else None,
        actor=None if identidad is None else ActorEvento(TipoIdentidad.USUARIO_AUTH, identidad.user_id),
        tenant_id=getattr(getattr(request, "state", None), "negocio_activo", None),
        ip=ip_de(request, getattr(servicios, "config_ip", None)),
        motivo=motivo,
    )
