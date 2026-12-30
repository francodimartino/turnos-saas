"""Reautenticación de las acciones sensibles del panel: sobre la propia cuenta (cambiar la contraseña o el email) y las
de escalada o irreversibles (invitar, permisos, owners, anonimizar un cliente).

Quien tiene un segundo factor verificado lo usa; quien no tiene ninguno, confirma con su contraseña actual. Una sesión
`aal1` no prueba que no haya factor (alguien con factor puede tener cookies `aal1` antes de dar el código, por ejemplo
un ex owner degradado a staff): en esa rama se consultan los factores verificados.

  - Owner (o una sesión `aal2`): un código TOTP verificado hace poco (`Config.reautenticacion_totp_seg`, 300 por
    defecto). Sin él, 403 `reautenticacion_requerida`: la persona vuelve a verificar un código en
    `/auth/mfa/verificar` y repite la acción. La dependencia es `reautenticar`.
  - Staff `aal1` con un factor TOTP verificado: igual que el anterior, 403 `reautenticacion_requerida` aunque mande la
    contraseña correcta (verifica un código y reintenta). Si no se puede consultar los factores, se rechaza igual.
  - Staff `aal1` sin ningún factor verificado: su contraseña actual, que se comprueba contra Supabase Auth con el
    mismo tope de intentos FALLIDOS que el login (`Config.login_limites.por_email` en la ventana de `ventana_seg`);
    agotado, 429 `demasiados_intentos`. La función es `confirmar_contrasena_actual`, que cada endpoint llama con la
    contraseña que recibió en su cuerpo.

Los dos helpers son los que reutiliza cualquier acción de la cuenta: nunca toman el usuario del cuerpo del pedido, sino
de la sesión viva.
"""

import asyncio
import logging
import math
import weakref
from typing import Annotated

from fastapi import Body, Depends, HTTPException, Request
from platform_auth import IdentidadDashboard, Permiso, SesionDashboard, extraer_bearer
from pydantic import BaseModel, ConfigDict, Field
from turnos_http import error_http
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.reautenticacion import (
    CODIGO_REAUTENTICACION_REQUERIDA,
    ReautenticacionRequerida,
    exigir_totp_reciente,
)
from turnos_supabase_proxy import AuthNoDisponible, CredencialesInvalidas, SesionExpirada

from dashboard_backend import eventos
from dashboard_backend.dependencias import dependencias_de, identidad_actual, sesion_actual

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
    """Los owners (el segundo factor es obligatorio) y quien ya entró con él piden un código TOTP reciente. Quien tiene
    un factor verificado y entró solo con la contraseña no llega acá: la sesión `aal1` ya se rechazó antes."""
    return sesion.is_owner or sesion.aal == "aal2"


def exigir_totp_de_la_identidad(request: Request, identidad: IdentidadDashboard, *, requiere: bool) -> None:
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


async def totp_reciente(request: Request, identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)]) -> None:
    """Dependencia de las acciones de escalada (staff, permisos, owners, anonimizar): exige el TOTP reciente antes de
    abrir ninguna transacción. Se decide solo con los claims: no toma ninguna conexión.
    La usan las acciones de un owner (invitar, permisos, owners). Anonimizar, que también puede hacer un empleado sin
    owner, usa `reautenticar_accion_irreversible`, que además resuelve la rama `aal1`."""
    exigir_totp_de_la_identidad(request, identidad, requiere=identidad.is_owner or identidad.aal == "aal2")


class ContrasenaActualIn(BaseModel):
    """Cuerpo opcional de las acciones irreversibles: la contraseña actual de quien no tiene segundo factor."""

    model_config = ConfigDict(extra="ignore")

    contrasena_actual: str = Field(min_length=1, max_length=1024)


def reautenticar_accion_irreversible(permiso: Permiso):  # noqa: ANN201
    """Dependencia de un acto irreversible que exige `permiso` (anonimizar un cliente).

    Quien es owner o `aal2` pasa por el TOTP reciente, decidido con los claims. Un staff `aal1` con un factor TOTP
    verificado también lo necesita (403 `reautenticacion_requerida`, sin mirar la contraseña); si la consulta de
    factores falla, se rechaza igual. Solo el staff `aal1` sin ningún factor confirma con su contraseña actual, en el
    cuerpo `{"contrasena_actual": ...}`: sin ella, 403 `reautenticacion_requerida`; incorrecta, 400
    `contrasena_actual_incorrecta` (con el tope de intentos de siempre).
    Antes de pedir o mirar la contraseña se comprueba el permiso en una transacción corta, que se cierra antes de llamar
    a Supabase: quien no puede hacer la acción no gasta intentos y ninguna conexión espera a la red."""

    async def dependencia(
        request: Request,
        identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)],
        datos: Annotated[ContrasenaActualIn | None, Body()] = None,
    ) -> None:
        if identidad.is_owner or identidad.aal == "aal2":
            exigir_totp_de_la_identidad(request, identidad, requiere=True)
            return
        async with dependencias_de(request).abrir_con_permiso(identidad, permiso) as tx:
            sesion = tx.sesion
        if datos is None:
            raise error_http(
                403, CODIGO_REAUTENTICACION_REQUERIDA, "Hace falta confirmar con tu contraseña actual para esta acción"
            )
        if await _tiene_factor_verificado(request):
            raise error_http(
                403, CODIGO_REAUTENTICACION_REQUERIDA, "Hace falta verificar un código de tu app autenticadora"
            )
        await confirmar_contrasena_actual(request, sesion, datos.contrasena_actual)

    return dependencia


async def _tiene_factor_verificado(request: Request) -> bool:
    """¿La persona tiene un factor TOTP verificado? Si la consulta falla, se asume que sí (falla cerrada): ante la duda
    se le pide el código, nunca se acepta solo la contraseña."""
    acceso = extraer_bearer(request.headers.get("authorization"))
    try:
        return bool(await request.app.state.auth.cliente.factores_verificados(acceso))
    except (SesionExpirada, AuthNoDisponible):
        _log.warning("factores_no_consultables")
        return True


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
