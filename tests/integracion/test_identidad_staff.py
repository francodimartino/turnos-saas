"""get_tenant_staff_identity con conexiones reales de cada rol de login (depende de session_user)."""

import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")


@pytest.fixture
async def escenario(db_superuser):
    s = uuid.uuid4().hex[:8]
    a, b = uuid.uuid4(), uuid.uuid4()
    cuenta_a, cuenta_b = uuid.uuid4(), uuid.uuid4()
    tu_a, tu_pend, tu_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'A', $2), ($3, 'B', $4)",
        a,
        f"it-id-a-{s}",
        b,
        f"it-id-b-{s}",
    )
    await db_superuser.execute(
        "insert into auth.users (id, email, raw_user_meta_data) values "
        "($1, $2, '{\"full_name\": \"Ana Prueba\"}'::jsonb), ($3, $4, '{}'::jsonb)",
        cuenta_a,
        f"ana-{s}@ejemplo.invalid",
        cuenta_b,
        f"bruno-{s}@ejemplo.invalid",
    )
    await db_superuser.execute(
        "insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, aceptada_at) "
        "values ($1, $2, $3, true, now())",
        tu_a,
        a,
        cuenta_a,
    )
    await db_superuser.execute(
        "insert into public.tenant_users (id, tenant_id, pending_invite_email, pending_invite_name) "
        "values ($1, $2, $3, $4)",
        tu_pend,
        a,
        f"pendiente-{s}@ejemplo.invalid",
        f"Pendiente {s}",
    )
    await db_superuser.execute(
        "insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, aceptada_at) "
        "values ($1, $2, $3, true, now())",
        tu_b,
        b,
        cuenta_b,
    )
    try:
        yield {"s": s, "a": a, "b": b, "tu_a": tu_a, "tu_pend": tu_pend, "tu_b": tu_b}
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.tenant_users where tenant_id = any($1::uuid[])", [a, b])
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", [a, b])
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", [cuenta_a, cuenta_b])


async def _llamar(conn, pedido, contexto=None):
    tx = conn.transaction()
    await tx.start()
    try:
        if contexto is not None:
            await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(contexto))
        return await conn.fetch("select * from public.get_tenant_staff_identity($1)", pedido)
    finally:
        await tx.rollback()


async def test_dashboard_ve_nombre_email_y_pendiente_de_su_tenant(conectar_como, escenario):
    conn = await conectar_como("dashboard_service")
    filas = {f["tenant_user_id"]: f for f in await _llamar(conn, escenario["a"], escenario["a"])}
    assert set(filas) == {escenario["tu_a"], escenario["tu_pend"]}
    assert filas[escenario["tu_a"]]["email"] == f"ana-{escenario['s']}@ejemplo.invalid"
    assert filas[escenario["tu_a"]]["nombre"] == "Ana Prueba"
    assert filas[escenario["tu_pend"]]["email"] == f"pendiente-{escenario['s']}@ejemplo.invalid"
    assert filas[escenario["tu_pend"]]["nombre"] == f"Pendiente {escenario['s']}"


async def test_dashboard_sin_nombre_en_metadata_devuelve_null(conectar_como, escenario):
    conn = await conectar_como("dashboard_service")
    filas = await _llamar(conn, escenario["b"], escenario["b"])
    assert len(filas) == 1 and filas[0]["nombre"] is None


async def test_dashboard_no_puede_pedir_un_tenant_ajeno(conectar_como, escenario):
    conn = await conectar_como("dashboard_service")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await _llamar(conn, escenario["b"], escenario["a"])


async def test_dashboard_sin_contexto_de_tenant_es_rechazado(conectar_como, escenario):
    conn = await conectar_como("dashboard_service")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await _llamar(conn, escenario["a"])


async def test_platform_admin_lee_cualquier_tenant(conectar_como, escenario):
    conn = await conectar_como("platform_admin")
    assert len(await _llamar(conn, escenario["a"])) == 2
    assert len(await _llamar(conn, escenario["b"])) == 1


@pytest.mark.parametrize("rol", ["bot_service", "scheduler_job", "purge_job", "platform_admin_readonly"])
async def test_rol_no_autorizado_es_rechazado(conectar_como, escenario, rol):
    conn = await conectar_como(rol)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await _llamar(conn, escenario["a"], escenario["a"])


async def test_la_misma_cuenta_en_dos_negocios_muestra_en_cada_uno_solo_su_nombre(
    conectar_como, db_superuser, escenario
):
    cuenta = await db_superuser.fetchval(
        "select auth_user_id from public.tenant_users where id = $1", escenario["tu_a"]
    )
    await db_superuser.execute(
        "update public.tenant_users set display_name = 'Ana en A' where id = $1", escenario["tu_a"]
    )
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id, display_name, aceptada_at) "
        "values ($1, $2, 'Ana en B', now())",
        escenario["b"],
        cuenta,
    )
    conn = await conectar_como("dashboard_service")
    en_a = [f["nombre"] for f in await _llamar(conn, escenario["a"], escenario["a"])]
    en_b = [f["nombre"] for f in await _llamar(conn, escenario["b"], escenario["b"])]
    assert "Ana en A" in en_a and "Ana en B" not in en_a and "Ana Prueba" not in en_a
    assert "Ana en B" in en_b and "Ana en A" not in en_b and "Ana Prueba" not in en_b


@pytest.mark.parametrize("estado", ["sin_aceptar", "dada_de_baja"])
async def test_el_negocio_no_ve_los_datos_nuevos_y_soporte_si(conectar_como, db_superuser, escenario, estado):
    s = escenario["s"]
    fila, cuenta = uuid.uuid4(), uuid.uuid4()
    viejo, nuevo = f"viejo-{s}@ejemplo.invalid", f"nuevo-{s}@ejemplo.invalid"
    await db_superuser.execute(
        'insert into auth.users (id, email, raw_user_meta_data) values ($1, $2, \'{"full_name": "Viejo"}\'::jsonb)',
        cuenta,
        viejo,
    )
    try:
        await db_superuser.execute(
            "insert into public.tenant_users (id, tenant_id, auth_user_id, aceptada_at) "
            "values ($1, $2, $3, case when $4 then now() end)",
            fila,
            escenario["a"],
            cuenta,
            estado == "dada_de_baja",
        )
        if estado == "dada_de_baja":
            # La baja la hace el panel, con su rol: el disparador guarda lo que el negocio veía.
            panel = await conectar_como("dashboard_service")
            async with panel.transaction():
                await panel.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["a"]))
                await panel.execute("update public.tenant_users set is_active = false where id = $1", fila)
        await db_superuser.execute(
            'update auth.users set email = $2, raw_user_meta_data = \'{"full_name": "Nuevo"}\'::jsonb where id = $1',
            cuenta,
            nuevo,
        )

        panel = await conectar_como("dashboard_service")
        vista = {f["tenant_user_id"]: f for f in await _llamar(panel, escenario["a"], escenario["a"])}[fila]
        assert vista["email"] == viejo
        assert vista["nombre"] == ("Viejo" if estado == "dada_de_baja" else None)

        if estado == "dada_de_baja":
            # Reactivar y volver a dar de baja desde el panel no descongela lo conocido.
            for activo in (True, False, True):
                async with panel.transaction():
                    await panel.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["a"]))
                    await panel.execute("update public.tenant_users set is_active = $2 where id = $1", fila, activo)
                vista = {f["tenant_user_id"]: f for f in await _llamar(panel, escenario["a"], escenario["a"])}[fila]
                assert (vista["email"], vista["nombre"]) == (viejo, "Viejo")

        soporte = await conectar_como("platform_admin")
        vista = {f["tenant_user_id"]: f for f in await _llamar(soporte, escenario["a"])}[fila]
        assert (vista["email"], vista["nombre"]) == (nuevo, "Nuevo")
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.tenant_users where id = $1", fila)
            await db_superuser.execute("delete from auth.users where id = $1", cuenta)
