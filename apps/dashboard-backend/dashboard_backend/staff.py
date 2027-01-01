"""Dominio del staff del local y sus permisos (ARCHITECTURE.md §2.4, §2.9, §3.2): sin FastAPI.

Cada función recibe la conexión de la transacción que abrió el endpoint (con el tenant y el actor ya fijados) y la
sesión viva. La auditoría se escribe en la misma transacción que el cambio: si falla, el cambio se revierte.

Escalación de privilegios: `manage_staff` NO alcanza para dar permisos ni `is_owner`; esos endpoints piden owner vivo
(lo verifica la dependencia del router, dentro de la transacción de la escritura). Tampoco alcanza para desactivar o
reactivar a un owner: `cambiar_activo` lo exige con `verificar_owner_vivo` (`ErrorAuth` sube al router).
Si quien reactiva a alguien no es owner, la persona vuelve SIN permisos (se borran en la misma transacción y queda
auditado): así `manage_staff` no deshace la baja que hizo un owner devolviéndole sus poderes; el owner se los asigna
de nuevo. Cuando reactiva un owner, los permisos se conservan.

El último owner activo lo protege un trigger de la base; acá su rechazo se traduce a `ErrorUltimoOwner`. Otro trigger
impide dejar al local sin ningún destinatario de avisos por email (desactivar, o quitar `view_bookings`,
`approve_bookings` o `is_owner` a quien lo era): su rechazo se traduce a `ErrorSinDestinatarioDeAvisos`.

Reactivar (`cambiar_activo`) no devuelve el acceso: la base deja la pertenencia pendiente de aceptar y la persona
recibe el aviso de una invitación nueva (`invitar_de_nuevo`), que corre después de confirmar y consume los mismos topes.

Identidad: el nombre es el `display_name` de la persona en este negocio y, si falta, el de la cuenta; ese y el email
de la cuenta viven en `auth.users`, que este rol no lee: el listado los pide a `public.get_tenant_staff_identity`
(SECURITY DEFINER; solo responde por el tenant del contexto). El nombre y el email no van a `audit_log` ni a logs:
cada cambio queda con ids y claves de permiso.
La base entrega el email y el nombre actuales de la cuenta solo de quien aceptó y sigue activo; de una invitación sin
aceptar o de una baja, lo que este negocio ya conocía (`email_conocido`, `display_name`), o nada. La baja congela eso:
reactivar no lo descongela, solo una aceptación nueva de la persona.

Invitar (`invitar`) es la única operación que no cabe en una sola transacción, a propósito: llama a la Auth Admin
API (red, sin límite corto de tiempo) y no debe retener una conexión del pool mientras espera. Por eso `invitar_staff`
valida en una transacción corta, llama a la API sin conexión tomada y escribe el alta, los permisos y la auditoría en
otra; la sesión viva se lee en una tercera, antes de empezar. Cada una es corta y ninguna sobrevive a la llamada.
La orquestación de la invitación (owner vivo, topes, duración mínima y el aviso a quien ya confirmó su cuenta) también
vive acá: el router solo traduce el resultado.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from asyncpg.exceptions import PostgresError
from platform_audit import registrar
from platform_auth import (
    ClienteAuthAdmin,
    ErrorInvitacion,
    NoEsOwner,
    ResultadoInvitacion,
    SesionDashboard,
    invitar_staff,
    verificar_owner_vivo,
)
from platform_tenancy import tenant_tx
from turnos_proteccion_login import LimitadorIntentos

from dashboard_backend import correos_cuenta, eventos

_log = logging.getLogger("dashboard_backend.staff")

# Topes de invitaciones (memoria del proceso, como los demás límites del panel). Cada invitación crea una cuenta en
# Auth, una fila de staff y un email que sale de la cuota compartida de todos los negocios.
INVITACIONES_POR_ACTOR_Y_HORA = 10
INVITACIONES_POR_NEGOCIO_Y_HORA = 20
INVITACIONES_POR_NEGOCIO_Y_DIA = 100
VENTANA_HORA_SEG = 3600
VENTANA_DIA_SEG = 86400

SQL_LISTAR = """
select u.id, u.is_owner, u.is_active, u.created_at, coalesce(u.auth_user_id = $2, false) as es_yo,
  (u.aceptada_at is null) as invitacion_pendiente,
  coalesce(array(
    select p.permission_key from public.tenant_user_permissions p
    where p.tenant_user_id = u.id order by p.permission_key
  ), '{}') as permission_keys
from public.tenant_users u
where u.tenant_id = $1
order by u.created_at, u.id
"""
SQL_IDENTIDAD = "select tenant_user_id, email, nombre from public.get_tenant_staff_identity($1)"
# `for update` serializa dos cambios simultáneos sobre la misma persona.
SQL_OBJETIVO = """
select id, is_owner, is_active, (aceptada_at is null) as invitacion_pendiente
from public.tenant_users where tenant_id = $1 and id = $2 for update
"""
# A quién avisarle que la reactivaron: solo si sigue activa y sin aceptar.
SQL_INVITADA = """
select auth_user_id, display_name, is_owner from public.tenant_users
where tenant_id = $1 and id = $2 and is_active and aceptada_at is null
"""
SQL_NOMBRE_NEGOCIO = "select name from public.tenants where id = $1"
SQL_CATALOGO = "select key from public.permissions order by key"
SQL_PERMISOS_DE = "select permission_key from public.tenant_user_permissions where tenant_user_id = $1 order by 1"
SQL_QUITAR_PERMISOS = """
delete from public.tenant_user_permissions where tenant_user_id = $1 and permission_key <> all($2::text[])
"""
SQL_AGREGAR_PERMISOS = """
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
select $1::uuid, unnest($2::text[])
on conflict do nothing
"""
SQL_CAMBIAR_OWNER = """
update public.tenant_users set is_owner = $3 where tenant_id = $1 and id = $2 returning id, is_owner, is_active
"""
SQL_CAMBIAR_ACTIVO = """
update public.tenant_users set is_active = $3 where tenant_id = $1 and id = $2 returning id, is_owner, is_active
"""

__all__ = [
    "ErrorInvitacionPendiente",
    "ErrorPermisoDesconocido",
    "ErrorSinDestinatarioDeAvisos",
    "ErrorStaffInactivo",
    "ErrorStaffInexistente",
    "ErrorUltimoOwner",
    "cambiar_activo",
    "cambiar_owner",
    "cambiar_permisos",
    "invitar",
    "invitar_de_nuevo",
    "listar_staff",
]


class ErrorStaffInexistente(Exception):
    """La persona del equipo no existe en el tenant (o es de otro)."""


class ErrorPermisoDesconocido(Exception):
    """Se pidieron claves que no están en el catálogo de permisos."""

    def __init__(self, claves: list[str]):
        super().__init__(", ".join(claves))
        self.claves = claves


class ErrorStaffInactivo(Exception):
    """No se le da `is_owner` a alguien desactivado."""


class ErrorInvitacionPendiente(Exception):
    """La persona todavía no aceptó la invitación: no puede ser owner ni recibir avisos."""


class ErrorUltimoOwner(Exception):
    """El trigger de la base rechazó el cambio: es el último owner activo del local."""


class ErrorSinDestinatarioDeAvisos(Exception):
    """El trigger de la base rechazó el cambio: el local quedaría sin ningún destinatario de avisos por email."""


@contextmanager
def _traducir_rechazos_de_la_base() -> Iterator[None]:
    try:
        yield
    except PostgresError as e:
        if getattr(e, "sqlstate", None) == "23514":
            if "último owner" in str(e):
                raise ErrorUltimoOwner from None
            if "ningún destinatario de avisos" in str(e):
                raise ErrorSinDestinatarioDeAvisos from None
        raise


async def _objetivo(conn: Any, tenant_id: uuid.UUID, staff_id: uuid.UUID) -> Any:
    fila = await conn.fetchrow(SQL_OBJETIVO, tenant_id, staff_id)
    if fila is None:
        raise ErrorStaffInexistente
    return fila


def _item(fila: Any, identidad: Any = None) -> dict[str, Any]:
    return {
        "id": str(fila["id"]),
        "nombre": identidad["nombre"] if identidad is not None else None,
        "email": identidad["email"] if identidad is not None else None,
        "is_owner": fila["is_owner"],
        "is_active": fila["is_active"],
        "es_yo": fila["es_yo"],
        "invitacion_pendiente": fila["invitacion_pendiente"],
        "created_at": fila["created_at"].isoformat(),
        "permission_keys": list(fila["permission_keys"]),
    }


def _estado(fila: Any) -> dict[str, Any]:
    return {"id": str(fila["id"]), "is_owner": fila["is_owner"], "is_active": fila["is_active"]}


async def listar_staff(conn: Any, sesion: SesionDashboard) -> dict[str, Any]:
    filas = await conn.fetch(SQL_LISTAR, sesion.tenant_id, sesion.user_id)
    identidades = {i["tenant_user_id"]: i for i in await conn.fetch(SQL_IDENTIDAD, sesion.tenant_id)}
    return {"staff": [_item(f, identidades.get(f["id"])) for f in filas]}


class ErrorTopeInvitaciones(Exception):
    """Se agotó el cupo de invitaciones de la persona o del negocio; `espera_seg` es lo que falta para el próximo."""

    def __init__(self, espera_seg: float):
        super().__init__("tope de invitaciones")
        self.espera_seg = espera_seg


class LimitesInvitacion:
    """Los tres topes de invitaciones: por persona y hora, y por negocio y hora y día. Cada pedido consume un cupo de
    cada uno, valga lo que valga después (un pedido inválido también cuenta: es lo que se quiere acotar)."""

    def __init__(self, reloj: Callable[[], float] | None = None) -> None:
        kw: dict[str, Any] = {} if reloj is None else {"reloj": reloj}
        self.por_actor = LimitadorIntentos(INVITACIONES_POR_ACTOR_Y_HORA, VENTANA_HORA_SEG, **kw)
        self.por_negocio_hora = LimitadorIntentos(INVITACIONES_POR_NEGOCIO_Y_HORA, VENTANA_HORA_SEG, **kw)
        self.por_negocio_dia = LimitadorIntentos(INVITACIONES_POR_NEGOCIO_Y_DIA, VENTANA_DIA_SEG, **kw)

    def consumir(self, sesion: SesionDashboard) -> None:
        """Cuenta una invitación de `sesion`; `ErrorTopeInvitaciones` si alguno de los topes está agotado.

        Es síncrona y no cede el control entre consultar y registrar: pedidos en paralelo no pasan del tope."""
        actor, negocio = str(sesion.user_id), str(sesion.tenant_id)
        for limitador, clave in (
            (self.por_actor, actor),
            (self.por_negocio_hora, negocio),
            (self.por_negocio_dia, negocio),
        ):
            resultado = limitador.intentar(clave)
            if not resultado.permitido:
                raise ErrorTopeInvitaciones(resultado.espera_seg)


async def avisar_invitacion_pendiente(
    correo: Any, pool: Any, sesion: SesionDashboard, email: str, tenant_user_id: uuid.UUID, origen_panel: str
) -> None:
    """Le avisa a quien ya confirmó su cuenta que este negocio lo invitó, con el enlace para aceptar. Nunca lanza: la
    invitación ya está hecha y la respuesta no puede depender de si el aviso salió (reinvitar lo vuelve a mandar)."""
    if correo is None:
        _log.warning("aviso_invitacion_sin_cliente_de_email")
        return
    try:
        async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
            negocio = await conn.fetchval(SQL_NOMBRE_NEGOCIO, sesion.tenant_id)
        await correos_cuenta.enviar_invitacion_al_equipo(
            correo,
            email.strip().lower(),
            negocio,
            f"{origen_panel}/invitaciones/{tenant_user_id}",
            tenant_user_id,
        )
    except Exception as e:  # noqa: BLE001 - el aviso es de mejor esfuerzo; el error puede nombrar el destino
        _log.warning("aviso_invitacion_fallo", extra={"error_tipo": type(e).__name__})


# Lo mínimo que tarda en responder una invitación que sale bien. Con un email nuevo la Auth Admin API crea la cuenta y
# manda el mail; con uno que ya la tiene contesta enseguida: sin un piso común, el tiempo delataría la diferencia. Los
# errores no se igualan. Es un piso de la respuesta, no una medición de la API: si Supabase tarda más, ese caso responde
# más lento.
DURACION_MINIMA_INVITACION_SEG = 1.5


async def invitar(
    email: str,
    permission_keys: list[str],
    nombre: Any,
    *,
    sesion: SesionDashboard,
    pool: Any,
    cliente: ClienteAuthAdmin,
    limites: LimitesInvitacion,
) -> ResultadoInvitacion:
    """Invita por email: el orden es quién pide (`NoEsOwner`, que no gasta cupo), los topes (`ErrorTopeInvitaciones`) y
    `platform_auth.invitar_staff`, cuyos errores (`ErrorAuth`, `EmailInvalido`, `ErrorInvitacion`...) suben.

    Si el resultado pide `avisar_por_email`, quien llama manda `avisar_invitacion_pendiente` después de responder. Las
    respuestas exitosas tardan al menos `DURACION_MINIMA_INVITACION_SEG`."""
    if not sesion.is_owner:
        raise NoEsOwner()
    limites.consumir(sesion)
    inicio = time.monotonic()
    r = await invitar_staff(email, permission_keys, nombre=nombre, sesion=sesion, pool=pool, cliente=cliente)
    falta = DURACION_MINIMA_INVITACION_SEG - (time.monotonic() - inicio)
    if falta > 0:
        await asyncio.sleep(falta)
    return r


async def invitar_de_nuevo(
    pool: Any,
    sesion: SesionDashboard,
    staff_id: uuid.UUID,
    *,
    cliente: ClienteAuthAdmin | None,
    correo: Any,
    origen_panel: str,
) -> None:
    """Le avisa a quien se reactivó por el mismo camino que una invitación nueva: a una cuenta sin confirmar, la
    invitación de la Auth Admin API; a una confirmada, el email con el enlace para aceptar.

    El email es el actual de la cuenta y el negocio no lo ve; de una invitación sin cuenta, el que muestra el listado.
    Los dos avisan igual: quien tiene ese buzón no distingue una de otra. Nunca lanza: la reactivación ya está
    hecha, y el owner
    puede reenviar la invitación. No retiene una conexión mientras habla con la API."""
    if cliente is None:
        _log.warning("invitacion_al_reactivar_sin_auth_admin")
        return
    try:
        async with tenant_tx(pool, sesion.tenant_id, sesion.user_id) as conn:
            fila = await conn.fetchrow(SQL_INVITADA, sesion.tenant_id, staff_id)
            if fila is None:
                return
            cuenta, listado = fila["auth_user_id"], None
            if cuenta is None:
                # el owner sin cuenta de un alta fallida lo reintenta administración
                if fila["is_owner"]:
                    return
                identidades = await conn.fetch(SQL_IDENTIDAD, sesion.tenant_id)
                listado = next((i["email"] for i in identidades if i["tenant_user_id"] == staff_id), None)
        email = listado if cuenta is None else await cliente.email_de_usuario(cuenta)
        if email is None:
            _log.warning("invitacion_al_reactivar_sin_email")
            return
        try:
            await cliente.invitar_por_email(email, fila["display_name"])
        except ErrorInvitacion as e:
            if not e.cuenta_existente:
                _log.warning("invitacion_al_reactivar_fallo", extra={"reintentable": e.reintentable})
                eventos.fallo_integracion(
                    sesion.tenant_id,
                    "auth_admin",
                    "invitacion_no_enviada" if e.reintentable else "invitacion_rechazada",
                )
                return
            await avisar_invitacion_pendiente(correo, pool, sesion, email, staff_id, origen_panel)
    except Exception as e:  # noqa: BLE001 - mejor esfuerzo; el error puede nombrar el destino
        _log.warning("invitacion_al_reactivar_fallo", extra={"error_tipo": type(e).__name__})


def _nada(_motivo: str) -> None:
    return None


async def cambiar_permisos(
    conn: Any,
    sesion: SesionDashboard,
    staff_id: uuid.UUID,
    permission_keys: list[str],
    al_cambiar: Callable[[str], None] = _nada,
) -> dict[str, Any]:
    objetivo = await _objetivo(conn, sesion.tenant_id, staff_id)
    pedidos = sorted(set(permission_keys))
    catalogo = {f["key"] for f in await conn.fetch(SQL_CATALOGO)}
    desconocidos = [c for c in pedidos if c not in catalogo]
    if desconocidos:
        raise ErrorPermisoDesconocido(desconocidos)
    actuales = {f["permission_key"] for f in await conn.fetch(SQL_PERMISOS_DE, objetivo["id"])}
    agregar = sorted(set(pedidos) - actuales)
    quitar = sorted(actuales - set(pedidos))
    with _traducir_rechazos_de_la_base():
        if quitar:
            await conn.execute(SQL_QUITAR_PERMISOS, objetivo["id"], pedidos)
        if agregar:
            await conn.execute(SQL_AGREGAR_PERMISOS, objetivo["id"], agregar)
    if agregar or quitar:
        await registrar(
            conn,
            "staff_permissions_changed",
            "tenant_user",
            objetivo["id"],
            {"agregados": agregar, "quitados": quitar},
        )
        al_cambiar(eventos.MOTIVO_PERMISOS)
    return {"id": str(objetivo["id"]), "permission_keys": pedidos}


async def cambiar_owner(
    conn: Any,
    sesion: SesionDashboard,
    staff_id: uuid.UUID,
    es_owner: bool,
    al_cambiar: Callable[[str], None] = _nada,
) -> dict[str, Any]:
    objetivo = await _objetivo(conn, sesion.tenant_id, staff_id)
    if objetivo["is_owner"] is es_owner:
        return _estado(objetivo)
    if es_owner and objetivo["is_active"] is not True:
        raise ErrorStaffInactivo
    if es_owner and objetivo["invitacion_pendiente"]:
        raise ErrorInvitacionPendiente
    with _traducir_rechazos_de_la_base():
        fila = await conn.fetchrow(SQL_CAMBIAR_OWNER, sesion.tenant_id, staff_id, es_owner)
    await registrar(conn, "staff_owner_granted" if es_owner else "staff_owner_revoked", "tenant_user", staff_id)
    al_cambiar(eventos.MOTIVO_OWNER_OTORGADO if es_owner else eventos.MOTIVO_OWNER_REVOCADO)
    return _estado(fila)


async def _quitar_permisos_si_no_es_owner(conn: Any, sesion: SesionDashboard, staff_id: uuid.UUID) -> None:
    """Antes de reactivar: si quien llama no es owner vivo, la persona vuelve sin ningún permiso (y queda auditado).

    Se hace con la persona todavía inactiva: no puede ser destinatario de avisos, así que el trigger de la base no se
    entera del borrado.
    """
    try:
        await verificar_owner_vivo(conn, sesion)
        return
    except NoEsOwner:
        pass
    quitar = sorted(f["permission_key"] for f in await conn.fetch(SQL_PERMISOS_DE, staff_id))
    if not quitar:
        return
    with _traducir_rechazos_de_la_base():
        await conn.execute(SQL_QUITAR_PERMISOS, staff_id, [])
    await registrar(conn, "staff_permissions_changed", "tenant_user", staff_id, {"agregados": [], "quitados": quitar})


async def cambiar_activo(
    conn: Any,
    sesion: SesionDashboard,
    staff_id: uuid.UUID,
    activo: bool,
    al_cambiar: Callable[[str], None] = _nada,
    exigir_totp: Callable[[], None] = lambda: None,
    al_reactivar: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    """Desactiva o reactiva. Si el objetivo es owner exige owner vivo (`ErrorAuth` si quien llama no lo es).

    `exigir_totp()` se llama antes de desactivar a un owner: lanza el error que pide un código TOTP reciente.

    `al_reactivar()` se llama antes de reactivar (no si ya estaba activa): puede lanzar para frenar el cambio.

    `al_cambiar(motivo)` se llama solo si el cambio se hizo (no si ya estaba así): es el gancho de los eventos."""
    objetivo = await _objetivo(conn, sesion.tenant_id, staff_id)
    if objetivo["is_owner"] is True:
        await verificar_owner_vivo(conn, sesion)
        if not activo:
            exigir_totp()
    if objetivo["is_active"] is activo:
        return _estado(objetivo)
    if activo:
        al_reactivar()
        await _quitar_permisos_si_no_es_owner(conn, sesion, objetivo["id"])
    with _traducir_rechazos_de_la_base():
        fila = await conn.fetchrow(SQL_CAMBIAR_ACTIVO, sesion.tenant_id, staff_id, activo)
    await registrar(conn, "staff_reactivated" if activo else "staff_deactivated", "tenant_user", staff_id)
    al_cambiar(eventos.MOTIVO_REACTIVADO if activo else eventos.MOTIVO_DESACTIVADO)
    return _estado(fila)
