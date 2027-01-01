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
    pertenencia cuando la cuenta confirma su email, solo si es la única vigente que tiene (disparador sobre
    `auth.users`); con varias las acepta la propia cuenta, una por una;
  - cuenta ya confirmada: la API no manda nada; quien llama le avisa por email
    (`ResultadoInvitacion.avisar_por_email`) y la propia cuenta la acepta.
Reactivar a quien estaba de baja también deja la pertenencia pendiente (lo hace la base) y se acepta igual.
Lo único que se rechaza es volver a sumar a quien en ESTE negocio está desactivado, o aceptado con la cuenta confirmada
(en los demás casos es un reintento: `creado=False`); de los demás negocios no se mira nada.

"Ya está en este negocio" se decide por el email que el negocio CONOCE (el que muestra su listado), nunca solo por la
cuenta: si no, invitar un email nuevo confirmaría que es de alguien de su equipo que lo cambió desde otro negocio.
  - El email pedido figura en una fila desactivada (retirada o dada de baja), sea de la cuenta que sea o de ninguna:
    409, se reactiva desde la lista. El email queda ocupado aunque hoy lo use otra persona.
  - Figura en una fila activa de otra cuenta: se responde por esa fila, sin llamar a la API.
  - Figura en una invitación sin cuenta: se responde por esa fila y se avisa como en una común (la API manda la
    invitación, o el aviso es por email si la cuenta ya está confirmada).
  - La cuenta del email ya tiene una fila en el negocio, pero con otro email: se crea una invitación sin cuenta (solo el
    email y el nombre, con los permisos pedidos), que responde y se lista como la de cualquier email nuevo. El aviso
    lleva a esa, y la cuenta con ese email la acepta como cualquier otra: la fila anterior queda como invitación al
    email que ya se veía. Con una fila de owner en el negocio (como esté) no la puede aceptar: vuelve por esa fila.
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
# Las filas del equipo que el negocio ve con ese email; primero la de la cuenta.
_SQL_CONOCIDAS = """
select u.id, u.auth_user_id, u.is_owner, u.is_active, u.aceptada_at is not null as aceptada
  from public.get_tenant_staff_identity($1) i
  join public.tenant_users u on u.tenant_id = $1 and u.id = i.tenant_user_id
 where pg_catalog.lower(i.email) = $2
 order by (u.auth_user_id is not distinct from $3::uuid) desc, u.is_active desc, u.created_at, u.id
"""
# reinvitar vuelve vigente esa invitación (la hora la pone la base)
_SQL_ANOTAR_ENVIO = """
update public.tenant_users set invitada_at = pg_catalog.now()
 where tenant_id = $1 and id = $2 and aceptada_at is null
"""
_SQL_ALTA_SIN_CUENTA = """
insert into public.tenant_users (tenant_id, is_owner, is_active, display_name, pending_invite_email, aceptada_at)
values ($1, false, true, $2, $3, null)
returning id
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


async def _lo_conocido(conn: Any, tenant_id: uuid.UUID, email: str, cuenta: uuid.UUID | None) -> Any:
    """La fila del equipo en la que el negocio ve ese email (activa o no), o `None`."""
    filas = await conn.fetch(_SQL_CONOCIDAS, tenant_id, email, cuenta)
    # el owner sin cuenta que dejó un alta fallida desde administración no es una invitación de este equipo
    return next((f for f in filas if f["auth_user_id"] is not None or not f["is_owner"]), None)


def _por_la_fila_conocida(fila: Any, cuenta: uuid.UUID | None, confirmada: bool = False) -> ResultadoInvitacion:
    """La respuesta a un email que el negocio ya ve en una fila que no es la de la cuenta de ese email."""
    if not fila["is_active"] or fila["aceptada"]:
        raise StaffYaEnEsteNegocio()
    # a una invitación sin cuenta la puede aceptar la cuenta de ese email; a la de otra cuenta, no
    avisar = confirmada and fila["auth_user_id"] is None
    return ResultadoInvitacion(fila["id"], cuenta or fila["auth_user_id"], creado=False, avisar_por_email=avisar)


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
        # Lo que se responde por una fila que el negocio ya ve con ese email va antes de llamar a la API: así no depende
        # de si la cuenta existe o está confirmada, ni se crea una cuenta para un email que alguien dejó.
        cuenta = await conn.fetchval(_SQL_CUENTA, email)
        conocida = await _lo_conocido(conn, sesion.tenant_id, email, cuenta)
        if conocida is not None:
            # antes de mirar los permisos: con uno inexistente la respuesta tampoco depende de quién es la fila
            if not conocida["is_active"]:
                raise StaffYaEnEsteNegocio()
            propia = cuenta is not None and conocida["auth_user_id"] == cuenta
            if not propia and conocida["auth_user_id"] is not None and set(claves) <= existentes:
                return _por_la_fila_conocida(conocida, cuenta)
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
        # antes del alta: después, la fila nueva de la cuenta ya se vería con este email
        conocida = await _lo_conocido(conn, sesion.tenant_id, email, auth_user_id)
        es_de_la_cuenta = conocida is not None and conocida["auth_user_id"] == auth_user_id
        if conocida is not None and not es_de_la_cuenta:
            respuesta = _por_la_fila_conocida(conocida, auth_user_id, cuenta_confirmada is not None)
            await conn.execute(_SQL_ANOTAR_ENVIO, sesion.tenant_id, respuesta.tenant_user_id)
            return respuesta
        fila = await conn.fetchrow(_SQL_ALTA, sesion.tenant_id, auth_user_id, nombre)
        if fila is None and not es_de_la_cuenta:
            fila = await conn.fetchrow(_SQL_ALTA_SIN_CUENTA, sesion.tenant_id, nombre, email)
        if fila is None:
            # solo choca con la fila de este mismo negocio
            existente = await conn.fetchrow(_SQL_EXISTENTE, sesion.tenant_id, auth_user_id)
            if existente is None:  # carrera: la fila ya no está
                raise ErrorInvitacion("El alta chocó con otra en curso", reintentable=True)
            if not existente["is_active"] or (cuenta_confirmada is not None and existente["aceptada"]):
                raise StaffYaEnEsteNegocio()
            avisar = cuenta_confirmada is not None
            await conn.execute(_SQL_ANOTAR_ENVIO, sesion.tenant_id, existente["id"])
            return ResultadoInvitacion(existente["id"], auth_user_id, creado=False, avisar_por_email=avisar)
        tenant_user_id = fila["id"]
        if claves:
            await conn.execute(_SQL_ASIGNAR, tenant_user_id, claves)
        await registrar(conn, "staff_invited", "tenant_user", tenant_user_id, {"permission_keys": claves})
    avisar = cuenta_confirmada is not None
    return ResultadoInvitacion(tenant_user_id, auth_user_id, creado=True, avisar_por_email=avisar)
