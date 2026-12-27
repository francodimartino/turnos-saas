"""Reautenticación de las acciones sobre la propia cuenta del panel (cambiar la contraseña o el email).

Quién tiene segundo factor lo usa; quien no, confirma con su contraseña actual:

  - Owner (o una sesión `aal2`): un código TOTP verificado hace poco (`Config.reautenticacion_totp_seg`, 300 por
    defecto). Sin él, 403 `reautenticacion_requerida`: la persona vuelve a verificar un código en
    `/auth/mfa/verificar` y repite la acción. La dependencia es `reautenticar`.
  - Staff sin segundo factor: su contraseña actual, que se comprueba contra Supabase Auth con el mismo tope de
    intentos FALLIDOS que el login (`Config.login_limites.por_email` en la ventana de `ventana_seg`); agotado, 429
    `demasiados_intentos`. La función es `confirmar_contrasena_actual`, que cada endpoint llama con la contraseña que
    recibió en su cuerpo.

Los dos helpers son los que reutiliza cualquier acción de la cuenta: nunca toman el usuario del cuerpo del pedido, sino
de la sesión viva.
"""

import asyncio
import logging
import math
import weakref
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from platform_auth import IdentidadJWT, SesionDashboard, extraer_bearer
from turnos_http import error_http
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.reautenticacion import (
    CODIGO_REAUTENTICACION_REQUERIDA,
    ReautenticacionRequerida,
    exigir_totp_reciente,
)
from turnos_supabase_proxy import CredencialesInvalidas

from dashboard_backend import eventos
from dashboard_backend.dependencias import identidad_actual, sesion_actual

_log = logging.getLogger("dashboard_backend.reautenticacion")

# Un candado por persona mientras haya un pedido en curso: sin él, varios pedidos en paralelo consultarían el tope antes
# de que el primero registre su fallo y todos llegarían a Supabase. Las entradas se van solas cuando nadie las usa.
_CANDADOS: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def _candado_de(clave: str) -> asyncio.Lock:
    candado = _CANDADOS.get(clave)
    if candado is None:
        candado = _CANDADOS[clave] = asyncio.Lock()
    return candado


def requiere_totp(sesion: SesionDashboard) -> bool:
    """Los owners (el segundo factor es obligatorio) y quien ya entró con él piden un código TOTP reciente."""
    return sesion.is_owner or sesion.aal == "aal2"


def exigir_totp_de_la_identidad(request: Request, identidad: IdentidadJWT, *, requiere: bool) -> None:
    """403 `reautenticacion_requerida` si `requiere` (owner o `aal2`) y el último código TOTP verificado del token no es
    reciente."""
    if not requiere:
        return
    config = request.app.state.config
    try:
        exigir_totp_reciente(identidad, ahora=config.reloj_sesion(), ventana_seg=config.reautenticacion_totp_seg)
    except ReautenticacionRequerida as e:
        ruta = getattr(request.scope.get("route"), "path", None)
        _log.warning("reautenticacion_requerida", extra={"ruta": ruta})
        raise error_http(403, CODIGO_REAUTENTICACION_REQUERIDA, str(e)) from None


async def reautenticar(request: Request, sesion: Annotated[SesionDashboard, Depends(sesion_actual)]) -> SesionDashboard:
    """Dependencia: la sesión viva, con un TOTP reciente si le corresponde; si no, 403 `reautenticacion_requerida`."""
    exigir_totp_de_la_identidad(request, sesion.identidad, requiere=requiere_totp(sesion))
    return sesion


async def totp_reciente(request: Request, identidad: Annotated[IdentidadJWT, Depends(identidad_actual)]) -> None:
    """Dependencia de las acciones de escalada (staff, permisos, owners, anonimizar): exige el TOTP reciente antes de
    abrir ninguna transacción. Se decide solo con los claims: no toma ninguna conexión.
    Quien no tiene segundo factor (staff sin MFA) no tiene código que dar y sigue como hasta ahora."""
    exigir_totp_de_la_identidad(request, identidad, requiere=identidad.is_owner or identidad.aal == "aal2")


def _demasiados_intentos(espera_seg: float) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "codigo": "demasiados_intentos",
            "mensaje": "Demasiados intentos. Esperá un rato antes de volver a probar.",
        },
        headers={"Retry-After": str(max(1, math.ceil(espera_seg)))},
    )


async def confirmar_contrasena_actual(request: Request, sesion: SesionDashboard, contrasena: str) -> None:
    """Comprueba que `contrasena` es la de quien tiene la sesión. Un error de dominio si no lo es:

      - 429 `demasiados_intentos` si agotó los intentos fallidos de la ventana (sin llamar a Supabase);
      - 400 `contrasena_actual_incorrecta` si no coincide (cuenta como intento fallido);
      - los errores de Supabase Auth (401 sesión vencida, 502 sin servicio) los traduce el manejador de la app.

    Cada rechazo deja su evento `cambio_credenciales`, sin la contraseña ni el email."""
    limitador = request.app.state.limite_cuenta
    clave = str(sesion.user_id)
    ip = eventos_sesion.ip_de(request, request.app.state.config.config_ip)
    cliente = request.app.state.auth.cliente
    acceso = extraer_bearer(request.headers.get("authorization"))
    # Consultar el tope, comprobar y registrar el fallo es una sola sección por persona: los pedidos en paralelo hacen
    # fila, así que a Supabase llegan como mucho tantos intentos como cupo quede.
    async with _candado_de(clave):
        bloqueo = limitador.consultar(clave)
        if not bloqueo.permitido:
            eventos.cambio_credenciales(sesion, eventos.MOTIVO_LIMITE_INTENTOS, ip=ip)
            raise _demasiados_intentos(bloqueo.espera_seg)
        email = await cliente.email_de_la_cuenta(acceso)
        try:
            await cliente.confirmar_contrasena(email, contrasena)
        except CredencialesInvalidas:
            limitador.intentar(clave)
            eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_INCORRECTA, ip=ip)
            raise error_http(400, "contrasena_actual_incorrecta", "La contraseña actual no es correcta.") from None
