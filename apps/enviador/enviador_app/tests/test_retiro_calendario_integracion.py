"""El retiro del Google Calendar contra Postgres real: la baja (cuenta del profesional) y el enviador conectado con su
rol, con Google simulado. Prueba las consultas y los grants exactos que la base falsa no puede probar."""

import json
import uuid
from contextlib import asynccontextmanager

import httpx
import pytest
from platform_calendar import ConfigGoogle
from turnos_negocio.calendario import id_evento_de_turno

from enviador_app.retiro_calendario import RetiradorCalendario

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

GOOGLE = ConfigGoogle(client_id="c", client_secret="s", redirect_uri="https://x.test/cb", state_secret=None)


class PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class Google:
    def __init__(self, borrar=204):
        self.borrar, self.pedidos = borrar, []

    def __call__(self, pedido):
        ruta = pedido.url.path
        if ruta == "/token":
            return httpx.Response(200, json={"access_token": "acceso", "expires_in": 3600})
        if ruta == "/revoke":
            self.pedidos.append("revocar")
            return httpx.Response(200)
        self.pedidos.append(ruta.rsplit("/", 1)[1])
        return httpx.Response(self.borrar)


@pytest.fixture
async def baja(db_superuser):
    """Un negocio con un profesional vinculado, con Calendar conectado y dos turnos futuros; la cuenta, dada de baja."""
    d = {k: uuid.uuid4() for k in ("tenant", "cuenta", "staff", "prof", "servicio", "cliente", "con_id", "sin_id")}
    sql = db_superuser.execute
    await sql("delete from public.calendar_retiros")  # el reclamo es de todos los negocios: que solo quede el de acá
    await sql("insert into auth.users (id, email) values ($1, $2)", d["cuenta"], f"r-{d['cuenta']}@ejemplo.test")
    await sql(
        "insert into public.tenants (id, name, slug) values ($1, 'R', $2)", d["tenant"], f"it-r-{d['tenant']}"[:30]
    )
    await sql(
        "insert into public.tenant_users (id, tenant_id, auth_user_id, aceptada_at) values ($1, $2, $3, now())",
        d["staff"],
        d["tenant"],
        d["cuenta"],
    )
    await sql(
        "insert into public.professionals (id, tenant_id, name, tenant_user_id) values ($1, $2, 'P', $3)",
        d["prof"],
        d["tenant"],
        d["staff"],
    )
    await sql(
        "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, 'S', 30, 10)",
        d["servicio"],
        d["tenant"],
    )
    await sql("insert into public.end_customers (id, tenant_id) values ($1, $2)", d["cliente"], d["tenant"])
    for turno, dias, evento in ((d["con_id"], 1, "evento-guardado"), (d["sin_id"], 2, None)):
        await sql(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status, google_calendar_event_id) values ($1, $2, $3, $4, $5, "
            "tstzrange(now() + make_interval(days => $6), now() + make_interval(days => $6, mins => 30)), "
            "'confirmed', $7)",
            turno,
            d["tenant"],
            d["cliente"],
            d["servicio"],
            d["prof"],
            dias,
            evento,
        )
    d["secreto"] = await db_superuser.fetchval(
        "select vault.create_secret($1, $2)", json.dumps({"refresh_token": "r"}), f"it-retiro-{d['tenant']}"
    )
    await sql(
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id) "
        "values ($1, 'google_calendar', $2, $3)",
        d["tenant"],
        d["prof"],
        d["secreto"],
    )
    await sql("update public.tenant_users set is_active = false where id = $1", d["staff"])
    await sql("update public.calendar_retiros set proximo_intento_at = now() - interval '1 second'")
    try:
        yield d
    finally:
        async with db_superuser.transaction():
            await sql("delete from public.calendar_retiros where tenant_id = $1", d["tenant"])
            await sql("set local session_replication_role = replica")
            for tabla in ("audit_log", "bookings", "end_customers", "services", "professionals", "tenant_users"):
                await sql(f"delete from public.{tabla} where tenant_id = $1", d["tenant"])
            await sql("delete from public.tenant_integrations where tenant_id = $1", d["tenant"])
            await sql("delete from vault.secrets where id = $1", d["secreto"])
            await sql("delete from public.tenants where id = $1", d["tenant"])
            await sql("delete from auth.users where id = $1", d["cuenta"])


async def _atender(conn, google):
    async with httpx.AsyncClient(transport=httpx.MockTransport(google)) as http:
        return await RetiradorCalendario(PoolDeUnaConexion(conn), google=GOOGLE, cliente_http=http).atender_uno()


async def test_borra_revoca_y_cierra_con_el_rol_del_enviador(baja, conectar_como, db_superuser):
    conn = await conectar_como("enviador")
    google = Google()
    assert await _atender(conn, google) is True
    reemplazo = id_evento_de_turno(baja["con_id"], "evento-guardado")  # por si ese se borró a mano
    assert sorted(google.pedidos[:-1]) == sorted(["evento-guardado", reemplazo, baja["sin_id"].hex])
    assert google.pedidos[-1] == "revocar"
    fila = await db_superuser.fetchrow(
        "select estado, eventos_sin_borrar, secret_id from public.calendar_retiros where tenant_id = $1", baja["tenant"]
    )
    assert dict(fila) == {"estado": "completo", "eventos_sin_borrar": 0, "secret_id": None}
    assert await db_superuser.fetchval("select count(*) from vault.secrets where id = $1", baja["secreto"]) == 0
    assert await _atender(conn, google) is False


async def test_con_google_caido_se_reprograma_y_al_agotarse_queda_cuantos(baja, conectar_como, db_superuser):
    conn = await conectar_como("enviador")
    assert await _atender(conn, Google(borrar=503)) is True
    assert await _atender(conn, Google()) is False  # reprogramado: todavía no le toca
    await db_superuser.execute(
        "update public.calendar_retiros set proximo_intento_at = now(), vence_at = now() where tenant_id = $1",
        baja["tenant"],
    )
    assert await _atender(conn, Google(borrar=503)) is True
    fila = await db_superuser.fetchrow(
        "select estado, eventos_sin_borrar from public.calendar_retiros where tenant_id = $1", baja["tenant"]
    )
    assert dict(fila) == {"estado": "vencido", "eventos_sin_borrar": 2}
    assert await db_superuser.fetchval("select count(*) from vault.secrets where id = $1", baja["secreto"]) == 0
