"""Reautenticación con TOTP reciente, compartida por el panel de administración y el dashboard (ARCHITECTURE.md §3.6).

Tener `aal2` prueba que la persona pasó el segundo factor alguna vez en la sesión (hasta 12 horas en el dashboard, 8 en
el admin). Para una acción que no se deshace (cambiar la contraseña, dar de baja un negocio...) se exige además que el
último código TOTP verificado sea reciente: Supabase deja ese instante en el claim `amr` del token
(`IdentidadJWT.totp_en`) y lo renueva cada vez que se vuelve a verificar un código (`POST /auth/mfa/verificar`, que
acepta una sesión que ya es `aal2`).

Este módulo no conoce FastAPI: decide con el reloj y la ventana que recibe y lanza `ReautenticacionRequerida`; cada
backend la traduce a `403 reautenticacion_requerida`.

Reglas:
  - La ventana es inclusiva: un código verificado hace exactamente `ventana` segundos todavía vale; un segundo después,
    no. Por defecto `REAUTENTICACION_TOTP_DEFECTO_SEG` (300).
  - Sin marca TOTP en el token (o inutilizable) no hay reautenticación: se pide, nunca se asume.
  - Una marca en el futuro más allá de `TOLERANCIA_RELOJ_SEG` (reloj desfasado o token mal formado) no vale.
"""

from platform_auth import IdentidadJWT

REAUTENTICACION_TOTP_DEFECTO_SEG = 300
TOLERANCIA_RELOJ_SEG = 30
CODIGO_REAUTENTICACION_REQUERIDA = "reautenticacion_requerida"


class ReautenticacionRequerida(Exception):
    """La sesión no tiene un código TOTP verificado dentro de la ventana. El mensaje no incluye datos."""


def exigir_totp_reciente(identidad: IdentidadJWT, *, ahora: float, ventana_seg: int) -> None:
    marca = identidad.totp_en
    if marca is None:
        raise ReautenticacionRequerida("Hace falta verificar un código TOTP para esta acción")
    antiguedad = ahora - marca
    if antiguedad > ventana_seg or antiguedad < -TOLERANCIA_RELOJ_SEG:
        raise ReautenticacionRequerida("El último código TOTP verificado ya no es reciente")
