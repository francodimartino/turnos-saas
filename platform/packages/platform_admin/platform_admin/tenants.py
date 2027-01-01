"""create_tenant, reenvío de invitación, ciclo de vida y lectura de tenants (ARCHITECTURE.md §2.2, §2.11).

Todo corre con el rol `platform_admin` (pool de ese rol) dentro de `admin_tx`, sin contexto de tenant: las
policies explícitas `to platform_admin` y los grants son el límite real. Cada acción escribe `audit_log`
(el actor_type 'platform_admin' lo deriva la base del rol de la conexión) en la misma transacción que el cambio.
Las transiciones de `tenants.status` las hace cumplir un trigger de la base; acá se validan antes para devolver
un error de dominio claro, y si el trigger igual rechaza (carrera), también se traduce.

El slug del alta no puede ser un nombre reservado (`slugs_reservados`): `DatosTenantInvalidos`, antes de tocar
la base. Tampoco el slug anterior, aún vigente, de otro negocio: ese choque lo detecta un trigger de la base
(`unique_violation`) y sale como `SlugEnUso`, igual que un slug duplicado.

Un negocio en `purging` o `purged` no admite reenviar la invitación (ni cargar una credencial): lo que se guardara
ahí ya no lo limpiaría la purga.

Invitación del owner (alta y reenvío): siempre se le pide a la Auth Admin API, y su respuesta decide. Sin cuenta, o
con una que nunca confirmó su email, manda la invitación de Supabase. Con la cuenta ya confirmada no manda nada y lo
dice: se la vincula igual y quien llama le avisa que se le sumó un negocio.

`create_tenant` no pasa por el chequeo de escalación de privilegios de platform_auth (§2.9): es otro code path.
"""

import json
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from platform_audit import registrar
from platform_tenancy import admin_tx

from platform_admin.auth_admin import ClienteAuthAdmin
from platform_admin.cambio_slug import validar_slug
from platform_admin.errores import (
    DatosTenantInvalidos,
    ErrorInvitacion,
    InvitacionNoPendiente,
    PurgaEnCurso,
    SlugEnUso,
    TenantNoEncontrado,
    TransicionInvalida,
)

_log = logging.getLogger("platform_admin.tenants")

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_NOMBRE_MAX = 120
_CAMPOS_ALTA = frozenset({"name", "slug", "settings"})
_ESTADOS = frozenset({"active", "suspended", "inactive", "purging", "purged"})

_UNIQUE_VIOLATION = "23505"
_CHECK_VIOLATION = "23514"

INVITE_OK = "ok"
INVITE_PENDIENTE = "invite_pendiente"

# acción -> (auditoría, estados de origen válidos, estado destino)
_TRANSICIONES = {
    "suspender": ("tenant_suspend", frozenset({"active"}), "suspended"),
    "levantar_suspension": ("tenant_unsuspend", frozenset({"suspended"}), "active"),
    "dar_de_baja": ("tenant_deactivate", frozenset({"active", "suspended"}), "inactive"),
    "reactivar": ("tenant_reactivate", frozenset({"inactive"}), "active"),
}


@dataclass(frozen=True)
class ResultadoAlta:
    tenant_id: uuid.UUID
    owner_id: uuid.UUID
    estado: str  # INVITE_OK | INVITE_PENDIENTE
    # Email al que avisarle que se le sumó un negocio (su cuenta ya estaba confirmada y no hay invitación), o None.
    avisar_a: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ResultadoInvitacion:
    tenant_id: uuid.UUID
    estado: str  # INVITE_OK | INVITE_PENDIENTE
    avisar_a: str | None = field(default=None, repr=False)  # como en `ResultadoAlta`


@dataclass(frozen=True)
class TenantAdmin:
    id: uuid.UUID
    name: str
    slug: str
    plan: str
    status: str
    deactivated_at: datetime | None
    paid_until: date | None
    created_at: datetime
    invitacion_pendiente: bool
    owner_email: str | None  # de `get_tenant_staff_identity`: cuenta vinculada o email de la invitación pendiente
    owner_nombre: str | None  # `full_name` de la cuenta; null mientras no vincule la cuenta


@dataclass(frozen=True)
class OwnerDelNegocio:
    usuario_id: uuid.UUID  # `tenant_users.id`: es el `usuario_id` que acepta el reset del TOTP
    nombre: str | None
    email: str | None
    tiene_cuenta: bool  # false mientras la invitación sigue pendiente: no hay factor que resetear


def _sqlstate(exc: BaseException) -> str | None:
    return getattr(exc, "sqlstate", None)


def _validar_nombre_persona(nombre: Any) -> str:
    """Nombre completo de una persona: 1 a 120 caracteres, espacios colapsados, sin caracteres de control.

    El mensaje nunca incluye el valor recibido (dato personal).
    """
    if not isinstance(nombre, str):
        raise DatosTenantInvalidos("owner_nombre es obligatorio")
    limpio = " ".join(nombre.split())
    if not limpio:
        raise DatosTenantInvalidos("owner_nombre es obligatorio")
    if len(limpio) > _NOMBRE_MAX:
        raise DatosTenantInvalidos(f"owner_nombre no puede superar {_NOMBRE_MAX} caracteres")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in limpio):
        raise DatosTenantInvalidos("owner_nombre tiene caracteres no permitidos")
    return limpio


def _validar_alta(tenant_data: Any, owner_email: Any) -> tuple[str, str, dict]:
    if not isinstance(tenant_data, dict):
        raise DatosTenantInvalidos("tenant_data debe ser un objeto")
    desconocidos = set(tenant_data) - _CAMPOS_ALTA
    if desconocidos:
        # status/plan/deactivated_at... no se aceptan del input: el alta siempre nace 'active' y 'pilot'.
        raise DatosTenantInvalidos(f"Campos no permitidos en el alta: {sorted(map(str, desconocidos))}")
    nombre = tenant_data.get("name")
    if not isinstance(nombre, str) or not nombre.strip():
        raise DatosTenantInvalidos("name es obligatorio")
    if "\x00" in nombre:  # Postgres no guarda NUL en un text: sin esto sería un 500
        raise DatosTenantInvalidos("name tiene caracteres no permitidos")
    slug = tenant_data.get("slug")
    slug = validar_slug(slug)  # SlugInvalido / SlugReservado son DatosTenantInvalidos
    settings = tenant_data.get("settings", {})
    if not isinstance(settings, dict):
        raise DatosTenantInvalidos("settings debe ser un objeto")
    if not isinstance(owner_email, str) or not _EMAIL.fullmatch(owner_email):
        raise DatosTenantInvalidos("owner_email no es un email válido")
    return nombre.strip(), slug, settings


async def exigir_sin_purga(conn: Any, tenant_id: Any, accion: str) -> None:
    """Rechaza un negocio en purga o purgado (`PurgaEnCurso` / `TransicionInvalida`).

    Bloquea la fila hasta el final de la transacción: la purga no puede empezar entre este chequeo y lo que se escriba.
    Un negocio que no existe pasa: lo informa quien llama.
    """
    estado = await conn.fetchval("select status from public.tenants where id = $1 for update", tenant_id)
    if estado == "purging":
        raise PurgaEnCurso(accion)
    if estado == "purged":
        raise TransicionInvalida(accion, estado)


async def _cuenta_a_descartar(
    conn: Any, owner_email: str, previa: uuid.UUID | None, respuesta: uuid.UUID | Exception
) -> uuid.UUID | None:
    """La cuenta que creó una invitación que ya no se va a vincular, o None si no hay que borrar ninguna.

    No se borra una cuenta que ya existía antes de la llamada ni una que algún negocio tenga vinculada. Si la llamada
    falló, se mira igual si la cuenta quedó creada.
    """
    if previa is not None:
        return None
    cuenta = await _buscar_cuenta(conn, owner_email) if isinstance(respuesta, Exception) else respuesta
    if cuenta is None:
        return None
    # El mismo lock por cuenta que toman la vinculación y la purga.
    await conn.execute(
        "select pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || $1::uuid::text, 0))",
        cuenta,
    )
    if await conn.fetchval("select 1 from public.tenant_users where auth_user_id = $1 limit 1", cuenta):
        return None
    return cuenta


async def _guardar_invite_fallido(
    conn: Any, tenant_id: uuid.UUID, owner_id: uuid.UUID, owner_email: str, owner_nombre: str | None, exc: Exception
) -> None:
    """El invite falló: email y nombre quedan guardados para reintentar (los anula un trigger al vincular la cuenta).

    Nunca van al audit.
    """
    await conn.execute(
        "update public.tenant_users set pending_invite_email = $2, pending_invite_name = $3 "
        "where id = $1 and auth_user_id is null",
        owner_id,
        owner_email,
        owner_nombre,
    )
    await registrar(
        conn, "tenant_invite_failed", "tenant_users", owner_id, {"motivo": type(exc).__name__}, tenant_id=tenant_id
    )


async def _buscar_cuenta(conn: Any, owner_email: str) -> uuid.UUID | None:
    """El id de la cuenta de Auth de ese email (sin distinguir mayúsculas), o None."""
    return await conn.fetchval("select public.buscar_cuenta_por_email($1)", owner_email)


async def _vincular_owner(
    conn: Any, tenant_id: uuid.UUID, owner_id: uuid.UUID, auth_user_id: uuid.UUID, owner_nombre: str | None
) -> None:
    """Vincula la cuenta al owner, ya aceptada (el alta la hace el admin de la plataforma), con su nombre en el negocio.

    La auditoría es la misma para una cuenta nueva y para una que ya existía: nada de lo que queda en el negocio dice
    si la cuenta pertenece a otro.
    """
    # El mismo lock por cuenta que toma la purga: sin él, la purga de otro negocio podría tomar esta cuenta por
    # exclusiva y eliminarla mientras se la vincula acá.
    await conn.execute(
        "select pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('cuenta_staff:' || $1::uuid::text, 0))",
        auth_user_id,
    )
    try:
        await conn.execute(
            "update public.tenant_users set auth_user_id = $2, aceptada_at = now(), "
            "display_name = coalesce($3, pending_invite_name, display_name) "
            "where id = $1 and auth_user_id is null",
            owner_id,
            auth_user_id,
            owner_nombre,
        )
    except Exception as exc:
        if _sqlstate(exc) == _UNIQUE_VIOLATION:  # unique (tenant_id, auth_user_id): ya tiene otra fila en este negocio
            raise InvitacionNoPendiente("Ese email ya es parte del equipo de este negocio") from None
        raise
    await registrar(conn, "tenant_invite_sent", "tenant_users", owner_id, tenant_id=tenant_id)


async def _invitar(cliente: ClienteAuthAdmin, owner_email: str, owner_nombre: str | None) -> uuid.UUID | Exception:
    """La llamada a la Auth Admin API: el id de la cuenta invitada, o el fallo (red, 4xx/5xx o cuenta ya confirmada).

    El nombre viaja como user metadata. No toca la base ni lanza: el resultado lo registra `_registrar_invitacion`.
    """
    try:
        return await cliente.invitar(owner_email, owner_nombre)
    except Exception as exc:  # ningún fallo del cliente revierte lo ya hecho
        return exc


async def _registrar_invitacion(
    conn: Any,
    tenant_id: uuid.UUID,
    owner_id: uuid.UUID,
    owner_email: str,
    owner_nombre: str | None,
    respuesta: uuid.UUID | Exception,
) -> tuple[str, str | None]:
    """Deja en la base lo que respondió la API. Devuelve el estado y el email al que hay que avisarle, o None.

    Con la invitación enviada, o con la cuenta ya confirmada, se vincula la cuenta al owner. Cualquier otro fallo deja
    la invitación pendiente, sin vincular, para que se la pueda reenviar.
    """
    if not isinstance(respuesta, Exception):
        await _vincular_owner(conn, tenant_id, owner_id, respuesta, owner_nombre)
        return INVITE_OK, None
    if isinstance(respuesta, ErrorInvitacion) and respuesta.cuenta_existente:
        cuenta = await _buscar_cuenta(conn, owner_email)
        if cuenta is not None:
            await _vincular_owner(conn, tenant_id, owner_id, cuenta, owner_nombre)
            return INVITE_OK, owner_email
    await _guardar_invite_fallido(conn, tenant_id, owner_id, owner_email, owner_nombre, respuesta)
    return INVITE_PENDIENTE, None


async def _invitar_en_alta(
    conn: Any,
    cliente: ClienteAuthAdmin,
    tenant_id: uuid.UUID,
    owner_id: uuid.UUID,
    owner_email: str,
    owner_nombre: str,
) -> tuple[str, str | None]:
    """Paso 2 del alta, en la misma transacción que el paso 1. Un fallo del invite no revierte nada."""
    respuesta = await _invitar(cliente, owner_email, owner_nombre)
    return await _registrar_invitacion(conn, tenant_id, owner_id, owner_email, owner_nombre, respuesta)


async def create_tenant(
    pool: Any,
    cliente_auth: ClienteAuthAdmin,
    tenant_data: dict,
    owner_email: str,
    *,
    owner_nombre: str,
    actor_id: Any,
) -> ResultadoAlta:
    """Alta de un tenant en dos pasos dentro de UNA transacción (§2.2).

    1) Se crea el tenant y su primer `tenant_user` (`is_owner=true`, sin cuenta todavía).
    2) Se invita a `owner_email` por la Auth Admin API y se vincula la cuenta. Un email sin cuenta, o con una que
       nunca confirmó, recibe la invitación de Supabase. Con la cuenta ya confirmada la API no manda nada: se la vincula
       igual y el resultado trae `avisar_a`, para que quien llama le mande el email de que se le sumó un negocio.
    En todos los casos el owner queda con `aceptada_at` (sin él no puede entrar) y `owner_nombre` como su nombre en este
    negocio. Lo que la cuenta tenga en otros negocios, incluida una invitación pendiente, no cambia nada acá.
    Un slug reservado es `DatosTenantInvalidos`; uno ya usado, o anterior y aún vigente de otro negocio, es
    `SlugEnUso` (409); en ambos casos no se invita a nadie.
    Si el invite falla (red, 4xx/5xx), el tenant y el owner quedan creados, sin cuenta vinculada, y el estado devuelto
    es `invite_pendiente` (se reintenta con `reenviar_invitacion`). Vale aunque la cuenta ya esté confirmada: sin
    respuesta de la API no se sabe. El email y el nombre se guardan en `tenant_users.pending_invite_email` /
    `pending_invite_name` (los anula la base al vincular la cuenta); nunca van al audit ni a logs (PII).

    `owner_nombre` (obligatorio) es el nombre completo del owner: viaja a la Auth Admin API como user metadata
    `full_name` y se lee después con `public.get_tenant_staff_identity` (que devuelve el pendiente mientras la cuenta
    no existe). Nunca va al audit ni a logs.
    """
    nombre, slug, settings = _validar_alta(tenant_data, owner_email)
    owner_nombre = _validar_nombre_persona(owner_nombre)
    async with admin_tx(pool, actor_id) as conn:
        try:
            tenant_id = await conn.fetchval(
                "insert into public.tenants (name, slug, settings) values ($1, $2, $3::jsonb) returning id",
                nombre,
                slug,
                json.dumps(settings),
            )
        except Exception as exc:
            if _sqlstate(exc) == _UNIQUE_VIOLATION:
                raise SlugEnUso("Ya existe un tenant con ese slug") from None
            raise
        owner_id = await conn.fetchval(
            "insert into public.tenant_users (tenant_id, is_owner, aceptada_at) values ($1, true, now()) returning id",
            tenant_id,
        )
        await registrar(conn, "tenant_create", "tenants", tenant_id, {"slug": slug}, tenant_id=tenant_id)
        estado, avisar_a = await _invitar_en_alta(conn, cliente_auth, tenant_id, owner_id, owner_email, owner_nombre)
    return ResultadoAlta(tenant_id=tenant_id, owner_id=owner_id, estado=estado, avisar_a=avisar_a)


async def reenviar_invitacion(
    pool: Any,
    cliente_auth: ClienteAuthAdmin,
    tenant_id: Any,
    owner_email: str | None = None,
    *,
    owner_nombre: str | None = None,
    actor_id: Any,
) -> ResultadoInvitacion:
    """Reintenta la invitación del owner de un tenant cuyo invite falló.

    Trata la cuenta igual que el alta: sin confirmar (o sin cuenta) sale la invitación de Supabase; ya confirmada,
    se la vincula y el resultado trae `avisar_a`. La API se llama fuera de toda transacción.

    Usa el email guardado en `pending_invite_email`; si se pasa `owner_email` explícito (para corregirlo),
    reemplaza al guardado. Sin email guardado ni explícito, o con el owner ya vinculado, es `InvitacionNoPendiente`.

    `owner_nombre` es opcional: sin él se usa el guardado en `pending_invite_name`; si se pasa, lo reemplaza.

    Con el negocio en `purging` (`PurgaEnCurso`) o `purged` (`TransicionInvalida`) no se llama a la API. Si la purga
    empieza durante la llamada, no se guarda nada y la cuenta que la invitación haya creado se elimina.
    """
    if owner_nombre is not None:
        owner_nombre = _validar_nombre_persona(owner_nombre)
    if owner_email is not None and (not isinstance(owner_email, str) or not _EMAIL.fullmatch(owner_email)):
        raise DatosTenantInvalidos("owner_email no es un email válido")
    accion = "reenviar la invitación en"
    async with admin_tx(pool, actor_id) as conn:
        await exigir_sin_purga(conn, tenant_id, accion)
        owner = await conn.fetchrow(
            "select id, auth_user_id, pending_invite_email, pending_invite_name from public.tenant_users "
            "where tenant_id = $1 and is_owner order by created_at, id limit 1",
            tenant_id,
        )
        if owner is None:
            raise TenantNoEncontrado("El tenant no existe o no tiene owner")
        if owner["auth_user_id"] is not None:
            raise InvitacionNoPendiente("El owner ya tiene cuenta: no hay invitación pendiente")
        email = owner_email or owner["pending_invite_email"]
        if not email:
            raise InvitacionNoPendiente("No hay un email de invitación guardado: pasá el email del owner")
        nombre = owner_nombre or owner["pending_invite_name"]
        previa = await _buscar_cuenta(conn, email)
    respuesta = await _invitar(cliente_auth, email, nombre)
    rechazo: TransicionInvalida | None = None
    async with admin_tx(pool, actor_id) as conn:
        try:
            await exigir_sin_purga(conn, tenant_id, accion)
        except TransicionInvalida as exc:
            rechazo = exc
            sobrante = await _cuenta_a_descartar(conn, email, previa, respuesta)
        else:
            estado, avisar_a = await _registrar_invitacion(conn, tenant_id, owner["id"], email, nombre, respuesta)
    if rechazo is not None:
        if sobrante is not None:
            try:
                await cliente_auth.eliminar_usuario(sobrante)
            except Exception as exc:
                _log.error(
                    "reenvio_cuenta_sin_borrar",
                    extra={"tenant_id": str(tenant_id), "error_tipo": type(exc).__name__},
                )
        raise rechazo
    return ResultadoInvitacion(tenant_id=tenant_id, estado=estado, avisar_a=avisar_a)


async def _cambiar_estado(pool: Any, tenant_id: Any, accion: str, actor_id: Any) -> None:
    auditoria, origenes, destino = _TRANSICIONES[accion]
    desde: str | None = None
    try:
        async with admin_tx(pool, actor_id) as conn:
            # for update: serializa dos acciones concurrentes sobre el mismo tenant
            desde = await conn.fetchval("select status from public.tenants where id = $1 for update", tenant_id)
            if desde is None:
                raise TenantNoEncontrado("El tenant no existe")
            if desde == "purging":
                raise PurgaEnCurso(accion)
            if desde not in origenes:
                raise TransicionInvalida(accion, desde)
            # deactivated_at lo maneja el trigger: arranca el reloj al pasar a inactive y lo limpia al volver
            await conn.execute("update public.tenants set status = $2 where id = $1", tenant_id, destino)
            await registrar(
                conn, auditoria, "tenants", tenant_id, {"desde": desde, "hasta": destino}, tenant_id=tenant_id
            )
    except (TenantNoEncontrado, TransicionInvalida):
        raise
    except Exception as exc:
        if _sqlstate(exc) == _CHECK_VIOLATION:
            raise TransicionInvalida(accion, desde) from None
        raise


async def suspender(pool: Any, tenant_id: Any, *, actor_id: Any) -> None:
    """active -> suspended (contención de un incidente: no arranca el reloj de purga)."""
    await _cambiar_estado(pool, tenant_id, "suspender", actor_id)


async def levantar_suspension(pool: Any, tenant_id: Any, *, actor_id: Any) -> None:
    """suspended -> active."""
    await _cambiar_estado(pool, tenant_id, "levantar_suspension", actor_id)


async def dar_de_baja(pool: Any, tenant_id: Any, *, actor_id: Any) -> None:
    """active/suspended -> inactive (arranca el período de gracia: `deactivated_at = now()`)."""
    await _cambiar_estado(pool, tenant_id, "dar_de_baja", actor_id)


async def reactivar(pool: Any, tenant_id: Any, *, actor_id: Any) -> None:
    """inactive -> active, dentro del período de gracia. Un `purging` (`PurgaEnCurso`) o `purged` se rechaza."""
    await _cambiar_estado(pool, tenant_id, "reactivar", actor_id)


_SELECT_TENANTS = """
select t.id, t.name, t.slug, t.plan, t.status, t.deactivated_at, t.paid_until, t.created_at,
       exists (
         select 1 from public.tenant_users u
          where u.tenant_id = t.id and u.is_owner and u.auth_user_id is null
       ) as invitacion_pendiente,
       o.email as owner_email,
       o.nombre as owner_nombre
  from public.tenants t
  left join lateral (
    -- identidad del primer owner del tenant (nombre y email viven en auth.users: se leen con la función definer)
    select i.email, i.nombre
      from public.tenant_users u
      join public.get_tenant_staff_identity(t.id) i on i.tenant_user_id = u.id
     where u.tenant_id = t.id and u.is_owner
     order by u.created_at, u.id
     limit 1
  ) o on true
"""


def _tenant(fila: Any) -> TenantAdmin:
    return TenantAdmin(**{campo: fila[campo] for campo in TenantAdmin.__dataclass_fields__})


async def listar_tenants(pool: Any, *, actor_id: Any = None, status: str | None = None) -> list[TenantAdmin]:
    """Todos los tenants, sin contexto de tenant (policy explícita de `platform_admin`)."""
    if status is not None and status not in _ESTADOS:
        raise DatosTenantInvalidos(f"status inválido: {status!r}")
    async with admin_tx(pool, actor_id) as conn:
        if status is None:
            filas = await conn.fetch(_SELECT_TENANTS + " order by t.created_at desc, t.id")
        else:
            filas = await conn.fetch(_SELECT_TENANTS + " where t.status = $1 order by t.created_at desc, t.id", status)
    return [_tenant(f) for f in filas]


async def obtener_tenant(pool: Any, tenant_id: Any, *, actor_id: Any = None) -> TenantAdmin:
    async with admin_tx(pool, actor_id) as conn:
        fila = await conn.fetchrow(_SELECT_TENANTS + " where t.id = $1", tenant_id)
    if fila is None:
        raise TenantNoEncontrado("El tenant no existe")
    return _tenant(fila)


async def listar_owners(pool: Any, tenant_id: Any, *, actor_id: Any = None) -> list[OwnerDelNegocio]:
    """Los owners del negocio (puede haber varios), del más antiguo al más nuevo. `TenantNoEncontrado` si no existe."""
    async with admin_tx(pool, actor_id) as conn:
        if await conn.fetchval("select 1 from public.tenants where id = $1", tenant_id) is None:
            raise TenantNoEncontrado("El tenant no existe")
        filas = await conn.fetch(
            """
            select u.id as usuario_id, i.nombre, i.email, (u.auth_user_id is not null) as tiene_cuenta
              from public.tenant_users u
              join public.get_tenant_staff_identity($1) i on i.tenant_user_id = u.id
             where u.tenant_id = $1 and u.is_owner
             order by u.created_at, u.id
            """,
            tenant_id,
        )
    return [OwnerDelNegocio(**{campo: f[campo] for campo in OwnerDelNegocio.__dataclass_fields__}) for f in filas]
