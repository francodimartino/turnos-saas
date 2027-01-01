"""Endpoints `/auth/*` del dashboard (ARCHITECTURE.md §3.1.5, §3.6).

Login, MFA (enrolar y verificar), refrescar, logout y sesión los define una sola vez `turnos_sesion.rutas_auth`
(límites de intentos por IP y por email, Turnstile, cookies, auditoría); acá solo se arma lo propio del dashboard y
se suman estos endpoints:

  GET  /auth/negocios             los negocios de la cuenta (id, nombre, is_owner); no hace falta elegir ninguno.
  POST /auth/negocios/{tenant_id}/entrar
                                  valida en vivo la pertenencia y la regla de MFA, deja `auth_negocio_seleccionado`
                                  en el audit de ESE negocio y devuelve su contexto.
  GET  /auth/invitaciones         las invitaciones que la cuenta de la sesión (con o sin negocios) puede aceptar.
  POST /auth/invitaciones/{tenant_user_id}/aceptar
                                  la cuenta de la sesión (con o sin negocios) acepta su invitación pendiente; deja
                                  `staff_invitation_accepted` en ese negocio y devuelve su `tenant_id`. Si ya la
                                  había aceptado, responde igual con `ya_era_parte` y no audita. Ajena,
                                  inexistente o no disponible: 404 `invitacion_no_encontrada`. Después hay que
                                  refrescar el token.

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
  - Solo entra quien tiene un negocio (claim `tiene_negocio`): sin él, 403 `sin_acceso_dashboard` y sin cookies,
    salvo que tenga invitaciones propias sin aceptar.
  - Exige MFA el owner y el admin de plataforma; el resto sigue con `siguiente_paso: listo` si no tiene factor.
  - La auditoría escribe en el negocio elegido, con el usuario como actor: el de la sesión y, en el login, el refresco y
    el logout, el de `X-Negocio-Id` si la cuenta pertenece a él, o su único negocio. Sin negocio elegido queda solo
    el evento de seguridad, sin negocio. Es de mejor esfuerzo: si falla, se loguea sin PII y el flujo sigue.
  - El login FALLIDO no va a `audit_log`: un intento con un email cualquiera no pertenece a ningún local, y abrir la
    escritura sin local permitiría llenar la tabla desde afuera. Queda solo como log estructurado
    (`auth_login_failed`, sin email, IP ni token) y en los logs de Supabase Auth.
  - `/auth/mfa/*` y `/auth/sesion` no exigen elegir negocio: con varios y sin header, la sesión responde sin negocio.
  - `GET /auth/sesion` devuelve user_id, tenant_id, is_owner, aal, los permisos vivos y `factor_mfa_id` (el factor
    TOTP verificado, consultado a Supabase con el token de la propia sesión): sirve para pedir un TOTP reciente tras
    recargar. Si Supabase no contesta o limita, va en null y el panel sigue andando; si da la sesión por inválida, 401.
"""

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from platform_auth import (
    CABECERA_NEGOCIO,
    ErrorAuth,
    IdentidadDashboard,
    IdentidadJWT,
    NegocioNoElegido,
    VerificadorJWT,
    extraer_bearer,
    listar_invitaciones,
    listar_negocios,
)
from pydantic import BaseModel, ConfigDict, Field
from turnos_http import error_http, http_desde_error_auth, respuesta_error
from turnos_proteccion_login import LimitadorIntentos, RitmoPorClave, VerificadorTurnstile
from turnos_sesion import ServiciosAuth
from turnos_sesion.contrasenas import contexto_de_email, cumple_la_politica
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
    tiene_invitacion,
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
from dashboard_backend.auditoria_auth import auditar_autenticacion
from dashboard_backend.config import Config
from dashboard_backend.dependencias import (
    DependenciasDashboard,
    Transaccion,
    cuenta_actual,
    dependencias_de,
    identidad_actual,
    pool_actual,
)
from dashboard_backend.negocios_cuenta import (
    aceptar_invitacion as aceptar_pertenencia_propia,
)
from dashboard_backend.negocios_cuenta import contexto_del_negocio, pedir_negocio, registrar_entrada
from dashboard_backend.respuestas_negocios import (
    ContextoNegocioOut,
    CuentaOut,
    InvitacionAceptadaOut,
    InvitacionesOut,
    NegociosOut,
)
from dashboard_backend.sesion_cuenta import cuenta_con_negocio_declarado

_log = logging.getLogger("dashboard_backend.auth")
NOMBRE_TOTP = "Turnos"


class AceptarInvitacionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token_hash: str = Field(min_length=1, max_length=2048)
    password: str = Field(min_length=1, max_length=1024)
    turnstile_token: str | None = Field(default=None, max_length=4096)


router = APIRouter(prefix="/auth", tags=["auth"])


async def _contar_pedido_de_cuenta(
    request: Request, identidad: Annotated[IdentidadDashboard, Depends(cuenta_actual)]
) -> None:
    """Para las rutas que el guardia no cubre porque admiten una cuenta sin negocio: el mismo tope por sesión."""
    request.app.state.tope_pedidos.contar_sesion(identidad)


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
        if not cumple_la_politica(datos.password, contexto=contexto_de_email(email)):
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
    # Con invitaciones de varios negocios, confirmar la cuenta no acepta ninguna: entra para aceptar cada una.
    try:
        invitada = await tiene_invitacion(s, tokens, None)
    except Exception as e:
        # El enlace ya se gastó y la contraseña quedó puesta: entra igual y la lista de invitaciones se vuelve a pedir.
        _log.error("invitaciones_no_consultadas", extra={"codigo_error": type(e).__name__})
        invitada = True
    cuerpo = {**siguiente_paso(request, tokens, invitada=invitada), "expira_en": tokens.expires_in}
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


async def _contexto_de(tx: Transaccion) -> dict[str, Any]:
    try:
        return await contexto_del_negocio(tx.conn, tx.sesion)
    except ErrorAuth as e:
        raise http_desde_error_auth(e) from None


async def _contexto_activo(request: Request, identidad: IdentidadDashboard) -> dict[str, Any]:
    """El negocio activo del pedido y sus permisos. Con varios negocios y sin elegir, ninguno (acá no es un error)."""
    try:
        async with dependencias_de(request).abrir_sesion(identidad) as tx:
            return await _contexto_de(tx)
    except HTTPException as e:
        if isinstance(e.detail, dict) and e.detail.get("codigo") == NegocioNoElegido.codigo:
            return {"tenant_id": None, "is_owner": None, "permisos": []}
        raise


async def _cuerpo_sesion(request: Request) -> dict[str, Any]:
    identidad = await dependencias_de(request).identidad(request)
    contexto = await _contexto_activo(request, identidad)
    cuerpo = {"user_id": str(identidad.user_id), "aal": identidad.aal, **contexto}
    # Fuera de la transacción: no se retiene una conexión de la base mientras contesta Supabase.
    return {**cuerpo, "factor_mfa_id": await _factor_mfa(request)}


@router.get("/cuenta", response_model=CuentaOut, dependencies=[Depends(_contar_pedido_de_cuenta)])
async def cuenta(identidad: Annotated[IdentidadDashboard, Depends(cuenta_actual)]) -> Any:
    """De quién es la sesión, tenga o no un negocio: el panel no repite un pedido sin saberlo."""
    return {"user_id": str(identidad.user_id)}


@router.get("/negocios", response_model=NegociosOut)
async def negocios_de_la_cuenta(
    identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)],
    pool: Annotated[Any, Depends(pool_actual)],
) -> Any:
    negocios = await listar_negocios(pool, identidad.user_id)
    return {"negocios": [{"id": str(n.id), "nombre": n.nombre, "is_owner": n.is_owner} for n in negocios]}


@router.post("/negocios/{tenant_id}/entrar", response_model=ContextoNegocioOut)
async def entrar_al_negocio(
    tenant_id: uuid.UUID,
    request: Request,
    identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)],
) -> Any:
    # La regla de MFA ya se aplicó con los claims (`identidad_actual`); al abrir se valida la pertenencia en vivo y se
    # vuelve a aplicar con el owner vivo de ese negocio.
    async with dependencias_de(request).abrir_sesion(pedir_negocio(identidad, tenant_id)) as tx:
        await registrar_entrada(tx.conn, tx.sesion)
        return await _contexto_de(tx)


@router.get("/invitaciones", response_model=InvitacionesOut, dependencies=[Depends(_contar_pedido_de_cuenta)])
async def invitaciones_de_la_cuenta(
    identidad: Annotated[IdentidadDashboard, Depends(cuenta_actual)],
    pool: Annotated[Any, Depends(pool_actual)],
) -> Any:
    invitaciones = await listar_invitaciones(pool, identidad.user_id)
    return {"invitaciones": [{"id": str(i.id), "nombre": i.nombre} for i in invitaciones]}


@router.post(
    "/invitaciones/{tenant_user_id}/aceptar",
    response_model=InvitacionAceptadaOut,
    dependencies=[Depends(_contar_pedido_de_cuenta)],
)
async def aceptar_invitacion_pendiente(
    tenant_user_id: uuid.UUID,
    identidad: Annotated[IdentidadDashboard, Depends(cuenta_actual)],
    pool: Annotated[Any, Depends(pool_actual)],
) -> Any:
    aceptada = await aceptar_pertenencia_propia(pool, identidad.user_id, tenant_user_id)
    if aceptada is None:
        raise error_http(
            404, "invitacion_no_encontrada", "Esa invitación no está disponible. Pedí que te inviten de nuevo."
        )
    negocio, ya_era_parte = aceptada
    return {"tenant_id": str(negocio), "ya_era_parte": ya_era_parte}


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
        await auditar_autenticacion(deps.obtener_pool, quien, accion, metadata)

    async def login_fallido(codigo: str, error: ErrorSupabaseAuth | None) -> None:
        if isinstance(error, CredencialesInvalidas):
            _log.warning("auth_login_failed", extra={"motivo": "credenciales_invalidas"})

    async def acceso_por_invitacion(identidad: IdentidadJWT, _tenant_user_id: uuid.UUID | None) -> bool:
        # Cualquier invitación propia alcanza, aunque se haya perdido el enlace del email: desde ahí las ve y acepta.
        return bool(await listar_invitaciones(deps.obtener_pool(), identidad.user_id))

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
        acceso_por_invitacion=acceso_por_invitacion,
        quien_audita=lambda request, identidad: cuenta_con_negocio_declarado(
            identidad, request.headers.get(CABECERA_NEGOCIO)
        ),
    )
