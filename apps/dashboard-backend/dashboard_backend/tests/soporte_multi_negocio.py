"""Escenario de punta a punta de una cuenta en varios negocios, contra Postgres real.

Una persona (`ella`) es staff del negocio A y dueña del B, con un solo TOTP; C es un tercer negocio al que no
pertenece. Cada negocio tiene sus propios datos. Supabase Auth, la Auth Admin API, Google y el correo van simulados; los
claims de sus tokens los calcula el Auth Hook real de la base. Datos ficticios.
"""

import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

from platform_auth import VerificadorJWT

from dashboard_backend.app import crear_app
from dashboard_backend.tests.soporte import (
    AUD,
    ORIGEN,
    SECRETO,
    SupabaseSimulado,
    config_prueba,
    http,
    sesion_json,
    token,
)
from dashboard_backend.tests.soporte_calendar import GoogleSimulado
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, CorreoSimulado

UTC = timezone.utc  # noqa: UP017
# Fechas fijas: nada de lo que se comprueba depende de la hora en que corran los tests.
INICIO_TURNO = datetime(2030, 1, 15, 12, 0, tzinfo=UTC)
TURNOS = "/turnos?desde=2030-01-15T00:00:00Z&hasta=2030-01-16T00:00:00Z"
ULTIMO_INGRESO = datetime(2017, 3, 5, 4, 7, 9, tzinfo=UTC)
PERMISOS_DE_ELLA_EN_A = ["manage_staff", "view_bookings"]


class PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


async def _crear_cuenta(db, nombre: str, sufijo: str) -> tuple[uuid.UUID, str]:
    cuenta = uuid.uuid4()
    correo = f"{nombre}.{cuenta.hex[:10]}.{sufijo}@prueba.invalid"
    await db.execute("insert into auth.users (id, email) values ($1, $2)", cuenta, correo)
    return cuenta, correo


async def _crear_pertenencia(db, tenant, cuenta, *, nombre, es_owner=False, permisos=()) -> uuid.UUID:
    fila = await db.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at, display_name) "
        "values ($1, $2, $3, now(), $4) returning id",
        tenant,
        cuenta,
        es_owner,
        nombre,
    )
    for clave in permisos:
        await db.execute(
            "insert into public.tenant_user_permissions (tenant_user_id, permission_key) values ($1, $2)", fila, clave
        )
    return fila


async def _crear_datos(db, letra: str, tenant, sufijo: str, tenant_user_de_ella) -> dict:
    """Profesional (el de `ella` donde pertenece), servicio, cliente y turno propios del negocio."""
    profesional = await db.fetchval(
        "insert into public.professionals (tenant_id, name, tenant_user_id) values ($1, $2, $3) returning id",
        tenant,
        f"Profesional {letra.upper()} {sufijo}",
        tenant_user_de_ella,
    )
    servicio = await db.fetchval(
        "insert into public.services (tenant_id, name, duration_minutes, price) values ($1, $2, 30, 10) returning id",
        tenant,
        f"Servicio {letra.upper()} {sufijo}",
    )
    telefono = f"+54911{uuid.uuid4().int % 10**8:08d}"
    cliente = await db.fetchval(
        "insert into public.end_customers (tenant_id, phone, name) values ($1, $2, $3) returning id",
        tenant,
        telefono,
        f"Cliente {letra.upper()} {sufijo}",
    )
    turno = await db.fetchval(
        "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status, "
        "google_calendar_event_id) values ($1, $2, $3, $4, tstzrange($5, $6), 'confirmed', $7) returning id",
        tenant,
        cliente,
        servicio,
        profesional,
        INICIO_TURNO,
        INICIO_TURNO + timedelta(minutes=30),
        f"evento-{letra}-{sufijo}",
    )
    return {
        "profesional": profesional,
        "servicio": servicio,
        "cliente": cliente,
        "turno": turno,
        "telefono": telefono,
    }


async def _borrar_todo(db, tenants: list, cuentas: list) -> None:
    secretos = await db.fetch(
        "select secret_id from public.tenant_integrations where tenant_id = any($1::uuid[]) and secret_id is not null",
        tenants,
    )
    tablas = await db.fetch(
        "select c.table_name from information_schema.columns c join information_schema.tables t "
        "using (table_schema, table_name) where c.table_schema = 'public' and c.column_name = 'tenant_id' "
        "and t.table_type = 'BASE TABLE'"
    )
    async with db.transaction():
        # Sin triggers (audit_log solo-agregar, último owner) y sin orden de claves foráneas: vale solo acá dentro.
        await db.execute("set local session_replication_role = replica")
        for tabla in tablas:
            await db.execute(f'delete from public."{tabla["table_name"]}" where tenant_id = any($1::uuid[])', tenants)
        await db.execute("delete from public.tenants where id = any($1::uuid[])", tenants)
        # Acá dentro: la base no deja borrar al último platform admin.
        await db.execute("delete from public.platform_admins where auth_user_id = any($1::uuid[])", cuentas)
    await db.execute("delete from vault.secrets where id = any($1::uuid[])", [f["secret_id"] for f in secretos])
    await db.execute("delete from auth.users where id = any($1::uuid[])", cuentas)


@asynccontextmanager
async def negocios_de_prueba(db):
    """Arma A, B y C y los borra al salir. `ella`: staff de A y dueña de B, con un único factor TOTP verificado."""
    sufijo = uuid.uuid4().hex[:8]
    tenants = {letra: uuid.uuid4() for letra in "abc"}
    nombres = {"a": f"Salon Alfa {sufijo}", "b": f"Barberia Reservada {sufijo}", "c": f"Estetica Gama {sufijo}"}
    for letra, tenant in tenants.items():
        await db.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)",
            tenant,
            nombres[letra],
            f"it-multi-{letra}-{sufijo}",
        )

    cuentas, correos, filas = {}, {}, {}
    personas = ("ella", "owner_a", "staff_a", "staff_b", "owner_c", "invitado")
    for persona in personas:
        cuentas[persona], correos[persona] = await _crear_cuenta(db, persona, sufijo)
    await db.execute("update auth.users set last_sign_in_at = $2 where id = $1", cuentas["ella"], ULTIMO_INGRESO)
    factor = uuid.uuid4()
    await db.execute(
        "insert into auth.mfa_factors (id, user_id, factor_type, status, created_at, updated_at) "
        "values ($1, $2, 'totp', 'verified', now(), now())",
        factor,
        cuentas["ella"],
    )

    filas["owner_a"] = await _crear_pertenencia(
        db, tenants["a"], cuentas["owner_a"], nombre=f"Duena de Alfa {sufijo}", es_owner=True
    )
    filas["ella_a"] = await _crear_pertenencia(
        db, tenants["a"], cuentas["ella"], nombre=f"Ella en Alfa {sufijo}", permisos=PERMISOS_DE_ELLA_EN_A
    )
    filas["staff_a"] = await _crear_pertenencia(
        db, tenants["a"], cuentas["staff_a"], nombre=f"Empleado Alfa {sufijo}", permisos=("view_bookings",)
    )
    filas["ella_b"] = await _crear_pertenencia(
        db, tenants["b"], cuentas["ella"], nombre=f"Ella en Reservada {sufijo}", es_owner=True
    )
    filas["staff_b"] = await _crear_pertenencia(
        db, tenants["b"], cuentas["staff_b"], nombre=f"Empleado Reservada {sufijo}", permisos=("view_bookings",)
    )
    filas["owner_c"] = await _crear_pertenencia(
        db, tenants["c"], cuentas["owner_c"], nombre=f"Duena de Gama {sufijo}", es_owner=True
    )

    datos = {
        letra: await _crear_datos(db, letra, tenants[letra], sufijo, filas.get(f"ella_{letra}")) for letra in "abc"
    }
    escenario = {
        **tenants,
        "sufijo": sufijo,
        "nombre": nombres,
        "cuenta": cuentas,
        "correo": correos,
        "fila": filas,
        "datos": datos,
        "factor": factor,
    }
    try:
        yield escenario
    finally:
        await _borrar_todo(db, list(tenants.values()), list(cuentas.values()))


class Panel:
    """La app real del panel, con los servicios externos simulados."""

    def __init__(self, db, conexion, escenario):
        self.db = db
        self.escenario = escenario
        self.supabase = SupabaseSimulado()
        self.google = GoogleSimulado()
        self.correo = CorreoSimulado()
        self.auth_admin = AuthAdminSimulado(auth_user_id=escenario["cuenta"]["invitado"])
        self.app = crear_app(
            config_prueba(),
            verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
            pool=PoolDeUnaConexion(conexion),
            cliente_auth=self.supabase.cliente(),
            cliente_admin=self.auth_admin,
            cliente_email=self.correo,
            fabrica_calendario=self.google.fabrica(),
            configurar_observabilidad=False,
        )

    async def token_de(self, quien: str, *, aal: str = "aal2", sesion: str | None = None) -> str:
        """Un token de la cuenta con los claims que le pondría hoy el Auth Hook de la base.

        Cada token es de una sesión propia (salvo que se pida `sesion`): un logout cierra solo la suya."""
        cuenta = self.escenario["cuenta"][quien]
        evento = await self.db.fetchval(
            "select public.custom_access_token_hook($1::jsonb)::text",
            json.dumps({"user_id": str(cuenta), "claims": {}}),
        )
        claims = json.loads(evento)["claims"]
        return token(
            user_id=cuenta,
            is_owner=claims["is_owner"],
            has_mfa=claims["has_mfa"],
            tiene_negocio=claims["tiene_negocio"],
            aal=aal,
            totp_hace=0 if aal == "aal2" else None,
            session_id=sesion or str(uuid.uuid4()),
        )

    async def pedir(self, metodo: str, ruta: str, quien: str, negocio=None, *, aal: str = "aal2", **opciones):
        """Un pedido de `quien` operando en `negocio` (`"a"`, `"b"`, `"c"`, un UUID, o `None` para no declararlo)."""
        cabeceras = {"Cookie": f"__Host-dash_acceso={await self.token_de(quien, aal=aal)}", "Origin": ORIGEN}
        cabeceras.update(opciones.pop("headers", {}))
        if negocio is not None:
            cabeceras["X-Negocio-Id"] = str(self.escenario.get(negocio, negocio))
        async with http(self.app) as cliente:
            return await cliente.request(metodo, ruta, headers=cabeceras, **opciones)

    async def negocios_de(self, quien: str) -> list[str]:
        r = await self.pedir("GET", "/auth/negocios", quien)
        assert r.status_code == 200, r.text
        return sorted(n["id"] for n in r.json()["negocios"])

    async def simular_login(self, quien: str) -> dict:
        """Deja a Supabase simulado contestando el login y el segundo factor de `quien`. Devuelve los tokens usados."""
        factor = str(self.escenario["factor"])
        factores = [{"id": factor, "factor_type": "totp", "status": "verified"}]
        cuenta = self.escenario["cuenta"][quien]
        sesion = str(uuid.uuid4())  # el segundo factor y el refresco siguen la misma sesión que abrió el login
        aal1 = await self.token_de(quien, aal="aal1", sesion=sesion)
        aal2 = await self.token_de(quien, sesion=sesion)
        self.supabase.responder("POST", "/auth/v1/token", 200, sesion_json(access=aal1, factores=factores))
        self.supabase.responder("GET", "/auth/v1/user", 200, {"id": str(cuenta), "factors": factores})
        self.supabase.responder("POST", f"/auth/v1/factors/{factor}/challenge", 200, {"id": "desafio"})
        self.supabase.responder("POST", f"/auth/v1/factors/{factor}/verify", 200, sesion_json(access=aal2))
        self.supabase.responder("POST", "/auth/v1/logout", 204)
        return {"aal2": aal2, "factor": factor}


async def audit_log_de(db, tenant) -> list:
    """Las filas completas del `audit_log` de un negocio, en el orden de su cadena."""
    return [
        dict(f)
        for f in await db.fetch("select * from public.audit_log where tenant_id = $1 order by chain_seq", tenant)
    ]


async def cadena_rota(db, tenant):
    """`None` si la cadena del `audit_log` del negocio verifica."""
    return await db.fetchval("select public.verify_audit_chain($1)", tenant)


async def foto_del_negocio(db, escenario, letra: str) -> dict:
    """Todo lo que un cambio en otro negocio no puede tocar."""
    tenant = escenario[letra]
    consultas = {
        "negocio": "select * from public.tenants where id = $1",
        "equipo": "select * from public.tenant_users where tenant_id = $1 order by id",
        "permisos": "select * from public.tenant_user_permissions where tenant_id = $1 "
        "order by tenant_user_id, permission_key",
        "profesionales": "select * from public.professionals where tenant_id = $1 order by id",
        "servicios": "select * from public.services where tenant_id = $1 order by id",
        "clientes": "select * from public.end_customers where tenant_id = $1 order by id",
        "turnos": "select * from public.bookings where tenant_id = $1 order by id",
        "integraciones": "select * from public.tenant_integrations where tenant_id = $1 order by id",
    }
    return {nombre: [dict(f) for f in await db.fetch(sql, tenant)] for nombre, sql in consultas.items()}


def codigo(respuesta) -> tuple[int, str | None]:
    detalle = respuesta.json().get("detail") if respuesta.status_code >= 400 else None
    return respuesta.status_code, detalle.get("codigo") if isinstance(detalle, dict) else None
