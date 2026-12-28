"""Protección de login compartida por los backends: limitador de intentos, IP real y verificación de Turnstile.

Ver los docstrings de `limitador` (variables `LOGIN_LIMITE_*` y sus valores por defecto), `ip` (`LOGIN_IP_HEADER`,
`LOGIN_PROXIES_CONFIABLES`) y `turnstile` (`TURNSTILE_SECRET_KEY`).
"""

from .ip import ConfigIp, clave_ip, ip_real
from .limitador import (
    ClavesConocidas,
    LimitadorIntentos,
    LimitesLogin,
    ResultadoIntento,
    RitmoPorClave,
    limites_desde_entorno,
)
from .turnstile import TurnstileNoDisponible, VerificadorTurnstile

__all__ = [
    "ClavesConocidas",
    "LimitadorIntentos",
    "LimitesLogin",
    "ResultadoIntento",
    "RitmoPorClave",
    "TurnstileNoDisponible",
    "VerificadorTurnstile",
    "ConfigIp",
    "clave_ip",
    "ip_real",
    "limites_desde_entorno",
]
