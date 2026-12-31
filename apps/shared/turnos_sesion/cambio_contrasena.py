"""Cambiar la propia contraseña, la misma secuencia en el panel del negocio y en el de administración
(ARCHITECTURE.md §3.6).

El backend decide quién puede pedirlo (sesión viva y segundo factor reciente) antes de llamar acá; de este módulo es lo
demás, en este orden: la política que no necesita a Supabase, la contraseña actual (con tope de intentos fallidos), que
la nueva sea distinta, la política con el contexto de la persona, el cambio, el evento, la auditoría, el aviso por email
y el cierre de las demás sesiones.

La cuenta es siempre la del token: ningún dato del cuerpo dice de quién es la contraseña que se cambia. Ni las
contraseñas ni el email van a logs, eventos o respuestas.
"""

import asyncio
import logging
import math
import weakref
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from turnos_http import error_http
from turnos_proteccion_login import LimitadorIntentos
from turnos_supabase_proxy import (
    ContrasenaDebil,
    CredencialesInvalidas,
    ErrorSupabaseAuth,
    MismaContrasena,
    SesionesNoCerradas,
    SesionExpirada,
)

from . import avisos
from .contrasenas import contexto_de_email, cumple_la_politica

_log = logging.getLogger("turnos_sesion.cambio_contrasena")

MOTIVO_CONTRASENA_CAMBIADA = "contrasena_cambiada"
MOTIVO_CONTRASENA_INCORRECTA = "contrasena_actual_incorrecta"
MOTIVO_LIMITE_INTENTOS = "limite_intentos"
MOTIVO_CONTRASENA_DEBIL = "contrasena_debil"
MOTIVO_CONTRASENA_IGUAL = "contrasena_igual_a_la_actual"
MOTIVO_SESIONES_NO_CERRADAS = "sesiones_no_cerradas"

# `registrar(motivo, ok)`: cada backend emite su evento `cambio_credenciales`.
Registrar = Callable[[str, bool], None]

# Un candado por persona mientras haya un pedido en curso: sin él, varios pedidos en paralelo consultarían el tope antes
# de que el primero registre su fallo y todos llegarían a Supabase. Las entradas se van solas cuando nadie las usa.
_CANDADOS: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


class CambiarContrasenaIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    contrasena_actual: str = Field(min_length=1, max_length=1024)
    contrasena_nueva: str = Field(min_length=1, max_length=1024)


class CambiarContrasenaOut(BaseModel):
    otras_sesiones_cerradas: bool


def _candado_de(clave: str) -> asyncio.Lock:
    candado = _CANDADOS.get(clave)
    if candado is None:
        candado = _CANDADOS[clave] = asyncio.Lock()
    return candado


def _demasiados_intentos(espera_seg: float) -> HTTPException:
    error = error_http(429, "demasiados_intentos", "Demasiados intentos. Esperá un rato antes de volver a probar.")
    error.headers = {"Retry-After": str(max(1, math.ceil(espera_seg)))}
    return error


async def confirmar_contrasena_actual(
    *,
    cliente: Any,
    acceso: str,
    contrasena: str,
    persona: str,
    topes: Sequence[tuple[LimitadorIntentos, str]],
    registrar: Registrar,
) -> None:
    """Comprueba que `contrasena` es la de quien tiene la sesión. `topes` son pares (limitador, clave): basta que uno
    esté agotado para rechazar, y cada fallo cuenta en todos. Un error de dominio si no pasa:

      - 429 `demasiados_intentos` si agotó los intentos fallidos de la ventana (sin llamar a Supabase);
      - 400 `contrasena_actual_incorrecta` si no coincide;
      - los errores de Supabase Auth (401 sesión vencida, 502 sin servicio) los traduce el manejador de la app."""
    # Consultar el tope, comprobar y registrar el fallo es una sola sección por persona: los pedidos en paralelo hacen
    # fila, así que a Supabase llegan como mucho tantos intentos como cupo quede.
    async with _candado_de(persona):
        for limitador, clave in topes:
            bloqueo = limitador.consultar(clave)
            if not bloqueo.permitido:
                registrar(MOTIVO_LIMITE_INTENTOS, False)
                raise _demasiados_intentos(bloqueo.espera_seg)
        email = await cliente.email_de_la_cuenta(acceso)
        try:
            await cliente.confirmar_contrasena(email, contrasena)
        except CredencialesInvalidas:
            for limitador, clave in topes:
                limitador.intentar(clave)
            registrar(MOTIVO_CONTRASENA_INCORRECTA, False)
            raise error_http(400, "contrasena_actual_incorrecta", "La contraseña actual no es correcta.") from None


async def _contexto(cliente: Any, acceso: str, otras: Callable[[], Awaitable[tuple[str, ...]]] | None) -> list[str]:
    """Palabras que no pueden ser la contraseña: el email (entero y por partes) y las propias del backend. De mejor
    esfuerzo: lo que no se pueda leer no suma contexto, y nunca rompe el cambio."""
    palabras: list[str] = []
    try:
        palabras += contexto_de_email(await cliente.email_de_la_cuenta(acceso))
    except ErrorSupabaseAuth:
        _log.warning("cuenta_contexto_sin_email")
    if otras is not None:
        palabras += await otras()
    return palabras


async def cambiar_contrasena(
    *,
    cliente: Any,
    correo: Any,
    acceso: str,
    datos: CambiarContrasenaIn,
    confirmar_actual: Callable[[str], Awaitable[None]],
    registrar: Registrar,
    auditar: Callable[[], Awaitable[None]],
    palabras_propias: Callable[[], Awaitable[tuple[str, ...]]] | None = None,
    aviso: str = avisos.CONTRASENA_CAMBIADA,
) -> CambiarContrasenaOut:
    """Cambia la contraseña de la cuenta del token. `correo` es el cliente de email (o `None`: no se avisa)."""
    # Lo que no necesita a Supabase se rechaza antes: la contraseña débil no gasta un intento ni un pedido.
    if not cumple_la_politica(datos.contrasena_nueva):
        registrar(MOTIVO_CONTRASENA_DEBIL, False)
        raise ContrasenaDebil()
    await confirmar_actual(datos.contrasena_actual)
    if datos.contrasena_nueva == datos.contrasena_actual:
        registrar(MOTIVO_CONTRASENA_IGUAL, False)
        raise MismaContrasena()
    # Con la persona identificada: no puede ser su email ni el resto de su contexto.
    if not cumple_la_politica(datos.contrasena_nueva, contexto=await _contexto(cliente, acceso, palabras_propias)):
        registrar(MOTIVO_CONTRASENA_DEBIL, False)
        raise ContrasenaDebil()
    try:
        await cliente.cambiar_contrasena(acceso, datos.contrasena_nueva)
    except ContrasenaDebil:
        registrar(MOTIVO_CONTRASENA_DEBIL, False)
        raise
    except MismaContrasena:
        registrar(MOTIVO_CONTRASENA_IGUAL, False)
        raise
    # Desde acá la contraseña ya cambió: el evento y la auditoría salen aunque no se puedan cerrar las otras sesiones.
    registrar(MOTIVO_CONTRASENA_CAMBIADA, True)
    await auditar()
    await avisos.avisar_al_titular(correo, cliente, acceso, aviso)
    try:
        await cliente.cerrar_otras_sesiones(acceso)
    except (SesionesNoCerradas, SesionExpirada):
        # También si la sesión venció justo acá: un 401 haría que el navegador repita el pedido con la contraseña vieja.
        _log.error("cuenta_sesiones_no_cerradas", extra={"codigo_error": SesionesNoCerradas.codigo})
        registrar(MOTIVO_SESIONES_NO_CERRADAS, False)
        raise SesionesNoCerradas() from None
    return CambiarContrasenaOut(otras_sesiones_cerradas=True)
