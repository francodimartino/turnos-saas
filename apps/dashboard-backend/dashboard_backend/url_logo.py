"""URL pública del logo del local, para que el dashboard lo muestre (ARCHITECTURE.md §2.12).

El bucket `logos` es público de solo lectura: la URL se arma sin red ni secretos con `url_publica_logo`, a partir de la
URL del proyecto Supabase (`SUPABASE_URL`) y de la ruta guardada en `tenants.settings.logo_ruta`. La ruta tiene que ser
un logo del propio negocio: la de otro negocio, o una malformada, no produce URL.

Esto es solo presentación: ante cualquier problema (sin logo, ruta inválida, URL del proyecto ausente o inválida) la URL
es `None` y la respuesta sale igual; nunca es un error del pedido.
"""

import logging
from typing import Any
from uuid import UUID

from fastapi import Request
from turnos_almacenamiento import ErrorAlmacenamiento, url_publica_logo
from turnos_dominio.settings_tenant import CLAVE_LOGO

_log = logging.getLogger("dashboard_backend.url_logo")

__all__ = ["salida_con_logo", "url_del_logo"]


def url_del_logo(url_supabase: str | None, tenant_id: UUID | None, settings: dict[str, Any]) -> str | None:
    """URL pública del logo guardado en `settings`, o `None` si no hay una válida para ese negocio."""
    ruta = settings.get(CLAVE_LOGO)
    if not url_supabase or tenant_id is None or not isinstance(ruta, str):
        return None
    try:
        return url_publica_logo(url_supabase, tenant_id, ruta)
    except ErrorAlmacenamiento as error:
        _log.warning("logo_no_disponible", extra={"error_tipo": type(error).__name__})
        return None


def salida_con_logo(request: Request, tenant_id: UUID | None, settings: dict[str, Any]) -> dict[str, Any]:
    """Cuerpo de respuesta `{settings, logo_url}`; la URL del proyecto es la de la config de la app."""
    config = getattr(request.app.state, "config", None)
    url_supabase = getattr(config, "supabase_url", None)
    return {"settings": settings, "logo_url": url_del_logo(url_supabase, tenant_id, settings)}
