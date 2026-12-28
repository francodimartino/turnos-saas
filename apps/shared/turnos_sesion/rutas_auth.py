"""Endpoints `/auth/*` compartidos por los backends: proxy de Supabase Auth con cookies HttpOnly.

Ningún endpoint toma `tenant_id`, `is_owner` ni `aal` del body: los modelos solo declaran los campos que usan (el
resto se ignora) y la identidad sale del token que emitió Supabase, verificado con `platform_auth`.

  POST /auth/login           email + password -> cookies de sesión; indica el siguiente paso (MFA)
  POST /auth/mfa/enrolar     alta de un factor TOTP (sesión aal1; si ya hay un factor verificado exige aal2
                             con un TOTP reciente, 403 `reautenticacion_requerida`; avisa por email)
  POST /auth/mfa/verificar   código TOTP -> sesión aal2 (reemplaza las cookies)
  POST /auth/refrescar       renueva las cookies con el refresh token
  POST /auth/logout          cierra la sesión y borra las cookies
  GET  /auth/sesion          quién soy (el cuerpo lo arma cada backend)

El `router` es de módulo: en cada request toma lo que cada backend dejó en `app.state.auth` (un `ServiciosAuth`) y
sus dependencias de sesión de `app.state.dependencias`. Un backend suma sus endpoints propios en su propio router y
reutiliza las piezas de este módulo (`limitar_ip`, `exigir_turnstile`, `siguiente_paso`, `auditar_con_tokens`).

Protección contra fuerza bruta: /auth/login y /auth/mfa/verificar cuentan intentos por IP (429 `demasiados_intentos`
con `Retry-After`); /auth/refrescar tiene su propio contador por IP, con un tope mayor, para que un login agotado no
impida renovar la sesión; /auth/login además bloquea un email tras N intentos FALLIDOS (los logins correctos no
cuentan). Con Turnstile activo, el login exige `turnstile_token` (400 `turnstile_invalido`; 503
`turnstile_no_disponible` si Cloudflare no responde: falla cerrado). El rechazo ocurre antes de llamar a Supabase
Auth. Nada de esto loguea email, IP ni token.

Eventos de seguridad (`turnos_sesion.eventos`): el login (ok, fallido, límite de intentos, Turnstile), el segundo factor
y las fallas de Supabase Auth y de Turnstile dejan su evento, una vez por hecho y sin datos personales.

Auditoría: login ok, alta y verificación de MFA, código TOTP inválido, refresh y logout dejan una fila
(`auth_login_succeeded`, `auth_mfa_enrolled`, `auth_mfa_verified`, `auth_mfa_failed`, `auth_session_refreshed`,
`auth_logged_out`) con la identidad conocida; la metadata lleva solo códigos genéricos (nunca email, password, IP ni
token). Quién escribe la fila y cómo lo hace lo decide `ServiciosAuth.auditar` (de mejor esfuerzo: si escribir el
audit falla, el flujo de autenticación sigue). Si el JWKS no está disponible, el logout cierra la sesión igual y omite
solo el audit.
"""

import logging
import math
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from platform_auth import ClavesNoDisponibles, ErrorAuth, IdentidadJWT, NoAutenticado, VerificadorJWT, extraer_bearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from turnos_http import http_desde_error_auth
from turnos_proteccion_login import (
    ConfigIp,
    LimitadorIntentos,
    TurnstileNoDisponible,
    VerificadorTurnstile,
    ip_real,
    ip_visitante,
)
from turnos_supabase_proxy import (
    AuthNoDisponible,
    ClienteSupabaseAuth,
    CodigoMFAInvalido,
    CredencialesInvalidas,
    ErrorSupabaseAuth,
    MFAYaConfigurada,
    SesionExpirada,
    TokensSesion,
)

from . import avisos, eventos
from .cookies import CookiesSesion, respuesta_sesion_vencida, sesion_de_acceso
from .dependencias import dependencias_de
from .reautenticacion import (
    CODIGO_REAUTENTICACION_REQUERIDA,
    REAUTENTICACION_TOTP_DEFECTO_SEG,
    ReautenticacionRequerida,
    exigir_totp_reciente,
)
from .respuestas_auth import EnrolarMFAOut, MFAVerificadaOut, RefrescoOut, SesionOut, SiguientePasoOut

_log = logging.getLogger("turnos_sesion.auth")

# Acciones de auditoría de autenticación compartidas.
# `action` de Turnstile del formulario de login: el widget del frontend la declara igual y el verificador la compara.
ACCION_TURNSTILE_LOGIN = "login"

AUDIT_LOGIN_OK = "auth_login_succeeded"
AUDIT_MFA_ENROLADO = "auth_mfa_enrolled"
AUDIT_MFA_VERIFICADO = "auth_mfa_verified"
AUDIT_MFA_FALLIDO = "auth_mfa_failed"
AUDIT_REFRESCO = "auth_session_refreshed"
AUDIT_LOGOUT = "auth_logged_out"


@dataclass(frozen=True)
class ServiciosAuth:
    """Lo que cada backend decide para sus `/auth/*`; lo deja `crear_app` en `app.state.auth`.

    `auditar(accion, quien, metadata)` recibe la identidad o la sesión (algo con `user_id`, y `tenant_id` si el backend
    lo usa) o `None` si el token no se pudo identificar; nunca debe romper el flujo. `cuerpo_sesion(request)` arma la
    respuesta de `GET /auth/sesion` resolviendo su propia sesión. `login_fallido(codigo, error)` es opcional: se llama
    ante un login rechazado por Supabase (`error`) o por una cuenta sin acceso (`error=None`).
    """

    cliente: ClienteSupabaseAuth
    verificador: VerificadorJWT
    cookies: CookiesSesion
    turnstile: VerificadorTurnstile
    config_ip: ConfigIp
    por_ip: LimitadorIntentos
    por_email: LimitadorIntentos
    por_ip_refresco: LimitadorIntentos
    nombre_totp: str
    codigo_sin_acceso: str
    mensaje_sin_acceso: str
    tiene_acceso: Callable[[IdentidadJWT], bool]
    exige_mfa: Callable[[IdentidadJWT], bool]
    auditar: Callable[[str, Any, dict[str, Any] | None], Awaitable[None]]
    cuerpo_sesion: Callable[[Request], Awaitable[dict[str, Any]]]
    login_fallido: Callable[[str, ErrorSupabaseAuth | None], Awaitable[None]] | None = None


def servicios_de(request: Request) -> ServiciosAuth:
    return request.app.state.auth


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    turnstile_token: str | None = Field(default=None, max_length=4096)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or v.startswith("@") or v.endswith("@") or " " in v:
            raise ValueError("el email no tiene formato válido")
        return v


class VerificarMFAIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    factor_id: uuid.UUID
    codigo: str = Field(pattern=r"^\d{6}$")


def _demasiados_intentos(espera_seg: float, motivo: str) -> HTTPException:
    _log.warning("login_limite_excedido", extra={"codigo_error": "demasiados_intentos", "motivo": motivo})
    return HTTPException(
        status_code=429,
        detail={
            "codigo": "demasiados_intentos",
            "mensaje": "Demasiados intentos. Esperá un rato antes de volver a probar.",
        },
        headers={"Retry-After": str(max(1, math.ceil(espera_seg)))},
    )


def _ip_del_evento(request: Request) -> str | None:
    return eventos.ip_de(request, servicios_de(request).config_ip)


def _limitar_ip(request: Request, al_agotarse: Callable[[Request], None]) -> str:
    s = servicios_de(request)
    ip = ip_real(request, s.config_ip)
    resultado = s.por_ip.intentar(ip)
    if not resultado.permitido:
        al_agotarse(request)
        raise _demasiados_intentos(resultado.espera_seg, "ip")
    return ip_visitante(request, s.config_ip)  # a Turnstile va la IP real, no la clave agrupada del tope


def limitar_ip(request: Request) -> str:
    """Cuenta un intento del origen (IPv6 por /64); 429 si lo agotó. Devuelve la IP real (para Turnstile)."""
    return _limitar_ip(request, lambda r: eventos.login_fallido("limite_ip", _ip_del_evento(r)))


def _limitar_ip_mfa(request: Request) -> str:
    """Lo mismo para el segundo factor: agotar el límite es un `mfa_fallido`."""
    return _limitar_ip(request, lambda r: eventos.mfa_fallido("limite_ip", _ip_del_evento(r)))


def _limitar_ip_refresco(request: Request) -> None:
    s = servicios_de(request)
    resultado = s.por_ip_refresco.intentar(ip_real(request, s.config_ip))
    if not resultado.permitido:
        raise _demasiados_intentos(resultado.espera_seg, "ip_refresco")


async def exigir_turnstile(request: Request, token: str | None, ip: str, accion: str) -> None:
    """Exige un token de Turnstile generado para `accion` (la del formulario que lo mandó)."""
    try:
        valido = await servicios_de(request).turnstile.verificar(token, ip, accion)
    except TurnstileNoDisponible:
        eventos.fallo_integracion("turnstile", "no_disponible")
        raise HTTPException(
            status_code=503,
            detail={
                "codigo": "turnstile_no_disponible",
                "mensaje": "No pudimos verificar que sos una persona. Probá de nuevo en unos minutos.",
            },
            headers={"Retry-After": "5"},
        ) from None
    if not valido:
        eventos.login_fallido("turnstile_invalido", _ip_del_evento(request))
        raise HTTPException(
            status_code=400,
            detail={"codigo": "turnstile_invalido", "mensaje": "No pudimos verificar que sos una persona."},
        )


def _sin_acceso(s: ServiciosAuth) -> HTTPException:
    return HTTPException(status_code=403, detail={"codigo": s.codigo_sin_acceso, "mensaje": s.mensaje_sin_acceso})


def _identidad_de(s: ServiciosAuth, tokens: TokensSesion) -> IdentidadJWT:
    try:
        return s.verificador.verificar(tokens.access_token)
    except ErrorAuth:
        # Supabase emitió un token que no verifica: configuración rota (secreto/JWKS/audiencia), no del usuario.
        _log.error("token_emitido_no_verifica")
        raise AuthNoDisponible() from None


def siguiente_paso(request: Request, tokens: TokensSesion) -> dict[str, Any]:
    """Qué sigue tras autenticarse. Una cuenta sin acceso a este backend no recibe cookies (403)."""
    s = servicios_de(request)
    identidad = _identidad_de(s, tokens)
    if not s.tiene_acceso(identidad):
        raise _sin_acceso(s)
    if tokens.factores_verificados and identidad.aal != "aal2":
        return {"siguiente_paso": "verificar_mfa", "factor_id": tokens.factores_verificados[0]}
    if not tokens.factores_verificados and s.exige_mfa(identidad):
        return {"siguiente_paso": "enrolar_mfa"}
    return {"siguiente_paso": "listo"}


def _identidad_para_audit(s: ServiciosAuth, accion: str, access_token: str) -> tuple[bool, IdentidadJWT | None]:
    """(hay con qué auditar, identidad). Un token inválido no tiene identidad (None); con el JWKS caído el token puede
    ser válido: se deja el motivo en el log y se omite solo este audit."""
    try:
        return True, s.verificador.verificar(access_token)
    except ClavesNoDisponibles:
        _log.error("audit_omitido_jwks_no_disponible", extra={"codigo_error": accion})
        return False, None
    except ErrorAuth:
        return True, None


def identidad_del_ingreso(request: Request, tokens: TokensSesion) -> IdentidadJWT | None:
    """Quién es el dueño de la sesión recién emitida, para sus eventos; `None` si el token no verifica."""
    try:
        return servicios_de(request).verificador.verificar(tokens.access_token)
    except ErrorAuth:
        return None


def evento_de_ingreso(request: Request, tokens: TokensSesion, recurso: str, motivo: str | None = None) -> None:
    """Emite `login_ok` de la sesión recién emitida (un token que no verifica ya falló antes, en `siguiente_paso`)."""
    identidad = identidad_del_ingreso(request, tokens)
    if identidad is not None:
        eventos.login_ok(identidad, _ip_del_evento(request), recurso=recurso, motivo=motivo)


async def auditar_con_tokens(
    request: Request, accion: str, tokens: TokensSesion, metadata: dict[str, Any] | None = None
) -> None:
    s = servicios_de(request)
    hay, identidad = _identidad_para_audit(s, accion, tokens.access_token)
    if hay:
        await s.auditar(accion, identidad, metadata)


def _token_de(request: Request) -> str:
    try:
        return extraer_bearer(request.headers.get("authorization"))
    except ErrorAuth as e:
        raise http_desde_error_auth(e) from None


async def _sesion_enrollment(request: Request) -> AsyncIterator[Any]:
    """La sesión que acepta `aal1` (solo para enrolar y verificar el segundo factor), con su contexto de log."""
    async with aclosing(dependencias_de(request).sesion_enrollment(request)) as generador:
        yield await anext(generador)


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=SiguientePasoOut, response_model_exclude_unset=True)
async def login(datos: LoginIn, request: Request, respuesta: Response) -> Any:
    s = servicios_de(request)
    ip = limitar_ip(request)
    await exigir_turnstile(request, datos.turnstile_token, ip, ACCION_TURNSTILE_LOGIN)
    # El límite por email cuenta solo los fallos por credenciales y se consulta antes de validarlas.
    bloqueo = s.por_email.consultar(datos.email)
    if not bloqueo.permitido:
        # Todavía no hay usuario: el actor es el email que se intentó (seudonimizado).
        eventos.login_fallido("limite_email", _ip_del_evento(request), email=datos.email)
        raise _demasiados_intentos(bloqueo.espera_seg, "email")
    try:
        tokens = await s.cliente.login_password(datos.email, datos.password)
    except ErrorSupabaseAuth as e:
        if isinstance(e, CredencialesInvalidas):
            s.por_email.intentar(datos.email)
        if not isinstance(e, AuthNoDisponible):  # la caída de Supabase Auth la emite el manejador de errores de la app
            eventos.login_fallido(e.codigo, _ip_del_evento(request), email=datos.email)
        if s.login_fallido:
            await s.login_fallido(e.codigo, e)
        raise
    try:
        paso = siguiente_paso(request, tokens)
    except HTTPException:
        request.scope[eventos.CLAVE_SIN_EVENTO_DE_DENEGACION] = True  # ya es un `login_fallido`
        eventos.login_fallido(
            s.codigo_sin_acceso, _ip_del_evento(request), identidad=identidad_del_ingreso(request, tokens)
        )
        if s.login_fallido:
            await s.login_fallido(s.codigo_sin_acceso, None)
        raise
    cuerpo = {**paso, "expira_en": tokens.expires_in}
    s.cookies.poner(respuesta, tokens)
    evento_de_ingreso(request, tokens, eventos.RECURSO_SESION, paso["siguiente_paso"])
    await auditar_con_tokens(request, AUDIT_LOGIN_OK, tokens, {"siguiente_paso": paso["siguiente_paso"]})
    return cuerpo


def _exigir_totp_reciente(request: Request, sesion: Any) -> None:
    """Agregar un factor desde una sesión que ya es `aal2` pide un código TOTP reciente: una sesión robada que dura
    horas no alcanza para dejarle al atacante su propio autenticador (403 `reautenticacion_requerida`)."""
    config = getattr(request.app.state, "config", None)
    reloj = getattr(config, "reloj_sesion", time.time)
    ventana = getattr(config, "reautenticacion_totp_seg", REAUTENTICACION_TOTP_DEFECTO_SEG)
    try:
        exigir_totp_reciente(sesion.identidad, ahora=reloj(), ventana_seg=ventana)
    except ReautenticacionRequerida as e:
        _log.warning("reautenticacion_requerida", extra={"ruta": "/auth/mfa/enrolar"})
        raise HTTPException(
            status_code=403, detail={"codigo": CODIGO_REAUTENTICACION_REQUERIDA, "mensaje": str(e)}
        ) from None


@router.post("/mfa/enrolar", response_model=EnrolarMFAOut)
async def enrolar_mfa(
    request: Request, respuesta: Response, sesion_mfa: Annotated[Any, Depends(_sesion_enrollment)]
) -> Any:
    s = servicios_de(request)
    acceso = _token_de(request)
    # Defensa propia (no depende de GoTrue): con un factor ya verificado, agregar otro exige haber pasado por
    # aal2; si no, quien robó una sesión aal1 enrolaría su propio TOTP. Si la consulta falla, se rechaza.
    if sesion_mfa.aal != "aal2" and await s.cliente.factores_verificados(acceso):
        raise MFAYaConfigurada()
    if sesion_mfa.aal == "aal2":
        _exigir_totp_reciente(request, sesion_mfa)
    e = await s.cliente.enrolar_totp(acceso, s.nombre_totp)
    await s.auditar(AUDIT_MFA_ENROLADO, sesion_mfa, None)
    await avisos.avisar_al_titular(
        getattr(request.app.state, "cliente_email", None), s.cliente, acceso, avisos.FACTOR_AGREGADO
    )
    respuesta.headers["Cache-Control"] = "no-store"
    return {"factor_id": e.factor_id, "qr_code": e.qr_code, "secret": e.secret, "uri": e.uri}


@router.post("/mfa/verificar", dependencies=[Depends(_limitar_ip_mfa)], response_model=MFAVerificadaOut)
async def verificar_mfa(
    datos: VerificarMFAIn,
    request: Request,
    respuesta: Response,
    sesion_mfa: Annotated[Any, Depends(_sesion_enrollment)],
) -> Any:
    s = servicios_de(request)
    acceso = _token_de(request)
    # La cookie de actividad también rige con `Authorization` explícito: sin ella (o vencida, o de otra sesión) no se
    # reabre la sesión ni se reinician sus límites. Se mira antes de gastar un intento de código.
    marca, motivo = s.cookies.evaluar(request.cookies.get(s.cookies.actividad), sesion_de_acceso(acceso))
    if motivo is not None:
        _log.info("sesion_vencida", extra={"motivo": motivo})
        raise http_desde_error_auth(NoAutenticado())
    try:
        tokens = await s.cliente.verificar_totp(acceso, str(datos.factor_id), datos.codigo)
    except CodigoMFAInvalido as e:
        # A diferencia del login fallido, acá el actor ya está identificado (pasó la contraseña): el intento va al
        # audit, sin el código ni el factor.
        await s.auditar(AUDIT_MFA_FALLIDO, sesion_mfa, {"codigo": e.codigo})
        eventos.mfa_fallido(e.codigo, _ip_del_evento(request), sesion=sesion_mfa)
        raise
    # La sesión sigue siendo la del login: conserva cuándo empezó.
    s.cookies.poner(respuesta, tokens, marca=marca)
    await s.auditar(AUDIT_MFA_VERIFICADO, sesion_mfa, None)
    evento_de_ingreso(request, tokens, eventos.RECURSO_MFA)
    return {"siguiente_paso": "listo", "expira_en": tokens.expires_in}


async def _invalidar_sesion(request: Request, s: ServiciosAuth, refresco: str) -> None:
    """Cierra en Supabase la sesión de un refresh token que ya no debe valer. De mejor esfuerzo: nunca lanza."""
    try:
        tokens = await s.cliente.refrescar(refresco)
    except ErrorSupabaseAuth:
        return
    await s.cliente.cerrar_sesion(tokens.access_token)
    # Es la misma sesión que la del access que ya había salido: sus tokens también dejan de valer.
    identidad = identidad_del_ingreso(request, tokens)
    if identidad is not None:
        s.verificador.revocar(identidad)


@router.post("/refrescar", response_model=RefrescoOut)
async def refrescar(request: Request, respuesta: Response) -> Any:
    s = servicios_de(request)
    _limitar_ip_refresco(request)
    refresco = request.cookies.get(s.cookies.refresco)
    if not refresco:
        raise http_desde_error_auth(NoAutenticado())
    galleta = request.cookies.get(s.cookies.actividad)
    if galleta is None and s.cookies.politica is not None:
        # Sin cookie de actividad no hay sesión que renovar: se invalida y se vuelve al login.
        _log.info("sesion_vencida", extra={"motivo": "invalida"})
        await _invalidar_sesion(request, s, refresco)
        return respuesta_sesion_vencida(s.cookies)
    try:
        tokens = await s.cliente.refrescar(refresco)
    except SesionExpirada:
        # El refresh ya no sirve: se limpian las cookies para que el frontend vuelva al login.
        vencida = JSONResponse(
            status_code=401,
            content={"detail": {"codigo": SesionExpirada.codigo, "mensaje": SesionExpirada.mensaje}},
        )
        s.cookies.borrar(vencida)
        return vencida
    # La marca tiene que ser de la sesión que se renueva (la que emitió Supabase ahora), no de otro login.
    marca, motivo = s.cookies.evaluar(galleta, sesion_de_acceso(tokens.access_token))
    if motivo is not None:
        # Venció por inactividad o por el máximo, o la marca es ilegible o de otra sesión: se cierra la sesión recién
        # renovada y se vuelve al login.
        _log.info("sesion_vencida", extra={"motivo": motivo})
        await s.cliente.cerrar_sesion(tokens.access_token)
        return respuesta_sesion_vencida(s.cookies)
    s.cookies.poner(respuesta, tokens, marca=marca)
    await auditar_con_tokens(request, AUDIT_REFRESCO, tokens)
    return {"expira_en": tokens.expires_in}


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    s = servicios_de(request)
    acceso = request.cookies.get(s.cookies.acceso)
    if request.headers.get("authorization"):
        try:
            acceso = extraer_bearer(request.headers["authorization"])
        except ErrorAuth:
            acceso = None
    cerrada = False
    if acceso:
        # JWKS caído: la sesión se cierra igual y se omite solo el audit. Token vencido o inválido: no hay identidad
        # confiable que auditar.
        hay, quien = _identidad_para_audit(s, AUDIT_LOGOUT, acceso)
        # Un token vencido o inválido no cierra nada en Supabase, y con el JWKS caído no se sabe si servía: en los dos
        # casos (`quien is None`) se sigue con el refresh.
        cerrada = quien is not None
        if cerrada or not hay:
            # Si Supabase no pudo cerrarla (500, 429, red), el refresh sigue vivo: se prueba con él más abajo.
            cerrada = await s.cliente.cerrar_sesion(acceso) and cerrada
        if quien is not None:
            # El access token que ya salió sigue siendo un JWT válido hasta su `exp`: se recuerda la sesión cerrada.
            s.verificador.revocar(quien)
        if hay and quien is not None:
            await s.auditar(AUDIT_LOGOUT, quien, None)
    refresco = request.cookies.get(s.cookies.refresco)
    if refresco and not cerrada:
        # El access ya venció (dura menos que el refresh) o no vino: sin él Supabase no cierra la sesión, así que se
        # canjea el refresh por un access nuevo solo para cerrarla. Si no, el refresh quedaría vivo tras el logout.
        await _invalidar_sesion(request, s, refresco)
    salida = Response(status_code=204)
    s.cookies.borrar(salida)
    return salida


@router.get("/sesion", response_model=SesionOut, response_model_exclude_unset=True)
async def sesion(request: Request) -> Any:
    return await servicios_de(request).cuerpo_sesion(request)
