"""Protección de login compartida por los backends: limitador de intentos, IP real y verificación de Turnstile.

Ver los docstrings de `limitador` (variables `LOGIN_LIMITE_*` y sus valores por defecto), `ip` (`LOGIN_IP_HEADER`,
`LOGIN_PROXIES_CONFIABLES`), `simultaneos` (pedidos en curso por clave) y `turnstile` (`TURNSTILE_SECRET_KEY`).
"""

from .ip import ConfigIp, ip_real, ip_visitante
from .limitador import (
    ClavesConocidas,
    LimitadorIntentos,
    LimitesLogin,
    ResultadoIntento,
    RitmoPorClave,
    limites_desde_entorno,
)
from .simultaneos import PedidosSimultaneos
from .turnstile import TurnstileNoDisponible, VerificadorTurnstile

__all__ = [
    "ClavesConocidas",
    "LimitadorIntentos",
    "LimitesLogin",
    "PedidosSimultaneos",
    "ResultadoIntento",
    "RitmoPorClave",
    "TurnstileNoDisponible",
    "VerificadorTurnstile",
    "ConfigIp",
    "ip_real",
    "ip_visitante",
    "limites_desde_entorno",
]
