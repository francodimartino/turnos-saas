"""`calendar_scrub_targets` con conexiones reales de cada rol: el id determinístico sale igual que en Python, no se
mezclan negocios y los roles sin permiso no ejecutan la función.

El id con el que se crea un evento lo calcula `turnos_negocio.calendario.id_evento_de_turno`; la base lo reproduce para
los turnos que no llegaron a guardarlo. Este test compara los dos cálculos sobre ids reales, para que no se separen.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from turnos_negocio.calendario import es_id_de_evento_valido, id_evento_de_turno

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

SQL = "select integration_id, google_calendar_event_id from public.calendar_scrub_targets($1, $2)"
ROLES_CON_EXECUTE = ["bot_service", "dashboard_service"]
ROLES_SIN_EXECUTE = ["scheduler_job", "platform_admin_readonly", "web_reservas", "enviador"]


@pytest.fixture
async def dos_negocios(db_superuser):
    sufijo = uuid.uuid4().hex[:8]
    inicio = datetime.now(timezone.utc) + timedelta(days=40)  # noqa: UP017
    datos: dict = {}
    for clave in ("a", "b"):
        tenant, prof, serv, cliente = (uuid.uuid4() for _ in range(4))
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)",
            tenant,
            clave,
            f"it-calid-{clave}-{sufijo}",
        )
        await db_superuser.execute(
            "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Profesional')", prof, tenant
        )
        await db_superuser.execute(
            "insert into public.services (id, tenant_id, name, duration_minutes, price) "
            "values ($1, $2, 'Corte', 30, 10)",
            serv,
            tenant,
        )
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, phone, name) values ($1, $2, '+5491100000000', 'Nombre')",
            cliente,
            tenant,
        )
        await db_superuser.execute(
            "insert into public.tenant_integrations (tenant_id, integration_type, professional_id) "
            "values ($1, 'google_calendar', $2)",
            tenant,
            prof,
        )
        turnos = {}
        for i, (estado, guardado) in enumerate(
            [("confirmed", None), ("cancelled", None), ("confirmed", f"evt-{clave}")]
        ):
            turno = uuid.uuid4()
            await db_superuser.execute(
                "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
                "status, google_calendar_event_id) values ($1, $2, $3, $4, $5, tstzrange($6, $7), $8, $9)",
                turno,
                tenant,
                cliente,
                serv,
                prof,
                inicio + timedelta(days=i),
                inicio + timedelta(days=i, minutes=30),
                estado,
                guardado,
            )
            turnos[i] = turno
        datos[clave] = {"tenant": tenant, "cliente": cliente, "turnos": turnos, "guardado": f"evt-{clave}"}
    tenants = [datos["a"]["tenant"], datos["b"]["tenant"]]
    try:
        yield datos
    finally:
        async with db_superuser.transaction():
            # audit_log es solo-agregar: sin triggers solo para ese delete (sin candado de tabla); luego vuelve origin
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in ("bookings", "tenant_integrations", "professionals", "services", "end_customers"):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)


async def _como(conectar_como, rol, tenant):
    conn = await conectar_como(rol)
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    return conn, tx


@pytest.mark.parametrize("rol", ROLES_CON_EXECUTE)
async def test_el_id_de_la_base_es_el_mismo_que_calcula_python(conectar_como, dos_negocios, rol):
    a = dos_negocios["a"]
    conn, tx = await _como(conectar_como, rol, a["tenant"])
    try:
        filas = await conn.fetch(SQL, a["tenant"], a["cliente"])
    finally:
        await tx.commit()
    esperado = {id_evento_de_turno(a["turnos"][0]), id_evento_de_turno(a["turnos"][1]), a["guardado"]}
    obtenido = [f["google_calendar_event_id"] for f in filas]
    assert set(obtenido) == esperado
    assert len(obtenido) == len(esperado)  # sin duplicados
    assert all(es_id_de_evento_valido(e) for e in obtenido if e != a["guardado"])
    assert all(f["integration_id"] is not None for f in filas)


@pytest.mark.parametrize("rol", ROLES_CON_EXECUTE)
async def test_los_eventos_de_otro_negocio_no_se_ven(conectar_como, dos_negocios, rol):
    a, b = dos_negocios["a"], dos_negocios["b"]
    conn, tx = await _como(conectar_como, rol, a["tenant"])
    try:
        propios = {f["google_calendar_event_id"] for f in await conn.fetch(SQL, a["tenant"], None)}
        # la ficha de B no devuelve nada aunque se la pida con el negocio propio
        de_b = await conn.fetch(SQL, a["tenant"], b["cliente"])
    finally:
        await tx.commit()
    ajenos = {id_evento_de_turno(t) for t in b["turnos"].values()} | {b["guardado"]}
    assert propios.isdisjoint(ajenos)
    assert de_b == []


@pytest.mark.parametrize("rol", ROLES_CON_EXECUTE)
async def test_no_se_piden_los_eventos_de_otro_negocio(conectar_como, dos_negocios, rol):
    a, b = dos_negocios["a"], dos_negocios["b"]
    conn, tx = await _como(conectar_como, rol, a["tenant"])
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetch(SQL, b["tenant"], None)
    finally:
        await tx.rollback()


@pytest.mark.parametrize("rol", ROLES_SIN_EXECUTE)
async def test_los_roles_sin_permiso_no_ejecutan_la_funcion(conectar_como, dos_negocios, rol):
    a = dos_negocios["a"]
    conn = await conectar_como(rol)
    tx = conn.transaction()
    await tx.start()
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetch(SQL, a["tenant"], None)
    finally:
        await tx.rollback()
