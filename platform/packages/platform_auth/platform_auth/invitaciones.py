"""Alta de staff por invitación de Supabase Auth (§2.9).

El backend es el proxy de la Auth Admin API: el navegador nunca habla con Supabase. `invitar_staff` depende de la
interfaz `ClienteAuthAdmin` (§1.6), no del SDK ni de una URL; `SupabaseAuthAdmin` (`auth_admin.py`) es la
implementación sobre HTTP.

Orden y consistencia: primero se valida todo lo que puede fallar sin efectos (owner vivo, permisos, email), después se
llama a la API y recién entonces se escribe el `tenant_user`, sus permisos y el audit en UNA transacción. Así:
  - si la API falla no queda ninguna fila (nunca un `tenant_user` huérfano) y el error dice si conviene reintentar;
  - si la API anduvo y la base falló, el reintento recibe la misma cuenta de Auth (la invitación a una cuenta aún no
    confirmada es idempotente) y `tenant_users` es único por (negocio, cuenta): no se duplica nada;
  - reintentar una invitación ya completada devuelve `creado=False` y no toca los permisos existentes (cambiarlos es
    otra operación, de owner).

La misma cuenta puede ser staff de varios negocios, cada uno con su propia fila, permisos y nombre (`display_name`, que
se guarda en toda alta para que un negocio nunca vea el nombre que cargó otro):
La pertenencia nace siempre pendiente (`aceptada_at` nulo, sin acceso), tenga o no cuenta el email: quien invita no
puede distinguir los dos casos. Lo que cambia es cómo se entera la persona y cómo se acepta:
  - cuenta nueva, o que nunca confirmó: la API manda (o reenvía) la invitación de Supabase y la base acepta la
    pertenencia cuando la cuenta confirma su email (disparador sobre `auth.users`);
  - cuenta ya confirmada: la API no manda nada; quien llama le avisa por email
    (`ResultadoInvitacion.avisar_por_email`) y la propia cuenta la acepta.
Reactivar a quien estaba de baja también deja la pertenencia pendiente (lo hace la base) y se acepta igual.
Lo único que se rechaza es volver a sumar a quien en ESTE negocio está desactivado, o aceptado con la cuenta confirmada
(en los demás casos es un reintento: `creado=False`); de los demás negocios no se mira nada.
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from platform_audit import registrar
from platform_tenancy import tenant_tx

from platform_auth.auth_admin import ErrorInvitacion
from platform_auth.errores import ErrorAuth
from platform_auth.permisos import verificar_owner_vivo
from platform_auth.sesion import SesionDashboard

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+$")
_NOMBRE_MAX = 120


class EmailInvalido(ValueError):
    """El email de la invitación no tiene forma de email."""


class NombreInvalido(ValueError):
    """El nombre de la persona invitada falta o no es válido. El mensaje nunca repite el valor recibido."""


class PermisoDesconocido(ValueError):
    """Se pidió un `permission_key` que no existe en `permissions`. El mensaje nombra la clave."""


class StaffYaEnEsteNegocio(ErrorAuth):
    """409: esa persona ya está en este negocio (aceptada y con la cuenta confirmada, o desactivada)."""

    status_code = 409
    codigo = "staff_ya_en_este_negocio"
    mensaje = "Esa persona ya es parte de tu equipo. Si está desactivada, reactivala desde la lista."


class ClienteAuthAdmin(Protocol):
    """Lo que `platform_auth` necesita de la Auth Admin API. Implementable sin Supabase."""

    async def invitar_por_email(self, email: str, nombre: str | None = None) -> uuid.UUID:
        """Crea (o reutiliza, si aún no confirmó) la cuenta, envía la invitación y devuelve su id.

        `nombre` viaja como user metadata `full_name` (lo lee `public.get_tenant_staff_identity`).
        """
        ...

    async def email_de_usuario(self, auth_user_id: uuid.UUID) -> str | None:
        """El email de acceso de la cuenta, o `None` si no se puede saber. Nunca lanza."""
        ...


@dataclass(frozen=True)
class ResultadoInvitacion:
    tenant_user_id: uuid.UUID
    auth_user_id: uuid.UUID
    creado: bool  # False: ya existía en este tenant (reintento)
    # la cuenta ya estaba confirmada y no aceptó: Supabase no le manda nada, el aviso lo manda quien llama
    avisar_por_email: bool = False


_SQL_PERMISOS = "select key from public.permissions"
_SQL_CUENTA = "select public.buscar_cuenta_por_email($1)"
# El mismo lock por cuenta que toma la purga de un negocio: sin él podría tomar esta cuenta por exclusiva del que
# está purgando y eliminarla mientras se la vincula acá.
_SQL_BLOQUEAR_CUENTA = (
    "select pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || $1::uuid::text, 0))"
)
_SQL_ALTA = """
insert into public.tenant_users (tenant_id, auth_user_id, is_owner, is_active, display_name, aceptada_at)
values ($1, $2, false, true, $3, null)
on conflict (tenant_id, auth_user_id) do nothing
returning id
"""
_SQL_EXISTENTE = """
select id, is_active, aceptada_at is not null as aceptada from public.tenant_users
where tenant_id = $1 and auth_user_id = $2
"""
_SQL_ASIGNAR = """
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
select $1::uuid, unnest($2::text[])
on conflict do nothing
"""


def _normalizar_email(email: Any) -> str:
    if not isinstance(email, str):
        raise EmailInvalido("el email debe ser un texto")
    limpio = email.strip().lower()
    if len(limpio) > 254 or not _EMAIL.match(limpio):
        raise EmailInvalido("el email no tiene formato válido")
    return limpio


def normalizar_nombre(nombre: Any) -> str:
    """Nombre completo de una persona: texto de 1 a 120 caracteres, espacios colapsados, sin caracteres de control.

    El mensaje de error nunca incluye el valor recibido (es un dato personal).
    """
    if not isinstance(nombre, str):
        raise NombreInvalido("el nombre es obligatorio")
    limpio = " ".join(nombre.split())
    if not limpio:
        raise NombreInvalido("el nombre es obligatorio")
    if len(limpio) > _NOMBRE_MAX:
        raise NombreInvalido(f"el nombre no puede superar {_NOMBRE_MAX} caracteres")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in limpio):
        raise NombreInvalido("el nombre tiene caracteres no permitidos")
    return limpio


async def invitar_staff(
    email: str,
    permisos: list[str] | tuple[str, ...],
    *,
    nombre: str,
    sesion: SesionDashboard,
    pool: Any,
    cliente: ClienteAuthAdmin,
) -> ResultadoInvitacion:
    """El owner (en vivo) invita a `email` como staff de su tenant con el set `permisos` (§2.9).

    `pool` es el de `dashboard_service`; `cliente` la Auth Admin API. Errores: `NoEsOwner`/`StaffInactivo` (403),
    `EmailInvalido`/`NombreInvalido`/`PermisoDesconocido` (datos), `ErrorInvitacion` (la API; mirar `reintentable`),
    `StaffYaEnEsteNegocio` (409).
    """
    email = _normalizar_email(email)
    nombre = normalizar_nombre(nombre)
    if isinstance(permisos, str):
        raise TypeError("permisos debe ser una lista de claves, no un texto")
    claves = sorted(set(permisos))

    # 1) Todo lo que puede rechazarse sin efectos, antes de llamar a la API.
    async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
        await verificar_owner_vivo(conn, sesion)
        existentes = {fila["key"] for fila in await conn.fetch(_SQL_PERMISOS)}
        # Una persona desactivada en este negocio es 409 antes de llamar a la API: así la respuesta no depende de si su
        # cuenta está confirmada.
        cuenta = await conn.fetchval(_SQL_CUENTA, email)
        if cuenta is not None:
            previa = await conn.fetchrow(_SQL_EXISTENTE, sesion.tenant_id, cuenta)
            if previa is not None and not previa["is_active"]:
                raise StaffYaEnEsteNegocio()
    desconocidos = [c for c in claves if c not in existentes]
    if desconocidos:
        raise PermisoDesconocido(f"permission_key inexistente: {desconocidos}")

    # 2) La API crea la cuenta de Auth (o reutiliza la que nunca confirmó) y manda el mail. Si la cuenta ya está
    # confirmada no manda nada y lo dice. Ante cualquier otro fallo no hay nada que deshacer.
    cuenta_confirmada: ErrorInvitacion | None = None
    auth_user_id: uuid.UUID  # con la cuenta ya confirmada se conoce recién al buscarla, abajo
    try:
        auth_user_id = await cliente.invitar_por_email(email, nombre)
    except ErrorInvitacion as e:
        if not e.cuenta_existente:
            raise
        cuenta_confirmada = e

    # 3) Una transacción: owner vivo de nuevo, alta, permisos y audit.
    async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
        await verificar_owner_vivo(conn, sesion)
        if cuenta_confirmada is not None:
            auth_user_id = await conn.fetchval(_SQL_CUENTA, email)
            if auth_user_id is None:
                raise cuenta_confirmada
        await conn.execute(_SQL_BLOQUEAR_CUENTA, auth_user_id)
        fila = await conn.fetchrow(_SQL_ALTA, sesion.tenant_id, auth_user_id, nombre)
        if fila is None:
            # solo choca con la fila de este mismo negocio
            existente = await conn.fetchrow(_SQL_EXISTENTE, sesion.tenant_id, auth_user_id)
            if existente is None:  # carrera: la fila ya no está
                raise ErrorInvitacion("El alta chocó con otra en curso", reintentable=True)
            if not existente["is_active"] or (cuenta_confirmada is not None and existente["aceptada"]):
                raise StaffYaEnEsteNegocio()
            avisar = cuenta_confirmada is not None
            return ResultadoInvitacion(existente["id"], auth_user_id, creado=False, avisar_por_email=avisar)
        tenant_user_id = fila["id"]
        if claves:
            await conn.execute(_SQL_ASIGNAR, tenant_user_id, claves)
        await registrar(conn, "staff_invited", "tenant_user", tenant_user_id, {"permission_keys": claves})
    avisar = cuenta_confirmada is not None
    return ResultadoInvitacion(tenant_user_id, auth_user_id, creado=True, avisar_por_email=avisar)
