"""Endpoints de la propia cuenta del panel (ARCHITECTURE.md §3.1.5, §3.6).

  POST /cuenta/contrasena   cambia la contraseña de quien tiene la sesión. Exige la contraseña actual y una nueva que
                            cumpla la política (12 caracteres o más, con minúsculas, mayúsculas, dígitos y símbolos) y
                            sea distinta de la actual. El owner además necesita un código TOTP reciente (403
                            `reautenticacion_requerida`); el staff sin segundo factor confirma solo con la contraseña
                            actual, con el mismo tope de intentos fallidos que el login. Al terminar se cierran las
                            demás sesiones de la persona: la de este navegador sigue abierta.

La cuenta es siempre la del token: ningún dato del cuerpo dice de quién es la contraseña que se cambia. Cada cambio y
cada rechazo dejan su evento `cambio_credenciales` (sin contraseñas ni tokens) y, si el cambio se hizo, una fila de
auditoría `auth_password_changed`.
"""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from platform_auth import SesionDashboard, extraer_bearer
from pydantic import BaseModel, ConfigDict, Field
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.contrasenas import cumple_la_politica
from turnos_supabase_proxy import ContrasenaDebil, MismaContrasena, SesionesNoCerradas

from dashboard_backend import eventos
from dashboard_backend.reautenticacion import confirmar_contrasena_actual, reautenticar

_log = logging.getLogger("dashboard_backend.cuenta")
AUDIT_CONTRASENA_CAMBIADA = "auth_password_changed"

router = APIRouter(prefix="/cuenta", tags=["cuenta"])


class CambiarContrasenaIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    contrasena_actual: str = Field(min_length=1, max_length=1024)
    contrasena_nueva: str = Field(min_length=1, max_length=1024)


class CambiarContrasenaOut(BaseModel):
    otras_sesiones_cerradas: bool


@router.post("/contrasena", response_model=CambiarContrasenaOut)
async def cambiar_contrasena(
    datos: CambiarContrasenaIn,
    request: Request,
    respuesta: Response,
    sesion: Annotated[SesionDashboard, Depends(reautenticar)],
) -> Any:
    ip = eventos_sesion.ip_de(request, request.app.state.config.config_ip)
    # Lo que no necesita a Supabase se rechaza antes: la contraseña débil no gasta un intento ni un pedido.
    if not cumple_la_politica(datos.contrasena_nueva):
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_DEBIL, ip=ip)
        raise ContrasenaDebil()
    await confirmar_contrasena_actual(request, sesion, datos.contrasena_actual)
    if datos.contrasena_nueva == datos.contrasena_actual:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_IGUAL, ip=ip)
        raise MismaContrasena()
    servicios = request.app.state.auth
    acceso = extraer_bearer(request.headers.get("authorization"))
    try:
        await servicios.cliente.cambiar_contrasena(acceso, datos.contrasena_nueva)
    except ContrasenaDebil:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_DEBIL, ip=ip)
        raise
    except MismaContrasena:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_IGUAL, ip=ip)
        raise
    # Desde acá la contraseña ya cambió: el evento y la auditoría salen aunque no se puedan cerrar las otras sesiones.
    eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_CAMBIADA, ok=True, ip=ip)
    await servicios.auditar(AUDIT_CONTRASENA_CAMBIADA, sesion, None)
    try:
        await servicios.cliente.cerrar_otras_sesiones(acceso)
    except SesionesNoCerradas:
        _log.error("cuenta_sesiones_no_cerradas", extra={"codigo_error": SesionesNoCerradas.codigo})
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_SESIONES_NO_CERRADAS, ip=ip)
        raise
    respuesta.headers["Cache-Control"] = "no-store"
    return {"otras_sesiones_cerradas": True}
