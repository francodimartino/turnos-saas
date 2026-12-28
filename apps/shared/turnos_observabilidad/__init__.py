"""Observabilidad común: logs JSON estructurados y Sentry sin PII (ARCHITECTURE.md §6.1, §6.3)."""

from .eventos_seguridad import (
    ActorEvento,
    ErrorEventoSeguridad,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    actor_de,
    actor_id_de,
    configurar_clave_eventos,
    emitir_evento_seguridad,
    fijar_id_de_pedido,
    nuevo_id_de_pedido,
)
from .logs import (
    EVENTOS_OBLIGATORIOS,
    apagar_registro_de_accesos,
    configurar_logging,
    contexto_log,
    log_evento_obligatorio,
)
from .pii import PII_CAMPOS
from .sentry import iniciar_sentry, reportar_a_sentry, sentry_before_send

__all__ = [
    "ActorEvento",
    "EVENTOS_OBLIGATORIOS",
    "ErrorEventoSeguridad",
    "PII_CAMPOS",
    "Resultado",
    "TipoEvento",
    "TipoIdentidad",
    "actor_de",
    "actor_id_de",
    "configurar_clave_eventos",
    "apagar_registro_de_accesos",
    "configurar_logging",
    "contexto_log",
    "emitir_evento_seguridad",
    "fijar_id_de_pedido",
    "iniciar_sentry",
    "log_evento_obligatorio",
    "nuevo_id_de_pedido",
    "reportar_a_sentry",
    "sentry_before_send",
]
