"""Identidad extraída de un JWT ya verificado."""

import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class IdentidadJWT:
    """Lo que dice el token (verificado en firma). Son claims: el estado vigente se lee en vivo de la base.

    `tenant_id` es None para Franco o para staff desactivado (Auth Hook, §3.4); `aal` es None si el token no lo trae.
    `totp_en` es el instante (segundos desde la época) de la última verificación de un código TOTP que figura en el
    claim `amr` del token; None si no hay ninguna o el claim no es utilizable. `session_id` es la sesión de Supabase
    Auth a la que pertenece el token (claim `session_id`) y `expira_en` cuándo vence el token: con ellos se recuerda una
    sesión cerrada hasta que su token ya no valdría; None si el claim no está o no sirve.
    `has_mfa` es el claim que emite el Auth Hook cuando la cuenta tiene un factor TOTP verificado: esa cuenta solo opera
    con una sesión `aal2`, sea o no owner (un token sin el claim se trata como "sin factor").
    """

    user_id: uuid.UUID
    tenant_id: uuid.UUID | None
    is_owner: bool
    is_platform_admin: bool
    aal: str | None
    totp_en: float | None = None
    session_id: uuid.UUID | None = None
    expira_en: float | None = None
    has_mfa: bool = False
