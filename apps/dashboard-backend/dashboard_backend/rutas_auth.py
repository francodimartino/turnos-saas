"""Endpoints `/auth/*` del dashboard (ARCHITECTURE.md §3.1.5, §3.6).

Login, MFA (enrolar y verificar), refrescar, logout y sesión los define una sola vez `turnos_sesion.rutas_auth`
(límites de intentos por IP y por email, Turnstile, cookies, auditoría); acá solo se arma lo propio del dashboard y
se suma un endpoint:

  POST /auth/invitacion/aceptar   token_hash del mail de invitación + contraseña nueva -> sesión; cuenta intentos
                                  por IP, exige Turnstile (si está activo) y deja `auth_invitation_accepted`. La
                                  contraseña pasa por la política del panel ANTES de canjear el enlace (422
                                  `contrasena_debil`, el enlace sigue sirviendo). Supabase consume el enlace al
                                  canjearlo: si después rechaza la contraseña, no responde o responde 429, la sesión
                                  canjeada queda
                                  en la cookie `__Host-dash_invitacion` (HttpOnly, Secure, `Path=/`, firmada, 15
                                  minutos, solo se lee en esta ruta y atada al `token_hash`) y la persona
                                  reintenta sin otro enlace.

Lo propio del dashboard dentro de las rutas compartidas (`servicios_auth`):
  - Solo entra quien tiene un negocio (claim `tiene_negocio`): sin él, 403 `sin_acceso_dashboard` y sin cookies.
  - Exige MFA el owner y el admin de plataforma; el resto sigue con `siguiente_paso: listo` si no tiene factor.
  - La auditoría escribe en el negocio de la sesión, con el usuario como actor; antes de que haya sesión (login,
    refresh, logout) en el único negocio de la cuenta, y con varios en ninguno. Es de mejor esfuerzo: si falla, se
    loguea sin PII y el flujo sigue.
  - El login FALLIDO no va a `audit_log`: un intento con un email cualquiera no pertenece a ningún local, y abrir la
    escritura sin local permitiría llenar la tabla desde afuera. Queda solo como log estructurado
    (`auth_login_failed`, sin email, IP ni token) y en los logs de Supabase Auth.
  - `GET /auth/sesion` devuelve user_id, tenant_id, is_owner, aal, los permisos vivos y `factor_mfa_id` (el factor
    TOTP verificado, consultado a Supabase con el token de la propia sesión): sirve para pedir un TOTP reciente tras
    recargar. Si Supabase no contesta o limita, va en null y el panel sigue andando; si da la sesión por inválida, 401.
"""

import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, Request, Response
from platform_audit import registrar
from platform_auth import ErrorAuth, VerificadorJWT, extraer_bearer, listar_permisos_vivos
from platform_tenancy import actor_tx, fijar_tenant, tenant_tx
from pydantic import BaseModel, ConfigDict, Field
from turnos_http import http_desde_error_auth, respuesta_error
from turnos_proteccion_login import LimitadorIntentos, RitmoPorClave, VerificadorTurnstile
from turnos_sesion import ServiciosAuth
from turnos_sesion.contrasenas import cumple_la_politica
from turnos_sesion.eventos import RECURSO_INVITACION
from turnos_sesion.respuestas_auth import SiguientePasoOut
from turnos_sesion.rutas_auth import (
    ESPERA_MAX_EMAIL_SEG,
    MULTIPLO_DISTRIBUIDO,
    RITMO_EMAIL_SEG,
    auditar_con_tokens,
    evento_de_ingreso,
    exigir_turnstile,
    limitar_ip,
    servicios_de,
    siguiente_paso,
)
from turnos_supabase_proxy import (
    AuthNoDisponible,
    ClienteSupabaseAuth,
    ContrasenaDebil,
    CredencialesInvalidas,
    ErrorSupabaseAuth,
    LimiteExcedido,
)

from dashboard_backend import eventos as eventos_dashboard
from dashboard_backend.config import Config
from dashboard_backend.dependencias import DependenciasDashboard, dependencias_de

_log = logging.getLogger("dashboard_backend.auth")
NOMBRE_TOTP = "Turnos"


class AceptarInvitacionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token_hash: str = Field(min_length=1, max_length=2048)
    password: str = Field(min_length=1, max_length=1024)
    turnstile_token: str | None = Field(default=None, max_length=4096)


def _contexto_de_email(email: str | None) -> tuple[str, ...]:
    """Las palabras de un email que no pueden ser la contraseña: la parte local entera y sus partes."""
    if not email:
        return ()
    local = email.partition("@")[0]
    return (local, *[p for p in re.split(r"[._\-+]+", local) if len(p) >= 4])


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/invitacion/aceptar", response_model=SiguientePasoOut, response_model_exclude_unset=True)
async def aceptar_invitacion(datos: AceptarInvitacionIn, request: Request, respuesta: Response) -> Any:
    s = servicios_de(request)
    ip = limitar_ip(request)
    await exigir_turnstile(request, datos.turnstile_token, ip, "aceptar_invitacion")
    # Antes de gastar el enlace (que Supabase consume al canjearlo): una contraseña que no cumple la política se rechaza
    # sin tocar a Supabase y la invitación sigue sirviendo.
    if not cumple_la_politica(datos.password):
        raise ContrasenaDebil()
    # Si un intento anterior canjeó el enlace pero no pudo definir la contraseña, esa sesión quedó guardada: se
    # reintenta con ella en vez de pedir otro enlace.
    tokens = s.cookies.invitacion_pendiente(request.cookies.get(s.cookies.invitacion), datos.token_hash)
    if tokens is None:
        tokens = await s.cliente.canjear_invitacion(datos.token_hash)
    try:
        # Con el email de la cuenta (que recién se conoce con el canje) se rechaza una contraseña armada con él.
        email = tokens.email or await s.cliente.email_de_la_cuenta(tokens.access_token)
        if not cumple_la_politica(datos.password, contexto=_contexto_de_email(email)):
            raise ContrasenaDebil()
        await s.cliente.definir_contrasena_inicial(tokens.access_token, datos.password)
    except (ContrasenaDebil, AuthNoDisponible, LimiteExcedido) as e:
        # El enlace ya se gastó (y un 429 es transitorio, no un rechazo de la sesión): se guarda la
        # sesión canjeada (cookie corta y firmada) para que la persona pueda volver a mandar la contraseña.
        _log.warning("invitacion_contrasena_no_definida", extra={"codigo_error": e.codigo})
        if isinstance(e, AuthNoDisponible):
            eventos_dashboard.fallo_integracion(None, "supabase_auth", "no_disponible")
        error = respuesta_error(e.status_http, e.codigo, e.mensaje)
        s.cookies.poner_invitacion_pendiente(error, tokens, datos.token_hash)
        return error
    except ErrorSupabaseAuth as e:
        # La sesión guardada ya no sirve (venció o la rechazaron): se borra y se responde el error de siempre.
        error = respuesta_error(e.status_http, e.codigo, e.mensaje)
        s.cookies.borrar_invitacion_pendiente(error)
        return error
    s.cookies.borrar_invitacion_pendiente(respuesta)
    cuerpo = {**siguiente_paso(request, tokens), "expira_en": tokens.expires_in}
    s.cookies.poner(respuesta, tokens)
    await auditar_con_tokens(request, "auth_invitation_accepted", tokens)
    evento_de_ingreso(request, tokens, RECURSO_INVITACION, cuerpo["siguiente_paso"])
    return cuerpo


async def _factor_mfa(request: Request) -> str | None:
    """Id del factor TOTP verificado, o null si no hay o no se pudo averiguar."""
    cliente = servicios_de(request).cliente
    try:
        factores = await cliente.factores_verificados(extraer_bearer(request.headers.get("authorization")))
    except (AuthNoDisponible, LimiteExcedido) as e:
        # El resto de la sesión no depende de Supabase Auth: una caída o un límite no puede dejar a los locales afuera.
        _log.warning("sesion_factor_mfa_no_disponible", extra={"codigo_error": e.codigo})
        return None
    return factores[0] if factores else None


async def _cuerpo_sesion(request: Request) -> dict[str, Any]:
    deps = dependencias_de(request)
    identidad = await deps.identidad(request)
    async with deps.abrir_sesion(identidad) as tx:
        s = tx.sesion
        # Los permisos se leen en vivo en cada request (nunca del JWT): el frontend filtra la navegación con ellos.
        try:
            permisos = await listar_permisos_vivos(tx.conn, s)
        except ErrorAuth as e:
            raise http_desde_error_auth(e) from None
        cuerpo = {
            "user_id": str(s.user_id),
            "tenant_id": str(s.tenant_id),
            "is_owner": s.is_owner,
            "aal": s.aal,
            "permisos": permisos,
        }
    # Fuera de la transacción: no se retiene una conexión de la base mientras contesta Supabase.
    return {**cuerpo, "factor_mfa_id": await _factor_mfa(request)}


def servicios_auth(
    config: Config,
    cliente: ClienteSupabaseAuth,
    deps: DependenciasDashboard,
    verificador: VerificadorJWT,
    turnstile: VerificadorTurnstile | None = None,
) -> ServiciosAuth:
    """Lo que el dashboard parametriza en las rutas compartidas; `crear_app` lo deja en `app.state.auth`."""
    limites = config.login_limites

    async def auditar(accion: str, quien: Any, metadata: dict[str, Any] | None = None) -> None:
        """Escribe una fila de audit de autenticación en el negocio de `quien`. Nunca rompe el flujo.

        `quien` es una sesión (tiene `tenant_id`) o solo la identidad de la cuenta: en ese caso se escribe en su único
        negocio, y si pertenece a varios no se elige ninguno."""
        tenant_id: uuid.UUID | None = getattr(quien, "tenant_id", None)
        if tenant_id is None and not getattr(quien, "tiene_negocio", False):
            return
        try:
            pool = deps.obtener_pool()
            abrir = actor_tx(pool, quien.user_id) if tenant_id is None else tenant_tx(pool, tenant_id, quien.user_id)
            async with abrir as conn:
                if tenant_id is None:
                    filas = await conn.fetch("select tenant_id from public.listar_negocios_de_cuenta()")
                    if len(filas) != 1:
                        return
                    await fijar_tenant(conn, filas[0]["tenant_id"], quien.user_id)
                await registrar(conn, accion, "auth", quien.user_id, metadata)
        except Exception as e:  # noqa: BLE001 - el audit es de mejor esfuerzo; el detalle puede nombrar datos
            _log.error("audit_auth_fallo", extra={"codigo_error": accion, "error_tipo": type(e).__name__})

    async def login_fallido(codigo: str, error: ErrorSupabaseAuth | None) -> None:
        if isinstance(error, CredencialesInvalidas):
            _log.warning("auth_login_failed", extra={"motivo": "credenciales_invalidas"})

    return ServiciosAuth(
        cliente=cliente,
        verificador=verificador,
        cookies=config.cookies_sesion,
        turnstile=turnstile
        or VerificadorTurnstile(
            config.turnstile_secret,
            hostname_esperado=config.turnstile_hostname,
            validar_action=bool(config.turnstile_hostname),
        ),
        config_ip=config.config_ip,
        por_ip=LimitadorIntentos(limites.por_ip, limites.ventana_seg),
        por_email=LimitadorIntentos(limites.por_email, limites.ventana_seg),
        por_ip_refresco=LimitadorIntentos(config.refresco_limite_ip, limites.ventana_seg),
        por_email_distribuido=LimitadorIntentos(limites.por_email * MULTIPLO_DISTRIBUIDO, limites.ventana_seg),
        ritmo_email=RitmoPorClave(RITMO_EMAIL_SEG, ESPERA_MAX_EMAIL_SEG),
        por_cuenta_mfa=LimitadorIntentos(limites.por_email, limites.ventana_seg),
        por_carril=LimitadorIntentos(limites.por_email, limites.ventana_seg),
        nombre_totp=NOMBRE_TOTP,
        codigo_sin_acceso="sin_acceso_dashboard",
        mensaje_sin_acceso=(
            "Esta cuenta no tiene acceso a ningún negocio. "
            "Si administrás la plataforma, entrá por el panel de administración."
        ),
        # Franco o staff desactivado (sin negocio): no es una sesión de dashboard y no se le entregan cookies.
        tiene_acceso=lambda identidad: identidad.tiene_negocio,
        exige_mfa=lambda identidad: identidad.is_owner or identidad.is_platform_admin,
        auditar=auditar,
        cuerpo_sesion=_cuerpo_sesion,
        login_fallido=login_fallido,
    )
