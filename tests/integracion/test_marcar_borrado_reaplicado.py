"""marcar_borrado_reaplicado con conexiones reales y simultáneas, con el rol `purge_job`.

Lo que pgTAP no puede probar porque corre en una sola conexión: varias llamadas a la vez por el mismo borrado dejan
una sola fila y devuelven todas el mismo id; borrados distintos no se bloquean entre sí; un dato inválido es un error
de base con su código (nunca otra cosa) y el resto de las llamadas sigue funcionando.
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

MARCAR = "select public.marcar_borrado_reaplicado($1, $2, $3, $4)"


@pytest.fixture
async def negocio(db_superuser):
    """Un negocio con dos personas."""
    tenant, uno, dos = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Reaplicado', $2)",
        tenant,
        f"it-reapl-{tenant.hex[:8]}",
    )
    await db_superuser.execute(
        "insert into public.end_customers (id, tenant_id) values ($1, $2), ($3, $2)", uno, tenant, dos
    )
    try:
        yield {"tenant": tenant, "uno": uno, "dos": dos}
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", tenant)
            await db_superuser.execute("delete from public.end_customers where tenant_id = $1", tenant)
            await db_superuser.execute("delete from public.tenants where id = $1", tenant)
            await db_superuser.execute("set local session_replication_role = origin")


async def _filas(db_superuser, tenant) -> int:
    return await db_superuser.fetchval(
        "select count(*) from public.audit_log where tenant_id = $1 and action = 'reaplicado'", tenant
    )


async def test_llamadas_simultaneas_por_el_mismo_borrado_dejan_una_sola_fila(conectar_como, db_superuser, negocio):
    conexiones = [await conectar_como("purge_job") for _ in range(6)]
    resultados = await asyncio.wait_for(
        asyncio.gather(
            *(
                c.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion")
                for c in conexiones
            )
        ),
        timeout=60,
    )
    assert len(set(resultados)) == 1
    assert await _filas(db_superuser, negocio["tenant"]) == 1


async def test_la_segunda_llamada_espera_a_la_primera_y_ve_su_fila(
    conectar_como, db_superuser, negocio, esperar_bloqueada
):
    c1 = await conectar_como("purge_job")
    c2 = await conectar_como("purge_job")
    tx1 = c1.transaction()
    await tx1.start()
    try:
        primera = await c1.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion")
        segunda = asyncio.ensure_future(
            c2.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion")
        )
        await esperar_bloqueada(db_superuser, c2, segunda)  # espera el lock del mismo borrado
        await tx1.commit()
    except BaseException:
        if c1.is_in_transaction():
            await tx1.rollback()
        raise
    assert await asyncio.wait_for(segunda, timeout=30) == primera
    assert await _filas(db_superuser, negocio["tenant"]) == 1


async def test_negocios_distintos_no_se_bloquean_entre_si(conectar_como, db_superuser, negocio):
    otro = uuid.uuid4()
    persona = uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'Otro', $2)", otro, f"it-reapl-o-{otro.hex[:8]}"
    )
    await db_superuser.execute("insert into public.end_customers (id, tenant_id) values ($1, $2)", persona, otro)
    c1 = await conectar_como("purge_job")
    c2 = await conectar_como("purge_job")
    tx1 = c1.transaction()
    await tx1.start()
    try:
        await c1.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion")
        ajena = await asyncio.wait_for(c2.fetchval(MARCAR, otro, "end_customers", persona, "restauracion"), timeout=30)
    finally:
        await tx1.commit()
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", otro)
            await db_superuser.execute("delete from public.end_customers where tenant_id = $1", otro)
            await db_superuser.execute("delete from public.tenants where id = $1", otro)
            await db_superuser.execute("set local session_replication_role = origin")
    assert ajena is not None
    assert await _filas(db_superuser, negocio["tenant"]) == 1


async def test_dos_borrados_del_mismo_negocio_a_la_vez_dejan_dos_filas(conectar_como, db_superuser, negocio):
    c1 = await conectar_como("purge_job")
    c2 = await conectar_como("purge_job")
    ids = await asyncio.wait_for(
        asyncio.gather(
            c1.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion"),
            c2.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["dos"], "restauracion"),
        ),
        timeout=60,
    )
    assert len(set(ids)) == 2
    assert await _filas(db_superuser, negocio["tenant"]) == 2


@pytest.mark.parametrize(
    ("recurso", "motivo", "codigo"),
    [
        (None, "restauracion", "22023"),
        ("end_customers", None, "22023"),
        ("end_customers", "   ", "22023"),
        ("facturas", "restauracion", "22023"),
    ],
)
async def test_entrada_invalida_es_un_error_de_base_con_codigo_y_no_deja_fila(
    conectar_como, db_superuser, negocio, recurso, motivo, codigo
):
    conexion = await conectar_como("purge_job")
    with pytest.raises(asyncpg.PostgresError) as error:
        await conexion.fetchval(MARCAR, negocio["tenant"], recurso, negocio["uno"], motivo)
    assert error.value.sqlstate == codigo
    assert await _filas(db_superuser, negocio["tenant"]) == 0


async def test_recurso_inexistente_es_no_data_found_y_la_conexion_sigue_sirviendo(conectar_como, db_superuser, negocio):
    conexion = await conectar_como("purge_job")
    with pytest.raises(asyncpg.PostgresError) as error:
        await conexion.fetchval(MARCAR, negocio["tenant"], "end_customers", uuid.uuid4(), "restauracion")
    assert error.value.sqlstate == "P0002"
    assert await conexion.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion")
    assert await _filas(db_superuser, negocio["tenant"]) == 1


async def test_otro_rol_no_puede_ejecutarla(conectar_como, negocio):
    for rol in ("dashboard_service", "bot_service", "platform_admin", "scheduler_job"):
        conexion = await conectar_como(rol)
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conexion.fetchval(MARCAR, negocio["tenant"], "end_customers", negocio["uno"], "restauracion")
