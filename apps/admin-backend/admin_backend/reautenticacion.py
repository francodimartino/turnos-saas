"""Reautenticación con TOTP para las acciones críticas del panel (ARCHITECTURE.md §3.6).

Tener `aal2` prueba que el admin pasó el segundo factor alguna vez en la sesión (hasta 8 horas). Para una acción que no
se deshace (dar de baja o reactivar un negocio, cambiar su owner, descartar una limpieza de Calendar, resetear el
TOTP del owner) se exige además que el último código TOTP verificado sea reciente: Supabase deja ese instante en el
claim `amr` del token (`IdentidadJWT.totp_en`) y lo renueva cada vez que se vuelve a verificar un código
(`POST /auth/mfa/verificar`, que acepta una sesión que ya es `aal2`).

Este módulo no conoce FastAPI: decide con el reloj y la ventana que recibe y lanza `ReautenticacionRequerida`; la
dependencia que la traduce a `403 reautenticacion_requerida` está en `dependencias.py`.

Reglas:
  - La ventana (`Config.reautenticacion_totp_seg`, `REAUTENTICACION_TOTP_SEG`, 300 por defecto) es inclusiva: un código
    verificado hace exactamente `ventana` segundos todavía vale; un segundo después, no.
  - Sin marca TOTP en el token (o inutilizable) no hay reautenticación: se pide, nunca se asume.
  - Una marca en el futuro más allá de `TOLERANCIA_RELOJ_SEG` (reloj desfasado o token mal formado) no vale.
"""

from platform_auth import IdentidadJWT

TOLERANCIA_RELOJ_SEG = 30


class ReautenticacionRequerida(Exception):
    """La sesión no tiene un código TOTP verificado dentro de la ventana. El mensaje no incluye datos."""


def exigir_totp_reciente(identidad: IdentidadJWT, *, ahora: float, ventana_seg: int) -> None:
    marca = identidad.totp_en
    if marca is None:
        raise ReautenticacionRequerida("Hace falta verificar un código TOTP para esta acción")
    antiguedad = ahora - marca
    if antiguedad > ventana_seg or antiguedad < -TOLERANCIA_RELOJ_SEG:
        raise ReautenticacionRequerida("El último código TOTP verificado ya no es reciente")
