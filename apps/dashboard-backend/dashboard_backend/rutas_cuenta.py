"""Endpoints de la propia cuenta del panel (ARCHITECTURE.md §3.1.5, §3.6).

  POST /cuenta/contrasena   cambia la contraseña de quien tiene la sesión. Exige la contraseña actual y una nueva que
                            cumpla la política (12 caracteres o más, sin reglas de composición; se rechazan las
                            comunes, las repetidas, las secuencias triviales y las que contienen el email o el nombre
                            del negocio) y sea distinta de la actual. Avisa por email a la persona. El owner además
                            necesita un código TOTP reciente (403 `reautenticacion_requerida`);
                            el staff sin segundo factor confirma solo con la contraseña
                            actual, con el mismo tope de intentos fallidos que el login. Al terminar se cierran las
                            demás sesiones de la persona: la de este navegador sigue abierta.

  POST /cuenta/email        pide cambiar el email de acceso: guarda una solicitud de un solo uso (24 horas, la anterior
                            de la cuenta deja de valer, se haya pedido donde se haya pedido), manda el enlace al
                            email NUEVO y no cambia nada todavía. Se confirma la identidad igual que para la contraseña
                            (owner: TOTP reciente; staff: su contraseña actual), con un tope de pedidos por persona y
                            hora. Responde igual con un email libre que con uno que ya es de otra cuenta.
  POST /cuenta/email/confirmar
                            confirma con el token del enlace, con la sesión iniciada (en cualquiera de los negocios
                            de la cuenta): cambia el email de acceso en Supabase Auth, cierra las demás sesiones y
                            avisa al email viejo.

La cuenta es siempre la del token: ningún dato del cuerpo dice de quién es la contraseña que se cambia. Cada cambio y
cada rechazo dejan su evento `cambio_credenciales` (sin contraseñas, tokens ni emails) y, si el cambio se hizo, una
fila de auditoría (`auth_password_changed`,
`auth_email_changed`) en cada negocio activo de la cuenta (`auditoria_auth`).
"""

import logging
import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from platform_auth import EmailEnUso, ErrorCambioEmail, SesionDashboard, extraer_bearer
from platform_tenancy import tenant_tx
from pydantic import BaseModel, ConfigDict, Field
from turnos_email import ErrorEmail
from turnos_http import error_http
from turnos_sesion import avisos
from turnos_sesion import eventos as eventos_sesion
from turnos_sesion.contrasenas import contexto_de_email, cumple_la_politica
from turnos_supabase_proxy import ContrasenaDebil, ErrorSupabaseAuth, MismaContrasena, SesionesNoCerradas

from dashboard_backend import cambio_email, correos_cuenta, eventos
from dashboard_backend.auditoria_auth import AUDIT_CONTRASENA_CAMBIADA, AUDIT_EMAIL_CAMBIADO
from dashboard_backend.cambio_email import ClienteCambioEmail, EmailInvalido, ErrorSolicitudEmail
from dashboard_backend.dependencias import pool_actual, sesion_actual
from dashboard_backend.reautenticacion import confirmar_contrasena_actual, reautenticar

_log = logging.getLogger("dashboard_backend.cuenta")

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
    # Con la persona identificada: no puede ser su email ni el nombre de su negocio.
    if not cumple_la_politica(datos.contrasena_nueva, contexto=await _contexto_de_la_cuenta(request, sesion, acceso)):
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_CONTRASENA_DEBIL, ip=ip)
        raise ContrasenaDebil()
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
    await avisos.avisar_al_titular(
        request.app.state.cliente_email, servicios.cliente, acceso, avisos.CONTRASENA_CAMBIADA
    )
    try:
        await servicios.cliente.cerrar_otras_sesiones(acceso)
    except SesionesNoCerradas:
        _log.error("cuenta_sesiones_no_cerradas", extra={"codigo_error": SesionesNoCerradas.codigo})
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_SESIONES_NO_CERRADAS, ip=ip)
        raise
    respuesta.headers["Cache-Control"] = "no-store"
    return {"otras_sesiones_cerradas": True}


async def _contexto_de_la_cuenta(request: Request, sesion: SesionDashboard, acceso: str) -> tuple[str, ...]:
    """Palabras que no pueden ser la contraseña: el email (entero y por partes) y el nombre del negocio. De mejor
    esfuerzo: lo que no se pueda leer no suma contexto, y nunca rompe el cambio."""
    palabras: list[str] = []
    try:
        email = await request.app.state.auth.cliente.email_de_la_cuenta(acceso)
        palabras += contexto_de_email(email)
    except ErrorSupabaseAuth:
        _log.warning("cuenta_contexto_sin_email")
    try:
        async with tenant_tx(pool_actual(request), sesion.tenant_id, sesion.user_id) as conn:
            nombre = await conn.fetchval("select name from public.tenants where id = $1", sesion.tenant_id)
        if isinstance(nombre, str):
            palabras.append(nombre)
    except Exception as e:  # noqa: BLE001 - el contexto es un refuerzo: sin él se aplica el resto de la política
        _log.warning("cuenta_contexto_sin_negocio", extra={"error_tipo": type(e).__name__})
    return tuple(palabras)


class SolicitarCambioEmailIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email_nuevo: str = Field(min_length=1, max_length=320)
    contrasena_actual: str = Field(min_length=1, max_length=1024)


class SolicitarCambioEmailOut(BaseModel):
    enviado: bool
    vigencia_horas: int


class ConfirmarCambioEmailIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token: str = Field(min_length=1, max_length=512)


class ConfirmarCambioEmailOut(BaseModel):
    email_cambiado: bool
    otras_sesiones_cerradas: bool


def _demasiadas(codigo: str, mensaje: str, espera_seg: float) -> HTTPException:
    exc = error_http(429, codigo, mensaje)
    exc.headers = {"Retry-After": str(max(1, math.ceil(espera_seg)))}
    return exc


def _cliente_de_email(request: Request) -> Any:
    correo = request.app.state.cliente_email
    if correo is None:
        _log.error("cuenta_email_sin_configurar")
        raise error_http(503, "email_no_disponible", "No podemos enviar emails por ahora. Probá más tarde.")
    return correo


def _cliente_admin_de_la_cuenta(request: Request) -> ClienteCambioEmail:
    cliente: ClienteCambioEmail | None = request.app.state.cliente_admin
    if cliente is None:
        _log.error("cuenta_email_sin_cliente_admin")
        raise error_http(503, "cambio_email_no_disponible", "No podemos cambiar el email por ahora. Avisá a soporte.")
    return cliente


@router.post("/email", response_model=SolicitarCambioEmailOut, status_code=202)
async def solicitar_cambio_email(
    datos: SolicitarCambioEmailIn,
    request: Request,
    respuesta: Response,
    sesion: Annotated[SesionDashboard, Depends(reautenticar)],
    pool: Annotated[Any, Depends(pool_actual)],
) -> Any:
    ip = eventos_sesion.ip_de(request, request.app.state.config.config_ip)
    correo = _cliente_de_email(request)
    # Lo que no necesita a Supabase se rechaza antes: un email mal formado no gasta un intento ni un pedido.
    try:
        email_nuevo = cambio_email.normalizar_email(datos.email_nuevo)
    except EmailInvalido:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_EMAIL_INVALIDO, ip=ip)
        raise error_http(422, "email_invalido", "El email no tiene un formato válido.") from None
    await confirmar_contrasena_actual(request, sesion, datos.contrasena_actual)
    servicios = request.app.state.auth
    acceso = extraer_bearer(request.headers.get("authorization"))
    actual = await servicios.cliente.email_de_la_cuenta(acceso)
    if actual.strip().lower() == email_nuevo:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_EMAIL_IGUAL, ip=ip)
        raise error_http(422, "email_igual_al_actual", "Ese ya es el email de tu cuenta.")
    limite = request.app.state.limite_cambio_email.intentar(str(sesion.user_id))
    if not limite.permitido:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_LIMITE_SOLICITUDES_EMAIL, ip=ip)
        raise _demasiadas(
            "demasiadas_solicitudes",
            "Pediste demasiados cambios de email. Esperá un rato antes de volver a probar.",
            limite.espera_seg,
        )
    try:
        solicitud_id, token = await cambio_email.crear_solicitud(pool, sesion, email_nuevo)
    except EmailInvalido:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_EMAIL_INVALIDO, ip=ip)
        raise error_http(422, "email_invalido", "El email no tiene un formato válido.") from None
    except cambio_email.PersonaInexistente:
        raise error_http(404, "no_encontrado", "La cuenta no existe.") from None
    enlace = f"{request.app.state.config.dashboard_origin}/cuenta/confirmar-email#token={token}"
    try:
        await correos_cuenta.enviar_confirmacion_al_email_nuevo(
            correo, email_nuevo, enlace, solicitud_id, cambio_email.VIGENCIA_HORAS
        )
    except ErrorEmail as e:
        _log.warning("cuenta_email_confirmacion_no_enviada", extra={"estado": e.estado_http})
        eventos.fallo_integracion(sesion.tenant_id, "email", "confirmacion_no_enviada")
        # Sin entrega no hay nada que confirmar: se borra la solicitud para que no quede una vigente que nadie recibió.
        try:
            await cambio_email.descartar_solicitud(pool, sesion, solicitud_id)
        except Exception as error:  # noqa: BLE001 - la solicitud vence sola; no se tapa el error original
            _log.error("cuenta_email_solicitud_sin_descartar", extra={"error_tipo": type(error).__name__})
        raise error_http(
            503,
            "email_no_enviado",
            "No pudimos enviar el email de confirmación. Probá de nuevo en un rato.",
            reintentable=True,
        ) from None
    respuesta.headers["Cache-Control"] = "no-store"
    return {"enviado": True, "vigencia_horas": cambio_email.VIGENCIA_HORAS}


def _rechazar_solicitud(sesion: SesionDashboard, error: ErrorSolicitudEmail, ip: str | None) -> HTTPException:
    eventos.cambio_credenciales(sesion, error.motivo, ip=ip)
    return error_http(error.estado, error.codigo, error.mensaje)


@router.post("/email/confirmar", response_model=ConfirmarCambioEmailOut)
async def confirmar_cambio_email(
    datos: ConfirmarCambioEmailIn,
    request: Request,
    respuesta: Response,
    sesion: Annotated[SesionDashboard, Depends(sesion_actual)],
    pool: Annotated[Any, Depends(pool_actual)],
    cliente_admin: Annotated[ClienteCambioEmail, Depends(_cliente_admin_de_la_cuenta)],
) -> Any:
    ip = eventos_sesion.ip_de(request, request.app.state.config.config_ip)
    clave = str(sesion.user_id)
    fallidas = request.app.state.limite_confirmacion_email
    bloqueo = fallidas.consultar(clave)
    if not bloqueo.permitido:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_LIMITE_INTENTOS, ip=ip)
        raise _demasiadas(
            "demasiados_intentos", "Demasiados intentos. Esperá un rato antes de volver a probar.", bloqueo.espera_seg
        )
    try:
        solicitud = await cambio_email.leer_solicitud(pool, sesion, datos.token)
    except cambio_email.SolicitudInvalida as e:
        fallidas.intentar(clave)
        raise _rechazar_solicitud(sesion, e, ip) from None
    except ErrorSolicitudEmail as e:
        raise _rechazar_solicitud(sesion, e, ip) from None
    servicios = request.app.state.auth
    acceso = extraer_bearer(request.headers.get("authorization"))
    email_viejo = await servicios.cliente.email_de_la_cuenta(acceso)
    try:
        await cliente_admin.cambiar_email(sesion.user_id, solicitud.email_nuevo)
    except EmailEnUso:
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_EMAIL_EN_USO, ip=ip)
        raise error_http(409, "email_en_uso", "Ese email ya pertenece a otra cuenta. Probá con otro.") from None
    except ErrorCambioEmail as e:
        _log.warning("cuenta_email_cambio_fallido", extra={"reintentable": e.reintentable})
        eventos.fallo_integracion(
            sesion.tenant_id, "auth_admin", "cambio_email_no_enviado" if e.reintentable else "cambio_email_rechazado"
        )
        raise error_http(
            503 if e.reintentable else 502,
            "cambio_email_fallido",
            "No pudimos cambiar el email. Probá de nuevo en un rato.",
            reintentable=e.reintentable,
        ) from None
    # Desde acá el email ya cambió en Supabase: lo que sigue no lo deshace, solo deja constancia y avisa.
    try:
        await cambio_email.marcar_usada(pool, sesion, solicitud)
    except cambio_email.SolicitudVencida:
        _log.warning("cuenta_email_vencio_al_confirmar")
    except cambio_email.SolicitudUsada as e:
        # Otra confirmación del mismo enlace se adelantó y dejó el mismo cambio hecho.
        raise _rechazar_solicitud(sesion, e, ip) from None
    eventos.cambio_credenciales(sesion, eventos.MOTIVO_EMAIL_CAMBIADO, ok=True, ip=ip)
    await servicios.auditar(AUDIT_EMAIL_CAMBIADO, sesion, None)
    await _avisar_al_email_viejo(request, sesion, email_viejo, solicitud.id)
    try:
        await servicios.cliente.cerrar_otras_sesiones(acceso)
    except SesionesNoCerradas:
        _log.error("cuenta_sesiones_no_cerradas", extra={"codigo_error": SesionesNoCerradas.codigo})
        eventos.cambio_credenciales(sesion, eventos.MOTIVO_SESIONES_NO_CERRADAS, ip=ip)
        raise
    respuesta.headers["Cache-Control"] = "no-store"
    return {"email_cambiado": True, "otras_sesiones_cerradas": True}


async def _avisar_al_email_viejo(request: Request, sesion: SesionDashboard, destino: str, solicitud_id: Any) -> None:
    """El aviso es de mejor esfuerzo: el cambio ya se hizo y un fallo acá no lo deshace ni se le muestra como error."""
    correo = request.app.state.cliente_email
    if correo is None:
        _log.error("cuenta_email_sin_configurar")
        return
    try:
        await correos_cuenta.avisar_cambio_al_email_viejo(correo, destino, solicitud_id)
    except ErrorEmail as e:
        _log.warning("cuenta_email_aviso_no_enviado", extra={"estado": e.estado_http})
        eventos.fallo_integracion(sesion.tenant_id, "email", "aviso_no_enviado")
