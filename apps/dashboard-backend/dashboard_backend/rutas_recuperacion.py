"""Endpoints para recuperar la contraseña olvidada del panel (ARCHITECTURE.md §3.1.5). Sin sesión.

  POST /auth/recuperar            email -> siempre 202 `{"enviado": true}`, exista o no la cuenta. Supabase se llama
                                  después de responder, así que ni la respuesta ni su tiempo dicen si la cuenta existe.
                                  Cuenta intentos por IP (el tope del login) y por email (3 por hora, 429
                                  `demasiadas_solicitudes`), y exige Turnstile (`recuperar_contrasena`).

  POST /auth/recuperar/confirmar  token_hash del email + contraseña nueva (+ código TOTP si la cuenta tiene segundo
                                  factor: 422 `codigo_mfa_requerido`) -> cambia la contraseña, cierra todas las
                                  sesiones, deja `auth_password_recovered` en cada negocio activo de la cuenta y
                                  avisa por email.
                                  No abre sesión. Cuenta intentos por IP y exige Turnstile
                                  (`nueva_contrasena`). Agotar los códigos es 429
                                  `demasiados_codigos` y gasta el enlace. Un enlace vencido, usado o
                                  ajeno es 400 `enlace_invalido`. Una contraseña que no cumple la política se rechaza
                                  antes de canjear el enlace; si algo falla después, la sesión canjeada queda en la
                                  cookie `__Host-dash_recuperacion` (HttpOnly, firmada, 15 minutos, atada al
                                  `token_hash`) y la persona reintenta sin otro enlace.

Las reglas están en `recuperacion.py`.
"""

import logging
import math
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from turnos_http import error_http, respuesta_error
from turnos_sesion import avisos
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.contrasenas import cumple_la_politica
from turnos_sesion.rutas_auth import (
    AUDIT_MFA_FALLIDO,
    exigir_turnstile,
    limitar_ip,
    normalizar_email_de_ingreso,
    servicios_de,
)
from turnos_supabase_proxy import (
    AuthNoDisponible,
    ClienteSupabaseAuth,
    CodigoMFAInvalido,
    ContrasenaDebil,
    EnlaceDeRecuperacionInvalido,
    ErrorSupabaseAuth,
    SesionExpirada,
)

from dashboard_backend import eventos, recuperacion
from dashboard_backend.auditoria_auth import AUDIT_CONTRASENA_RECUPERADA
from dashboard_backend.dependencias import pool_actual

_log = logging.getLogger("dashboard_backend.recuperacion")

ACCION_TURNSTILE_PEDIR = "recuperar_contrasena"
ACCION_TURNSTILE_FIJAR = "nueva_contrasena"

router = APIRouter(prefix="/auth/recuperar", tags=["auth"])


class PedirRecuperacionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: str = Field(min_length=3, max_length=254)
    turnstile_token: str | None = Field(default=None, max_length=4096)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalizar_email_de_ingreso(v)


class PedirRecuperacionOut(BaseModel):
    enviado: bool


class FijarContrasenaIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token_hash: str = Field(min_length=1, max_length=2048)
    password: str = Field(min_length=1, max_length=1024)
    codigo: str | None = Field(default=None, pattern=r"^\d{6}$")
    turnstile_token: str | None = Field(default=None, max_length=4096)


class FijarContrasenaOut(BaseModel):
    contrasena_cambiada: bool
    otras_sesiones_cerradas: bool


async def _enviar_enlace(cliente: ClienteSupabaseAuth, email: str) -> None:
    motivo = await recuperacion.pedir_enlace(cliente, email)
    if motivo is not None:
        eventos.fallo_integracion(None, "supabase_auth", motivo)


@router.post("", response_model=PedirRecuperacionOut, status_code=202)
async def pedir_recuperacion(
    datos: PedirRecuperacionIn, request: Request, respuesta: Response, tareas: BackgroundTasks
) -> Any:
    s = servicios_de(request)
    ip = limitar_ip(request)
    await exigir_turnstile(request, datos.turnstile_token, ip, ACCION_TURNSTILE_PEDIR)
    tope = request.app.state.limite_recuperacion.intentar(datos.email)
    # Con el limitador lleno de bloqueos no se rechaza a todos: siguen el tope por IP y Turnstile.
    if not tope.permitido and not tope.lleno:
        error = error_http(
            429, "demasiadas_solicitudes", "Pediste demasiados enlaces. Esperá un rato antes de volver a probar."
        )
        error.headers = {"Retry-After": str(max(1, math.ceil(tope.espera_seg)))}
        raise error
    tareas.add_task(_enviar_enlace, s.cliente, datos.email)
    respuesta.headers["Cache-Control"] = "no-store"
    return {"enviado": True}


@router.post("/confirmar", response_model=FijarContrasenaOut)
async def fijar_contrasena(
    datos: FijarContrasenaIn,
    request: Request,
    respuesta: Response,
    pool: Annotated[Any, Depends(pool_actual)],
) -> Any:
    s = servicios_de(request)
    ip = limitar_ip(request)
    await exigir_turnstile(request, datos.turnstile_token, ip, ACCION_TURNSTILE_FIJAR)
    # Antes de gastar el enlace: lo que no cumple la política sin mirar la cuenta se rechaza acá.
    if not cumple_la_politica(datos.password):
        raise ContrasenaDebil(recuperacion.MENSAJE_CONTRASENA_DEBIL)
    tokens = s.cookies.recuperacion_pendiente(request.cookies.get(s.cookies.recuperacion), datos.token_hash)
    if tokens is None:
        tokens = await s.cliente.canjear_recuperacion(datos.token_hash)
    canje = recuperacion.Canje(tokens)
    try:
        fijada = await recuperacion.fijar_contrasena(
            s.cliente, s.verificador, pool, canje, datos.password, datos.codigo, s.por_cuenta_mfa
        )
    except SesionExpirada:
        # La sesión de recuperación ya no sirve: hay que pedir otro enlace.
        invalido = EnlaceDeRecuperacionInvalido
        error = respuesta_error(invalido.status_http, invalido.codigo, invalido.mensaje)
        s.cookies.borrar_recuperacion_pendiente(error)
        return error
    except recuperacion.DemasiadosCodigos as e:
        eventos_sesion.mfa_fallido("limite_cuenta", eventos_sesion.ip_de(request, s.config_ip), sesion=canje.identidad)
        await s.cliente.cerrar_sesion(canje.tokens.access_token)
        # Código propio, distinto del tope por IP: acá el enlace ya no sirve.
        error = respuesta_error(
            429,
            "demasiados_codigos",
            "Probaste demasiados códigos y este enlace ya no sirve. Esperá un rato y pedí otro.",
        )
        error.headers["Retry-After"] = str(max(1, math.ceil(e.espera_seg)))
        s.cookies.borrar_recuperacion_pendiente(error)
        return error
    except (recuperacion.CodigoMFARequerido, ErrorSupabaseAuth) as e:
        if isinstance(e, CodigoMFAInvalido):
            # Igual que en el ingreso: quien llegó hasta acá controla el email, así que cada código rechazado va al
            # audit y deja su evento, sin el código ni el factor.
            await s.auditar(AUDIT_MFA_FALLIDO, canje.identidad, {"codigo": e.codigo})
            eventos_sesion.mfa_fallido(e.codigo, eventos_sesion.ip_de(request, s.config_ip), sesion=canje.identidad)
        # El enlace ya se gastó: se guarda la sesión canjeada para que la persona pueda volver a mandar el formulario.
        _log.warning("recuperacion_sin_terminar", extra={"codigo_error": e.codigo})
        if isinstance(e, AuthNoDisponible):
            eventos.fallo_integracion(None, "supabase_auth", "no_disponible")
        error = respuesta_error(e.status_http, e.codigo, e.mensaje)
        s.cookies.poner_recuperacion_pendiente(error, canje.tokens, datos.token_hash)
        return error
    # Desde acá la contraseña ya cambió: el evento y la auditoría salen aunque lo que sigue falle.
    eventos.cambio_credenciales(
        fijada.identidad,
        eventos.MOTIVO_CONTRASENA_RECUPERADA,
        ok=True,
        ip=eventos_sesion.ip_de(request, s.config_ip),
    )
    await s.auditar(AUDIT_CONTRASENA_RECUPERADA, fijada.identidad, None)
    cerradas = await recuperacion.cerrar_todas_las_sesiones(s.cliente, s.verificador, canje.tokens)
    if not cerradas:
        eventos.cambio_credenciales(
            fijada.identidad,
            eventos.MOTIVO_SESIONES_NO_CERRADAS,
            ip=eventos_sesion.ip_de(request, s.config_ip),
        )
    correo = request.app.state.cliente_email
    if correo is None:
        _log.error("recuperacion_aviso_sin_cliente_de_email")
    elif not await avisos.enviar_aviso(correo, fijada.email, avisos.CONTRASENA_CAMBIADA):
        eventos.fallo_integracion(None, "email", "aviso_no_enviado")
    s.cookies.borrar(respuesta)
    s.cookies.borrar_recuperacion_pendiente(respuesta)
    return {"contrasena_cambiada": True, "otras_sesiones_cerradas": cerradas}
