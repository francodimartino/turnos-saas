"""Identidad extraída de un JWT ya verificado."""

import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any


@dataclass(frozen=True)
class IdentidadJWT:
    """Lo que dice el token (verificado en firma). Son claims: el estado vigente se lee en vivo de la base.

    El token es de la cuenta, no de un negocio: no lleva `tenant_id` (el negocio activo lo declara cada request, ver
    `IdentidadDashboard`). `tiene_negocio` dice si la cuenta tiene al menos una pertenencia vigente (es False para
    Franco o para staff desactivado) e `is_owner` si es owner en algún negocio; `aal` es None si el token no lo trae.
    `totp_en` es el instante (segundos desde la época) de la última verificación de un código TOTP que figura en el
    claim `amr` del token; None si no hay ninguna o el claim no es utilizable. `session_id` es la sesión de Supabase
    Auth a la que pertenece el token (claim `session_id`) y `expira_en` cuándo vence el token: con ellos se recuerda una
    sesión cerrada hasta que su token ya no valdría; None si el claim no está o no sirve.
    `has_mfa` es el claim que emite el Auth Hook cuando la cuenta tiene un factor TOTP verificado: esa cuenta solo opera
    con una sesión `aal2`, sea o no owner (un token sin el claim se trata como "sin factor").
    """

    user_id: uuid.UUID
    is_owner: bool
    is_platform_admin: bool
    aal: str | None
    totp_en: float | None = None
    session_id: uuid.UUID | None = None
    expira_en: float | None = None
    has_mfa: bool = False
    tiene_negocio: bool = False


@dataclass(frozen=True)
class IdentidadDashboard(IdentidadJWT):
    """La identidad de un pedido del panel: el token más el negocio que declara el header `X-Negocio-Id`.

    `negocio_pedido` es lo que mandó el cliente: NO está validado. `negocio_activo` es el negocio que ya se validó en
    vivo para este pedido (None hasta entonces); queda en `estado_pedido` (el `request.state` en el servidor), que es
    lo que comparten las identidades armadas para un mismo request.
    """

    negocio_pedido: uuid.UUID | None = None
    estado_pedido: Any = field(default_factory=SimpleNamespace, compare=False, repr=False)

    @property
    def negocio_activo(self) -> uuid.UUID | None:
        return getattr(self.estado_pedido, "negocio_activo", None)
