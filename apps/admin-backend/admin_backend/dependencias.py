"""Dependencias de FastAPI sobre `platform_auth.dependencia_admin` (ARCHITECTURE.md §3.1.5, §3.6).

El gate de todo el panel: JWT válido + claim `is_platform_admin` + `aal2` + confirmación EN VIVO contra
`platform_admins` (quitar a un admin corta su sesión de inmediato). El claim solo habilita; el acceso a los datos
lo da el rol Postgres `platform_admin` del pool.

  - `deps.sesion`             exige `aal2`.
  - `deps.sesion_enrollment`  igual, pero acepta `aal1` (solo para enrolar el segundo factor, §3.6).
  - `totp_reciente`           además de la sesión, un código TOTP verificado dentro de la ventana configurada
                              (`turnos_sesion/reautenticacion.py`): 403 `reautenticacion_requerida` si no. Lo llevan las
                              acciones críticas.

La verificación y el enrolamiento del segundo factor (`deps.sesion_enrollment`) no pasan por el guardia global, así que
cuentan acá para el tope de pedidos de la sesión (`tope_pedidos`), con el token ya verificado y antes de tocar la base.

Los logs de un request autenticado llevan `actor_type=platform_admin` (sin `tenant_id`: no hay uno único).
"""

import logging
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

from fastapi import Depends, Request
from platform_auth import (
    ErrorAuth,
    IdentidadJWT,
    SesionAdmin,
    VerificadorJWT,
    dependencia_admin,
    extraer_bearer,
)
from turnos_http import error_http, http_desde_error_auth
from turnos_sesion import DependenciasSesion, sesion_de_app
from turnos_sesion import dependencias_de as _dependencias_de
from turnos_sesion.reautenticacion import ReautenticacionRequerida, exigir_totp_reciente

ACTOR_TYPE = "platform_admin"
_log = logging.getLogger("admin_backend")


def _enrolamiento_con_tope(
    verificador: VerificadorJWT, obtener_pool: Callable[[], Any], contar_sesion: Callable[[IdentidadJWT], None]
) -> Callable[..., Any]:
    """La dependencia de `/auth/mfa/*`, que primero cuenta el pedido si el token es el de un administrador.

    Solo cuenta lo verificado: con un token inválido o ajeno no hay cupo que gastar y responde la dependencia."""
    de_enrolamiento = dependencia_admin(verificador, obtener_pool, enrollment=True)

    async def _dependencia(request: Request) -> SesionAdmin:
        try:
            identidad = verificador.verificar(extraer_bearer(request.headers.get("authorization")))
        except ErrorAuth as e:
            raise http_desde_error_auth(e) from None
        if identidad.is_platform_admin:
            contar_sesion(identidad)
        return await de_enrolamiento(request)

    return _dependencia


class DependenciasAdmin(DependenciasSesion):
    def __init__(
        self,
        verificador: VerificadorJWT,
        obtener_pool: Callable[[], Any],
        contar_sesion: Callable[[IdentidadJWT], None],
    ):
        super().__init__(
            dependencia_admin(verificador, obtener_pool),
            _enrolamiento_con_tope(verificador, obtener_pool, contar_sesion),
            actor_type=ACTOR_TYPE,
        )


# --- Dependencias de módulo -----------------------------------------------------------------------------------
# Las toman los routers de módulo (`router = APIRouter()` a nivel de módulo): en vez de recibir `deps` y los pools por
# parámetro desde una fábrica, resuelven en cada request lo que `crear_app` dejó en `app.state` (`dependencias`,
# `obtener_pool`, `obtener_pool_readonly`, `cliente_auth_admin`). Una prueba puede reemplazar ese estado o cada una de
# estas funciones en `app.dependency_overrides`.


def dependencias_de(request: Request) -> DependenciasAdmin:
    return _dependencias_de(request)


async def sesion_admin(request: Request) -> AsyncIterator[SesionAdmin]:
    """Equivalente de `deps.sesion`: platform admin con `aal2` confirmado en vivo."""
    async for s in sesion_de_app(request):
        yield s


async def totp_reciente(request: Request, admin: Annotated[SesionAdmin, Depends(sesion_admin)]) -> None:
    """Exige un código TOTP verificado dentro de la ventana de `Config.reautenticacion_totp_seg`; si no, 403."""
    config = request.app.state.config
    try:
        exigir_totp_reciente(admin.identidad, ahora=config.reloj_sesion(), ventana_seg=config.reautenticacion_totp_seg)
    except ReautenticacionRequerida as e:
        ruta = getattr(request.scope.get("route"), "path", None)
        _log.warning("reautenticacion_requerida", extra={"admin_id": str(admin.user_id), "ruta": ruta})
        raise error_http(403, "reautenticacion_requerida", str(e)) from None


def pool_admin(request: Request) -> Callable[[], Any]:
    """Getter del pool de `platform_admin` (el pool se obtiene recién al usarlo, ya autenticado)."""
    return request.app.state.obtener_pool


def pool_readonly(request: Request) -> Callable[[], Any]:
    """Getter del pool de `platform_admin_readonly` (solo impersonación)."""
    return request.app.state.obtener_pool_readonly


def cliente_auth_admin_de(request: Request) -> Any:
    return request.app.state.cliente_auth_admin
