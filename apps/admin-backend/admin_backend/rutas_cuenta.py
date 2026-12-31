"""La propia cuenta de quien administra la plataforma (ARCHITECTURE.md §3.6).

  POST /cuenta/contrasena   cambia la contraseña de quien tiene la sesión. Exige `aal2`, seguir en `platform_admins`, un
                            código TOTP reciente (403 `reautenticacion_requerida`) y la contraseña actual, con tope de
                            intentos fallidos por cuenta y por IP. Al terminar cierra las demás sesiones, deja
                            `auth_password_changed` en `audit_log` y avisa por email.

La secuencia es la de `turnos_sesion.cambio_contrasena`, la misma del panel del negocio.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from platform_auth import SesionAdmin, extraer_bearer
from turnos_sesion import avisos, cambio_contrasena
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.cambio_contrasena import CambiarContrasenaIn, CambiarContrasenaOut

from admin_backend.dependencias import sesion_admin, totp_reciente

AUDIT_CONTRASENA_CAMBIADA = "auth_password_changed"

router = APIRouter(prefix="/cuenta", tags=["cuenta"], dependencies=[Depends(sesion_admin)])


@router.post("/contrasena", response_model=CambiarContrasenaOut, dependencies=[Depends(totp_reciente)])
async def cambiar_contrasena(
    datos: CambiarContrasenaIn,
    request: Request,
    respuesta: Response,
    admin: Annotated[SesionAdmin, Depends(sesion_admin)],
) -> CambiarContrasenaOut:
    estado = request.app.state
    servicios = estado.auth
    acceso = extraer_bearer(request.headers.get("authorization"))
    ip = eventos_sesion.ip_de(request, estado.config.config_ip)

    def registrar(motivo: str, ok: bool) -> None:
        eventos_sesion.cambio_credenciales(admin.user_id, motivo, ok=ok, ip=ip)

    async def confirmar_actual(contrasena: str) -> None:
        persona = str(admin.user_id)
        topes = [(estado.limite_cuenta, persona)]
        if ip is not None:
            topes.append((estado.limite_cuenta_ip, ip))
        await cambio_contrasena.confirmar_contrasena_actual(
            cliente=servicios.cliente,
            acceso=acceso,
            contrasena=contrasena,
            persona=persona,
            topes=topes,
            registrar=registrar,
        )

    async def auditar() -> None:
        await servicios.auditar(AUDIT_CONTRASENA_CAMBIADA, admin, None)

    resultado = await cambio_contrasena.cambiar_contrasena(
        cliente=servicios.cliente,
        correo=estado.cliente_email,
        acceso=acceso,
        datos=datos,
        confirmar_actual=confirmar_actual,
        registrar=registrar,
        auditar=auditar,
        aviso=avisos.CONTRASENA_CAMBIADA_PLATAFORMA,
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return resultado
