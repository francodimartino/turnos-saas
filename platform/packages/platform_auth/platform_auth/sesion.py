"""Autenticación de un request: JWT verificado + estado EN VIVO + regla de MFA.

Orden de chequeos (de barato a caro, sin tocar la base si ya se puede rechazar):
  1. JWT válido                                   -> 401
  2. dashboard: claim tiene_negocio / admin: claim -> 401 / 403; dashboard: `X-Negocio-Id` UUID o ausente -> 422
  3. MFA según los claims (regla de la cuenta)     -> 403
  4. dashboard: negocio activo y lectura en vivo (tenant, pertenencia); admin: platform_admins -> 403 / 409
  5. MFA otra vez con el `is_owner` en vivo del negocio activo -> 403

El negocio activo del panel no viaja en el JWT (que es de la cuenta): lo declara cada request con `X-Negocio-Id` y se
valida en vivo. Sin el header vale la única pertenencia vigente de la cuenta; con varias es 409.

Lo que se lee del JWT es identidad. `tenants.status` (§2.2), `tenant_users.is_active/is_owner` (§2.9) y la
pertenencia a `platform_admins` se consultan en la base en cada request: una suspensión o una baja corta las
sesiones abiertas ya, no cuando expira el token. Los errores de base se propagan (500), nunca se confunden con 401/403.
"""

import uuid
from dataclasses import dataclass, fields
from types import SimpleNamespace
from typing import Any

from platform_tenancy import actor_tx, admin_tx, fijar_tenant, tenant_tx

from platform_auth.errores import (
    NegocioInvalido,
    NegocioNoDisponible,
    NegocioNoElegido,
    NoAutenticado,
    NoEsPlatformAdmin,
)
from platform_auth.identidad import IdentidadDashboard, IdentidadJWT
from platform_auth.mfa import exigir_mfa
from platform_auth.verificador import VerificadorJWT

CABECERA_NEGOCIO = "X-Negocio-Id"

# Los negocios vigentes de la cuenta del actor (función definer: la RLS no deja ver los de otros negocios).
SQL_NEGOCIOS_DE_LA_CUENTA = "select tenant_id from public.listar_negocios_de_cuenta()"
# Una sola consulta: el tenant (RLS: solo su fila) y la fila de staff de ESTE usuario en ESE tenant.
_SQL_ESTADO_DASHBOARD = """
select t.status, u.is_owner, u.is_active, u.aceptada_at is not null as aceptada
from public.tenants t
left join public.tenant_users u on u.tenant_id = t.id and u.auth_user_id = $2
where t.id = $1
"""
_SQL_ES_PLATFORM_ADMIN = "select true as existe from public.platform_admins where auth_user_id = $1"


@dataclass(frozen=True)
class SesionDashboard:
    """Sesión autorizada de staff de un tenant. `is_owner` es el valor en vivo, no el del claim."""

    user_id: uuid.UUID
    tenant_id: uuid.UUID
    is_owner: bool
    aal: str | None
    identidad: IdentidadDashboard


@dataclass(frozen=True)
class SesionAdmin:
    """Sesión autorizada de un platform admin."""

    user_id: uuid.UUID
    aal: str | None
    identidad: IdentidadJWT


def _negocio_pedido(valor: str | None) -> uuid.UUID | None:
    if valor is None:
        return None
    try:
        return uuid.UUID(valor)
    except ValueError:
        raise NegocioInvalido() from None


def identificar_dashboard(
    token: str,
    *,
    verificador: VerificadorJWT,
    enrollment: bool = False,
    negocio: str | None = None,
    estado: Any = None,
    admite_sin_negocio: bool = False,
    admite_cualquier_cuenta: bool = False,
) -> IdentidadDashboard:
    """Pasos 1 a 3 del orden de chequeos, sin tocar la base: JWT válido, `tiene_negocio`, `X-Negocio-Id` y MFA por
    claims.

    Un token inválido, vencido o de una cuenta sin negocio se rechaza acá (401) antes de tomar una conexión del pool.
    `negocio` es el valor crudo del header y `estado`, donde queda anotado el negocio una vez validado
    (`request.state`).

    `admite_sin_negocio` es solo para el segundo factor: una cuenta sin ningún negocio vigente que ya tiene un factor
    (claim `has_mfa`) lo verifica, por ejemplo para aceptar después su primera invitación.
    `admite_cualquier_cuenta` es solo para aceptar una invitación: entra cualquier cuenta, tenga o no un negocio; la
    regla de MFA se aplica igual.
    """
    verificada = verificador.verificar(token)
    sin_acceso = not verificada.tiene_negocio and not (admite_sin_negocio and verificada.has_mfa)
    if sin_acceso and not admite_cualquier_cuenta:
        # Franco, o staff desactivado: no es una sesión de dashboard.
        raise NoAutenticado()
    identidad = IdentidadDashboard(
        **{c.name: getattr(verificada, c.name) for c in fields(verificada)},
        negocio_pedido=_negocio_pedido(negocio),
        estado_pedido=SimpleNamespace() if estado is None else estado,
    )
    exigir_mfa(identidad, enrollment=enrollment)
    return identidad


def transaccion_de_sesion(pool: Any, identidad: IdentidadDashboard) -> Any:
    """La transacción en la que se resuelve y valida el negocio activo con `sesion_dashboard_en_vivo`: ya con el
    tenant si el pedido lo declara, y solo con la cuenta si no. `pool` es el de `dashboard_service`."""
    negocio = identidad.negocio_activo or identidad.negocio_pedido
    if negocio is None:
        return actor_tx(pool, identidad.user_id)
    return tenant_tx(pool, negocio, identidad.user_id)


async def _negocio_unico(conn: Any, identidad: IdentidadDashboard) -> uuid.UUID:
    """Sin header: la única pertenencia vigente de la cuenta, y deja fijado su contexto en la transacción."""
    filas = await conn.fetch(SQL_NEGOCIOS_DE_LA_CUENTA)
    if not filas:
        raise NegocioNoDisponible()
    if len(filas) > 1:
        raise NegocioNoElegido()
    negocio = filas[0]["tenant_id"]
    await fijar_tenant(conn, negocio, identidad.user_id)
    return negocio


async def sesion_dashboard_en_vivo(
    conn: Any, identidad: IdentidadDashboard, *, enrollment: bool = False
) -> SesionDashboard:
    """Pasos 4 y 5: resuelve el negocio activo del pedido y lee su estado vivo (tenant, pertenencia).

    Es el único lugar donde se decide con qué negocio opera un pedido del panel. `conn` es la de
    `transaccion_de_sesion` (la abre quien llama, así el chequeo de sesión, el de permiso y el endpoint comparten una
    sola conexión y una sola transacción). El negocio validado queda en `identidad.negocio_activo`: el resto del
    pedido vuelve a validar ese mismo.
    """
    negocio = identidad.negocio_activo or identidad.negocio_pedido or await _negocio_unico(conn, identidad)
    fila = await conn.fetchrow(_SQL_ESTADO_DASHBOARD, negocio, identidad.user_id)

    # Inexistente, ajeno, sin aceptar, desactivado o suspendido: hacia afuera es siempre lo mismo.
    if (
        fila is None
        or fila["status"] != "active"
        or fila["is_active"] is not True  # incluye "sin fila de staff" (nulo por el left join)
        or fila["aceptada"] is not True
    ):
        raise NegocioNoDisponible()

    is_owner = fila["is_owner"] is True
    exigir_mfa(identidad, enrollment=enrollment, es_owner=is_owner)
    identidad.estado_pedido.negocio_activo = negocio
    return SesionDashboard(
        user_id=identidad.user_id, tenant_id=negocio, is_owner=is_owner, aal=identidad.aal, identidad=identidad
    )


async def autenticar_dashboard(
    token: str,
    *,
    verificador: VerificadorJWT,
    pool: Any,
    enrollment: bool = False,
    negocio: str | None = None,
    estado: Any = None,
) -> SesionDashboard:
    """Autentica un request del `dashboard-backend` en su propia transacción. `pool` es el de `dashboard_service`.

    `enrollment=True` solo para el endpoint de enrollment de MFA (acepta `aal1` de owner/admin). Los endpoints con
    transacción propia del request usan `identificar_dashboard` + `transaccion_de_sesion` +
    `sesion_dashboard_en_vivo`.
    """
    identidad = identificar_dashboard(
        token, verificador=verificador, enrollment=enrollment, negocio=negocio, estado=estado
    )
    async with transaccion_de_sesion(pool, identidad) as conn:
        return await sesion_dashboard_en_vivo(conn, identidad, enrollment=enrollment)


async def autenticar_admin(
    token: str, *, verificador: VerificadorJWT, pool: Any, enrollment: bool = False
) -> SesionAdmin:
    """Autentica un request del `admin-backend`. `pool` es el del rol `platform_admin`.

    El claim `is_platform_admin` es el gate; además se confirma en vivo contra `platform_admins`, así que
    quitar a un admin corta su sesión de inmediato.
    """
    identidad = verificador.verificar(token)
    if not identidad.is_platform_admin:
        raise NoEsPlatformAdmin()
    exigir_mfa(identidad, enrollment=enrollment)

    async with admin_tx(pool, identidad.user_id) as conn:
        fila = await conn.fetchrow(_SQL_ES_PLATFORM_ADMIN, identidad.user_id)
    if fila is None:
        raise NoEsPlatformAdmin()
    return SesionAdmin(user_id=identidad.user_id, aal=identidad.aal, identidad=identidad)
