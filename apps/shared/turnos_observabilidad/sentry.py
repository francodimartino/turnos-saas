"""Sentry sin datos personales (ARCHITECTURE.md §6.1): los datos viven en EE.UU."""

import copy
import re
from typing import Any

import sentry_sdk

from .pii import limpiar_valor

# Encabezados y variables del pedido que llevan la IP del cliente (`X-Forwarded-For` y `X-Real-IP` ya los oculta el SDK,
# pero no `CF-Connecting-IP`, `True-Client-IP`, `Forwarded`...). Se comparan en minúscula y con `-` o `_` indistintos.
_CLAVE_CON_IP = re.compile(
    r"(^|[-_])ip($|[-_])|forwarded|remote[-_]?addr|connecting[-_]?ip|client[-_]?ip|real[-_]?ip|true[-_]?client"
)


def _sin_ip_del_cliente(valor: Any) -> Any:
    """Quita, en cualquier nivel de `request` (encabezados, env), las claves que llevan la IP del cliente."""
    if isinstance(valor, dict):
        return {k: _sin_ip_del_cliente(v) for k, v in valor.items() if not _es_clave_con_ip(k)}
    if isinstance(valor, list | tuple):
        # Encabezados como lista de pares [nombre, valor].
        return [
            _sin_ip_del_cliente(v)
            for v in valor
            if not (isinstance(v, list | tuple) and len(v) == 2 and _es_clave_con_ip(v[0]))
        ]
    return valor


def _es_clave_con_ip(clave: Any) -> bool:
    return isinstance(clave, str) and _CLAVE_CON_IP.search(clave.lower()) is not None


def sentry_before_send(evento: Any, hint: Any = None) -> Any:
    """Copia del evento sin teléfono, nombre, channel_user_id ni cuerpos de mensajes (cualquier nivel), sin los
    encabezados del pedido que llevan la IP del cliente, y con teléfonos, emails e IPv4 dentro de textos reemplazados
    por '[filtrado]'."""
    copia = copy.deepcopy(evento)
    if isinstance(copia, dict) and "request" in copia:
        copia["request"] = _sin_ip_del_cliente(copia["request"])
    return limpiar_valor(copia)


def iniciar_sentry(dsn: str | None, servicio: str) -> bool:
    """Inicializa Sentry. Con DSN vacío no hace nada (dev/test). Devuelve si inicializó."""
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        send_default_pii=False,
        include_local_variables=False,
        before_send=sentry_before_send,
        server_name=servicio,
    )
    return True


def reportar_a_sentry(descripcion: str, **etiquetas: Any) -> None:
    """Reporta un fallo a Sentry con etiquetas (ids internos como `tenant_id`, un motivo corto), nunca datos del
    cliente: ni el texto del aviso, ni el destinatario, ni el token."""
    with sentry_sdk.new_scope() as scope:
        for clave, valor in etiquetas.items():
            scope.set_tag(clave, str(valor))
        sentry_sdk.capture_message(descripcion, level="error")
