"""Datos propios de la prueba de carga (`scripts/prueba_carga.py`), solo en el entorno local.

Cada corrida crea negocios nuevos (`carga-<corrida>-NN`) con un servicio, un profesional, fichas de cliente con su
sesión de la web y una cuenta de equipo del panel. Los escribe en la base local con el usuario dueño, y las cuentas en
el Auth local: no usa ni agrega ningún camino del producto para saltear controles. Antes de escribir comprueba que la
base tenga el negocio de demo que carga `scripts/local.py up`. `python scripts/local.py reset` borra todo.

La base y el Auth se abren siempre en 127.0.0.1 y en los puertos del entorno local: de `.env.local` se toman solo las
credenciales, nunca el destino.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

import httpx

if TYPE_CHECKING:  # mypy los resuelve desde la raíz; al correr, `scripts/` está en el path
    from scripts import local, local_demo
else:
    import local_demo

    import local

URL_AUTH = f"http://127.0.0.1:{local.P_SUPABASE_API}"
DURACION_TURNO_MIN = 30
PERMISOS_DEL_EQUIPO = ("view_bookings", "approve_bookings")

SQL_HAY_DEMO = "select 1 from public.tenants where slug = $1"
SQL_NEGOCIO = "insert into public.tenants (name, slug) values ($1, $2) returning id"
SQL_SERVICIO = (
    "insert into public.services (tenant_id, name, duration_minutes, price) values ($1, $2, $3, 1000) returning id"
)
SQL_PROFESIONAL = "insert into public.professionals (tenant_id, name) values ($1, $2) returning id"
SQL_VINCULO = (
    "insert into public.professional_services (tenant_id, professional_id, service_id, confirmation_mode) "
    "values ($1, $2, $3, 'auto')"
)
SQL_HORARIOS = (
    "insert into public.availability_rules (tenant_id, professional_id, day_of_week, start_time, end_time) "
    "select $1::uuid, $2::uuid, dia, time '08:00', time '22:00' from generate_series(0, 6) as dia"
)
SQL_FICHA = (
    "insert into public.end_customers (tenant_id, name, phone, email, politica_version, politica_aceptada_at) "
    "values ($1, $2, $3, $4, $5, now()) returning id"
)
SQL_SESION = (
    "insert into public.sesiones_web (tenant_id, end_customer_id, token_hash, expira_at) "
    "values ($1, $2, $3, now() + interval '1 day')"
)
SQL_CUENTA = (
    "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, is_active, aceptada_at, display_name) "
    "values ($1, $2, false, true, now(), $3) returning id"
)
SQL_PERMISO = (
    "insert into public.tenant_user_permissions (tenant_id, tenant_user_id, permission_key) values ($1, $2, $3)"
)
# La comprobación que manda: pares de turnos en pie del mismo profesional que se superponen.
SQL_SUPERPUESTOS = (
    "select count(*) from public.bookings a join public.bookings b "
    "on a.professional_id = b.professional_id and a.id < b.id and a.time_range && b.time_range "
    "where a.tenant_id = any($1::uuid[]) and a.status <> 'cancelled' and b.status <> 'cancelled'"
)


class ErrorCarga(Exception):
    """La prueba no se pudo preparar: el mensaje se muestra tal cual y no lleva secretos."""


@dataclass
class Negocio:
    slug: str
    tenant_id: uuid.UUID
    servicio_id: str
    profesional_id: str
    duracion_min: int
    fichas: list[str]
    sesiones: list[str] = field(repr=False)
    email: str = ""
    clave: str = field(default="", repr=False)


def leer_entorno(archivo: Path) -> dict[str, str]:
    if not archivo.is_file():
        raise ErrorCarga(f"Falta {archivo.name}: levantá el entorno con `python scripts/local.py up`.")
    env = local.leer_env(archivo.read_text(encoding="utf-8"))
    faltan = [v for v in ("DB_OWNER_URL", "SUPABASE_SERVICE_ROLE_KEY") if not env.get(v)]
    if faltan:
        raise ErrorCarga(f"A {archivo.name} le falta {', '.join(faltan)}: volvé a correr `python scripts/local.py up`.")
    return env


def conexion_local(env: dict[str, str]) -> dict[str, Any]:
    """Parámetros de conexión: usuario y contraseña de `.env.local`, destino fijo en esta máquina."""
    partes = urlsplit(env["DB_OWNER_URL"])
    return {
        "host": "127.0.0.1",
        "port": local.P_SUPABASE_DB,
        "database": "postgres",
        "user": unquote(partes.username or ""),
        "password": unquote(partes.password or ""),
        "ssl": False,
    }


async def _conectar(env: dict[str, str]) -> Any:
    try:
        import asyncpg
    except ImportError:
        raise ErrorCarga("Falta asyncpg: instalá las dependencias de desarrollo (docs/local.md).") from None
    try:
        return await asyncpg.connect(**conexion_local(env), timeout=10)
    except (OSError, asyncpg.PostgresError) as error:
        raise ErrorCarga(f"No se pudo abrir la base local ({type(error).__name__}).") from None


async def exigir_base_de_demo(conn: Any) -> None:
    """Segunda traba antes de escribir: la base tiene que ser la del entorno local con sus datos de demo."""
    if await conn.fetchval(SQL_HAY_DEMO, local_demo.SLUG) is None:
        raise ErrorCarga("La base no tiene el negocio de demo: corré `python scripts/local.py up` antes de la prueba.")


async def _crear_cuenta(http: httpx.AsyncClient, email: str, clave: str) -> str:
    respuesta = await http.post(
        "/auth/v1/admin/users",
        json={"email": email, "password": clave, "email_confirm": True, "user_metadata": {"full_name": "Carga"}},
    )
    if respuesta.status_code >= 300:
        raise ErrorCarga(f"El Auth local no creó la cuenta de prueba (estado {respuesta.status_code}).")
    return respuesta.json()["id"]


async def _sembrar_negocio(
    conn: Any, http: httpx.AsyncClient, corrida: str, numero: int, sesiones: int, version_politica: str
) -> Negocio:
    slug = f"carga-{corrida}-{numero:02d}"
    email = f"{slug}@turnos.test"
    clave = local.generar_contrasena_demo()
    cuenta = await _crear_cuenta(http, email, clave)
    async with conn.transaction():
        tenant = await conn.fetchval(SQL_NEGOCIO, f"Carga {numero:02d}", slug)
        servicio = await conn.fetchval(SQL_SERVICIO, tenant, "Corte de prueba", DURACION_TURNO_MIN)
        profesional = await conn.fetchval(SQL_PROFESIONAL, tenant, "Profesional de prueba")
        await conn.execute(SQL_VINCULO, tenant, profesional, servicio)
        await conn.execute(SQL_HORARIOS, tenant, profesional)
        negocio = Negocio(slug, tenant, str(servicio), str(profesional), DURACION_TURNO_MIN, [], [], email, clave)
        for i in range(sesiones):
            telefono = f"+54911{numero:02d}{i:06d}"
            ficha = await conn.fetchval(
                SQL_FICHA, tenant, f"Cliente {i}", telefono, f"cliente-{i}.{slug}@turnos.test", version_politica
            )
            token = secrets.token_urlsafe(32)
            await conn.execute(SQL_SESION, tenant, ficha, hashlib.sha256(token.encode()).hexdigest())
            negocio.fichas.append(str(ficha))
            negocio.sesiones.append(token)
        usuario = await conn.fetchval(SQL_CUENTA, tenant, uuid.UUID(cuenta), "Equipo de carga")
        for permiso in PERMISOS_DEL_EQUIPO:
            await conn.execute(SQL_PERMISO, tenant, usuario, permiso)
    return negocio


async def sembrar(archivo: Path, cantidad: int, sesiones: int, version_politica: str) -> list[Negocio]:
    env = leer_entorno(archivo)
    conn = await _conectar(env)
    try:
        await exigir_base_de_demo(conn)
        corrida = secrets.token_hex(3)
        servicio = env["SUPABASE_SERVICE_ROLE_KEY"]
        cabeceras = {"apikey": servicio, "Authorization": f"Bearer {servicio}"}
        # `trust_env=False`: un proxy del entorno no puede recibir estos pedidos.
        async with httpx.AsyncClient(base_url=URL_AUTH, headers=cabeceras, timeout=30, trust_env=False) as http:
            return [
                await _sembrar_negocio(conn, http, corrida, n, sesiones, version_politica)
                for n in range(1, cantidad + 1)
            ]
    except ErrorCarga:
        raise
    except Exception as error:
        # Solo el tipo: el detalle de la base o del pedido puede traer credenciales o datos.
        raise ErrorCarga(f"No se pudieron preparar los datos de prueba ({type(error).__name__}).") from None
    finally:
        await conn.close()


async def contar_superpuestos(archivo: Path, negocios: list[Negocio]) -> int:
    conn = await _conectar(leer_entorno(archivo))
    try:
        return int(await conn.fetchval(SQL_SUPERPUESTOS, [n.tenant_id for n in negocios]))
    except Exception as error:
        raise ErrorCarga(f"No se pudieron contar las dobles reservas en la base ({type(error).__name__}).") from None
    finally:
        await conn.close()
