"""Clave que firma la cookie de actividad de la sesión de un backend con sesión de panel."""

import secrets
from collections.abc import Mapping

from .parsers import ConfigInvalida
from .tls_base import es_produccion

VARIABLE = "SESION_ACTIVIDAD_CLAVE"
LARGO_MINIMO = 32


def clave_de_actividad(entorno: Mapping[str, str]) -> str:
    """`SESION_ACTIVIDAD_CLAVE` (al menos 32 caracteres). En producción es obligatoria; en desarrollo, si falta, se
    genera una al azar para este proceso (las sesiones no sobreviven a un reinicio)."""
    valor = (entorno.get(VARIABLE) or "").strip()
    if not valor:
        if es_produccion(entorno):
            raise ConfigInvalida(f"Falta la variable de entorno {VARIABLE}")
        return secrets.token_urlsafe(LARGO_MINIMO)
    if len(valor) < LARGO_MINIMO:
        raise ConfigInvalida(f"{VARIABLE} debe tener al menos {LARGO_MINIMO} caracteres")
    return valor
