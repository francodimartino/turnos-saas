"""Cambiar el propio email de acceso del panel: la solicitud pendiente y sus reglas (sin FastAPI).

El cambio se pide con el email nuevo, que recibe un enlace con un token de un solo uso; hasta confirmarlo no cambia
nada. En la base solo vive el hash del token (SHA-256 del token al azar, que no se puede deducir de él) y la solicitud
dura `VIGENCIA_HORAS`. Como mucho hay una solicitud sin usar por persona: pedir otra reemplaza la anterior, que deja de
valer. Cada función abre su propia transacción corta con el negocio de la sesión: la llamada a Supabase Auth y el envío
del email van siempre fuera de toda transacción.

El email nuevo nunca va a logs, eventos ni auditoría: solo existe en la solicitud y en el mensaje que se le envía.
"""

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from asyncpg.exceptions import CheckViolationError
from platform_auth import SesionDashboard
from platform_tenancy import tenant_tx

VIGENCIA_HORAS = 24  # la base admite hasta 48
LIMITE_SOLICITUDES_POR_HORA = 3
VENTANA_SOLICITUDES_SEG = 3600
LIMITE_CONFIRMACIONES_FALLIDAS = 5
VENTANA_CONFIRMACIONES_SEG = 900
MAX_LARGO_EMAIL = 254  # el mismo tope que la base
_CARACTERES_PROHIBIDOS = r"@\s\x00-\x1f\x7f-\x9f"
_EMAIL = re.compile(rf"^[^{_CARACTERES_PROHIBIDOS}]+@[^{_CARACTERES_PROHIBIDOS}]+\.[^{_CARACTERES_PROHIBIDOS}]+$")
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")

SQL_PERSONA = "select id from public.tenant_users where tenant_id = $1 and auth_user_id = $2 for update"
SQL_DESCARTAR_PENDIENTES = """
delete from public.solicitudes_cambio_email where tenant_id = $1 and tenant_user_id = $2 and usada_at is null
"""
SQL_CREAR = """
insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at)
values ($1, $2, $3, $4, now() + make_interval(hours => $5))
returning id
"""
SQL_DESCARTAR = "delete from public.solicitudes_cambio_email where tenant_id = $1 and id = $2 and usada_at is null"
SQL_BUSCAR = """
select s.id, s.email_nuevo, s.usada_at is not null as usada, s.expira_at <= now() as vencida, u.auth_user_id
from public.solicitudes_cambio_email s
join public.tenant_users u on u.tenant_id = s.tenant_id and u.id = s.tenant_user_id
where s.tenant_id = $1 and s.token_hash = $2
"""
SQL_USAR = """
update public.solicitudes_cambio_email set usada_at = now()
where tenant_id = $1 and id = $2 and usada_at is null
returning id
"""

__all__ = [
    "ClienteCambioEmail",
    "EmailInvalido",
    "ErrorSolicitudEmail",
    "PersonaInexistente",
    "SolicitudEmail",
    "SolicitudInvalida",
    "SolicitudUsada",
    "SolicitudVencida",
    "crear_solicitud",
    "descartar_solicitud",
    "generar_token",
    "hash_del_token",
    "leer_solicitud",
    "marcar_usada",
    "normalizar_email",
]


class ClienteCambioEmail(Protocol):
    """Lo que el cambio necesita de la Auth Admin API (la implementa `platform_auth.SupabaseAuthAdmin`)."""

    async def cambiar_email(self, auth_user_id: uuid.UUID, email_nuevo: str) -> None: ...


class EmailInvalido(ValueError):
    """El email nuevo no tiene un formato válido. El mensaje nunca lo repite."""


class PersonaInexistente(Exception):
    """La sesión no tiene ficha en el negocio (no debería pasar: la sesión viva ya la comprobó)."""


class ErrorSolicitudEmail(Exception):
    """Base de los rechazos de una confirmación: llevan el estado HTTP, el código estable y el motivo del evento."""

    estado = 400
    codigo = "solicitud_email_invalida"
    mensaje = "El enlace para cambiar el email no es válido."
    motivo = "solicitud_email_invalida"


class SolicitudInvalida(ErrorSolicitudEmail):
    """No existe, o no es de esta persona: las dos se responden igual para no distinguirlas."""


class SolicitudVencida(ErrorSolicitudEmail):
    codigo = "solicitud_email_vencida"
    mensaje = "El enlace para cambiar el email venció. Pedí el cambio de nuevo."
    motivo = "solicitud_email_vencida"


class SolicitudUsada(ErrorSolicitudEmail):
    codigo = "solicitud_email_usada"
    mensaje = "Ese enlace ya se usó."
    motivo = "solicitud_email_usada"


@dataclass(frozen=True)
class SolicitudEmail:
    id: uuid.UUID
    email_nuevo: str = field(repr=False)


def normalizar_email(valor: Any) -> str:
    """El email en minúsculas y sin espacios en los bordes; `EmailInvalido` si no tiene la forma que admite la base."""
    if not isinstance(valor, str):
        raise EmailInvalido("el email debe ser un texto")
    email = valor.strip().lower()
    if not 3 <= len(email) <= MAX_LARGO_EMAIL or _EMAIL.fullmatch(email) is None:
        raise EmailInvalido("el email no tiene un formato válido")
    return email


def generar_token() -> str:
    return secrets.token_urlsafe(32)


def hash_del_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def crear_solicitud(pool: Any, sesion: SesionDashboard, email_nuevo: str) -> tuple[uuid.UUID, str]:
    """Guarda la solicitud (reemplazando la pendiente de esta persona) y devuelve su id y el token, que solo existe acá.

    Dos pedidos simultáneos de la misma persona hacen fila: el candado de su ficha serializa el reemplazo."""
    token = generar_token()
    try:
        async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
            persona = await conn.fetchrow(SQL_PERSONA, sesion.tenant_id, sesion.user_id)
            if persona is None:
                raise PersonaInexistente
            await conn.execute(SQL_DESCARTAR_PENDIENTES, sesion.tenant_id, persona["id"])
            solicitud_id = await conn.fetchval(
                SQL_CREAR, sesion.tenant_id, persona["id"], email_nuevo, hash_del_token(token), VIGENCIA_HORAS
            )
    except CheckViolationError:
        # Un email que la base no admite aunque pasó el formato de acá: es dato inválido, no una falla.
        raise EmailInvalido("el email no tiene un formato válido") from None
    return solicitud_id, token


async def descartar_solicitud(pool: Any, sesion: SesionDashboard, solicitud_id: uuid.UUID) -> None:
    """Borra una solicitud que no se llegó a entregar (el email no salió)."""
    async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
        await conn.execute(SQL_DESCARTAR, sesion.tenant_id, solicitud_id)


async def leer_solicitud(pool: Any, sesion: SesionDashboard, token: str) -> SolicitudEmail:
    """La solicitud de `token` si es de esta persona y sigue vigente; si no, el rechazo que corresponde.

    El negocio de la sesión acota la búsqueda (la base lo exige): un token de otro negocio no existe para esta sesión.
    """
    if _TOKEN.fullmatch(token) is None:
        raise SolicitudInvalida
    async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
        fila = await conn.fetchrow(SQL_BUSCAR, sesion.tenant_id, hash_del_token(token))
    if fila is None or fila["auth_user_id"] != sesion.user_id:
        raise SolicitudInvalida
    if fila["usada"]:
        raise SolicitudUsada
    if fila["vencida"]:
        raise SolicitudVencida
    return SolicitudEmail(fila["id"], fila["email_nuevo"])


async def marcar_usada(pool: Any, sesion: SesionDashboard, solicitud_id: uuid.UUID) -> None:
    """Marca la solicitud como usada, una sola vez: de dos confirmaciones simultáneas solo una lo consigue.

    `SolicitudUsada` si otra se adelantó, `SolicitudVencida` si venció en el medio."""
    try:
        async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
            marcada = await conn.fetchval(SQL_USAR, sesion.tenant_id, solicitud_id)
    except CheckViolationError as e:
        if "solicitud_cambio_email_vencida" in str(e):
            raise SolicitudVencida from None
        if "solicitud_cambio_email_usada" in str(e):
            raise SolicitudUsada from None
        raise
    if marcada is None:
        raise SolicitudUsada
