"""Carrera purga/reactivación con dos conexiones reales (§2.2, estado intermedio 'purging').

pgTAP corre en una sola sesión y solo puede probar el resultado de la carrera. Acá hay dos: `purge_job` sostiene
`begin_tenant_purge` sin confirmar y, mientras tanto, otra conexión intenta reactivar el tenant. La reactivación
tiene que quedar esperando el lock de la fila y, apenas el job confirma, fallar porque el tenant ya es 'purging'.
"""

import asyncio
import contextlib
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")


@pytest.fixture
async def tenant_vencido(db_superuser):
    tenant = uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug, status, deactivated_at) "
        "values ($1, 'Carrera', $2, 'inactive', now() - interval '100 days')",
        tenant,
        f"it-carrera-{tenant.hex[:8]}",
    )
    try:
        yield tenant
    finally:
        async with db_superuser.transaction():
            # Sin los triggers de esta transacción y sin `alter table`: ese pide un candado de tabla que queda
            # esperando a toda transacción ajena que haya escrito en audit_log (y bloquea a las que llegan después).
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", tenant)
            await db_superuser.execute("set local session_replication_role = origin")  # las cascadas de FK siguen
            await db_superuser.execute("delete from public.tenants where id = $1", tenant)


async def test_la_reactivacion_concurrente_espera_el_lock_y_falla_al_confirmarse_la_purga(
    conectar_como, db_superuser_aparte, tenant_vencido, db_superuser, esperar_bloqueada
):
    job = await conectar_como("purge_job")
    admin = db_superuser_aparte
    confirmada = False
    tx = job.transaction()
    reactivar = None
    try:
        await tx.start()
        await job.execute("select public.begin_tenant_purge($1)", tenant_vencido)

        reactivar = asyncio.ensure_future(
            admin.execute("update public.tenants set status = 'active' where id = $1", tenant_vencido)
        )
        await esperar_bloqueada(db_superuser, admin, reactivar)  # espera el lock de la purga en curso

        await tx.commit()
        confirmada = True
        with pytest.raises(asyncpg.CheckViolationError):
            await asyncio.wait_for(reactivar, timeout=10)
    finally:
        # Pase lo que pase, la transacción de la purga no queda abierta con el lock de la fila y la espera pendiente
        # se cancela: si no, la limpieza del fixture esperaría a una conexión que ya nadie va a cerrar.
        if not confirmada:
            with contextlib.suppress(asyncpg.InterfaceError):  # la transacción ni llegó a empezar
                await tx.rollback()
        if reactivar is not None and not reactivar.done():
            reactivar.cancel()

    en_lista = await job.fetchval(
        "select count(*) from public.list_tenants_due_for_purge() where tenant_id = $1", tenant_vencido
    )
    assert en_lista == 1  # sigue en la lista del job: la purga se retoma
    assert await admin.fetchval("select status from public.tenants where id = $1", tenant_vencido) == "purging"


async def test_si_la_reactivacion_gana_la_purga_se_rechaza(conectar_como, db_superuser, tenant_vencido):
    """El orden inverso: reactivado primero (dentro de la gracia efectiva), begin_tenant_purge ya no aplica."""
    await db_superuser.execute("update public.tenants set status = 'active' where id = $1", tenant_vencido)
    job = await conectar_como("purge_job")
    with pytest.raises(asyncpg.CheckViolationError, match="purga rechazada"):
        await job.execute("select public.begin_tenant_purge($1)", tenant_vencido)
    assert await db_superuser.fetchval("select status from public.tenants where id = $1", tenant_vencido) == "active"
