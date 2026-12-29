"""Recuperar la contraseña olvidada del panel: las reglas (sin FastAPI).

El enlace del email de Supabase Auth trae un `token_hash` de un solo uso y con vencimiento. Canjearlo abre una sesión de
recuperación que solo sirve para fijar la contraseña nueva:

  - El email solo no alcanza si la cuenta tiene un segundo factor verificado: antes hay que dar un código TOTP (Supabase
    tampoco deja cambiar la contraseña desde una sesión `aal1` de una cuenta con factor). Los intentos de código cuentan
    en el mismo tope por cuenta que el ingreso.
  - La contraseña pasa la misma política que el resto del panel, con el email y los nombres de los negocios de la cuenta
    como contexto (el token no dice cuál: la cuenta puede tener varios).
  - Al fijarla se cierran todas las sesiones de la cuenta, también la de recuperación: hay que volver a ingresar.

Pedir el enlace no dice nunca si la cuenta existe: `pedir_enlace` corre después de responder y no lanza.
"""

import logging
from dataclasses import dataclass
from typing import Any

from platform_auth import ErrorAuth, IdentidadJWT, VerificadorJWT
from platform_tenancy import actor_tx
from turnos_proteccion_login import LimitadorIntentos
from turnos_sesion.contrasenas import contexto_de_email, cumple_la_politica
from turnos_supabase_proxy import (
    AuthNoDisponible,
    ClienteSupabaseAuth,
    CodigoMFAInvalido,
    ContrasenaDebil,
    ErrorSupabaseAuth,
    MismaContrasena,
    SesionesNoCerradas,
    SesionExpirada,
    TokensSesion,
)

_log = logging.getLogger("dashboard_backend.recuperacion")

# Pedidos de enlace por email y hora, exista o no la cuenta (el tope por IP es el del login).
LIMITE_PEDIDOS_POR_EMAIL = 3
VENTANA_PEDIDOS_SEG = 3600
MENSAJE_CONTRASENA_DEBIL = (
    "Elegí otra contraseña: al menos 12 caracteres y como mucho 128, que no sea común, repetitiva ni una secuencia, "
    "y que no contenga tu email ni el nombre de tu negocio."
)
SQL_NOMBRES_DE_SUS_NEGOCIOS = "select nombre from public.listar_negocios_de_cuenta()"


class CodigoMFARequerido(Exception):
    status_http = 422
    codigo = "codigo_mfa_requerido"
    mensaje = "Ingresá el código de tu app de autenticación para terminar."


class DemasiadosCodigos(Exception):
    def __init__(self, espera_seg: float):
        super().__init__("demasiados códigos")
        self.espera_seg = espera_seg


@dataclass
class Canje:
    """La sesión de recuperación; el segundo factor la reemplaza por una `aal2` y hay que conservar la última.
    `identidad` es la de la cuenta, para los eventos y la auditoría de un código rechazado."""

    tokens: TokensSesion
    identidad: IdentidadJWT | None = None


@dataclass(frozen=True)
class ContrasenaFijada:
    identidad: IdentidadJWT
    email: str


async def pedir_enlace(cliente: ClienteSupabaseAuth, email: str) -> str | None:
    """Pide a Supabase el email de recuperación. Nunca lanza: devuelve el motivo de la falla, o `None`."""
    try:
        await cliente.pedir_recuperacion(email)
    except ErrorSupabaseAuth as e:
        _log.warning("recuperacion_no_enviada", extra={"codigo_error": e.codigo})
        return "no_disponible" if isinstance(e, AuthNoDisponible) else "rechazada"
    except Exception as e:  # noqa: BLE001 - corre después de responder: solo queda el tipo del error
        _log.error("recuperacion_no_enviada", extra={"error_tipo": type(e).__name__})
        return "error"
    return None


def _identidad(verificador: VerificadorJWT, tokens: TokensSesion) -> IdentidadJWT:
    try:
        return verificador.verificar(tokens.access_token)
    except ErrorAuth:
        _log.error("token_emitido_no_verifica")
        raise AuthNoDisponible() from None


async def _nombres_de_sus_negocios(pool: Any, identidad: IdentidadJWT) -> tuple[str, ...]:
    """Los nombres de los negocios de la cuenta, como contexto de la política. De mejor esfuerzo."""
    if not identidad.tiene_negocio:
        return ()
    try:
        async with actor_tx(pool, identidad.user_id) as conn:
            filas = await conn.fetch(SQL_NOMBRES_DE_SUS_NEGOCIOS)
    except Exception as e:  # noqa: BLE001 - sin ellos se aplica el resto de la política
        _log.warning("recuperacion_contexto_sin_negocio", extra={"error_tipo": type(e).__name__})
        return ()
    return tuple(fila["nombre"] for fila in filas if isinstance(fila["nombre"], str))


async def _pasar_segundo_factor(
    cliente: ClienteSupabaseAuth,
    canje: Canje,
    identidad: IdentidadJWT,
    codigo: str | None,
    intentos: LimitadorIntentos,
) -> None:
    factores = await cliente.factores_verificados(canje.tokens.access_token)
    if not factores or identidad.aal == "aal2":
        return
    if codigo is None:
        raise CodigoMFARequerido()
    cuenta = str(identidad.user_id)
    tope = intentos.intentar(cuenta)  # se reserva antes de verificar: pedidos simultáneos no pasan el tope
    if not tope.permitido:
        raise DemasiadosCodigos(tope.espera_seg)
    try:
        canje.tokens = await cliente.verificar_totp(canje.tokens.access_token, factores[0], codigo)
    except CodigoMFAInvalido:
        raise
    except BaseException:
        intentos.liberar(cuenta)  # no fue un código incorrecto: no gasta el tope
        raise
    intentos.liberar(cuenta)


async def fijar_contrasena(
    cliente: ClienteSupabaseAuth,
    verificador: VerificadorJWT,
    pool: Any,
    canje: Canje,
    nueva: str,
    codigo: str | None,
    intentos_mfa: LimitadorIntentos,
) -> ContrasenaFijada:
    """Define la contraseña nueva con la sesión de recuperación (pasando antes por el segundo factor si hay uno)."""
    identidad = canje.identidad = _identidad(verificador, canje.tokens)
    await _pasar_segundo_factor(cliente, canje, identidad, codigo, intentos_mfa)
    identidad = _identidad(verificador, canje.tokens)
    email = await cliente.email_de_la_cuenta(canje.tokens.access_token)
    contexto = (*contexto_de_email(email), *await _nombres_de_sus_negocios(pool, identidad))
    if not cumple_la_politica(nueva, contexto=contexto):
        raise ContrasenaDebil(MENSAJE_CONTRASENA_DEBIL)
    try:
        await cliente.cambiar_contrasena(canje.tokens.access_token, nueva)
    except MismaContrasena:
        # Ya es la contraseña de la cuenta: un reintento de un cambio que se aplicó y cuya respuesta se perdió.
        _log.info("recuperacion_contrasena_ya_fijada")
    return ContrasenaFijada(identidad, email)


async def cerrar_todas_las_sesiones(
    cliente: ClienteSupabaseAuth, verificador: VerificadorJWT, tokens: TokensSesion
) -> bool:
    """Cierra las demás sesiones de la cuenta y la de recuperación. `False` si las demás pueden seguir abiertas."""
    cerradas = False
    for _ in range(2):
        try:
            await cliente.cerrar_otras_sesiones(tokens.access_token)
        except (SesionesNoCerradas, SesionExpirada) as e:
            _log.error("recuperacion_sesiones_no_cerradas", extra={"codigo_error": e.codigo})
            continue
        cerradas = True
        break
    await cliente.cerrar_sesion(tokens.access_token)
    try:
        verificador.revocar(verificador.verificar(tokens.access_token))
    except ErrorAuth:
        _log.warning("recuperacion_sesion_sin_anotar")
    return cerradas
