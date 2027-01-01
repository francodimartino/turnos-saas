"""Unir fichas con el email y el canal verificado discordantes, con conexiones reales de cada rol.

Lo que pgTAP no prueba porque corre en una sola conexión: la puerta pública con el `session_user` real, la
concurrencia (dos uniones a la vez, una unión con un cambio de email) y el aislamiento entre negocios con roles que no
son superusuario.
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

CLAVE_HMAC = "channel_user_hmac_key"
UNIR = "select public.unir_end_customers($1, $2)"


@pytest.fixture
async def clave_hmac(db_superuser):
    existente = await db_superuser.fetchval("select id from vault.secrets where name = $1", CLAVE_HMAC)
    creada = None
    if existente is None:
        creada = await db_superuser.fetchval("select vault.create_secret($1, $2)", "clave-de-prueba-unir", CLAVE_HMAC)
    try:
        yield
    finally:
        if creada is not None:
            await db_superuser.execute("delete from vault.secrets where id = $1", creada)


@pytest.fixture
async def escenario(db_superuser, clave_hmac):
    """Dos negocios; en el A, una principal con email sin verificar y varias absorbidas con email verificado."""
    sufijo = uuid.uuid4().hex[:8]
    a, b = uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'A', $2), ($3, 'B', $4)",
        a,
        f"it-ue-a-{sufijo}",
        b,
        f"it-ue-b-{sufijo}",
    )
    fichas = {}
    for nombre in ("p", "a1", "a2", "b"):
        fichas[nombre] = uuid.uuid4()
        tenant = b if nombre == "b" else a
        email = f"{nombre}-{sufijo}@mail.com"
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name, email) values ($1, $2, $3, $4)",
            fichas[nombre],
            tenant,
            nombre,
            email,
        )
        if nombre != "p":
            await db_superuser.execute(
                "insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at) "
                "values ($1, $2, 'email', $3, now())",
                tenant,
                fichas[nombre],
                email,
            )
    try:
        yield {"a": a, "b": b, "sufijo": sufijo, **{f"ficha_{k}": v for k, v in fichas.items()}}
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", [a, b])
            await db_superuser.execute("set local session_replication_role = origin")
            for tabla in ("codigos_web", "sesiones_web", "canales_cliente", "notifications_log", "end_customers"):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", [a, b])


async def _contexto(conn, tenant):
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    await conn.execute("select set_config('app.current_actor_id', $1, true)", str(uuid.uuid4()))
    return tx


async def _unir(conn, tenant, principal, absorbida):
    """Une en su propia transacción; devuelve None si salió bien o el sqlstate del error de dominio."""
    tx = await _contexto(conn, tenant)
    try:
        await conn.execute(UNIR, principal, absorbida)
    except asyncpg.PostgresError as e:
        await tx.rollback()
        return e.sqlstate
    await tx.commit()
    return None


async def _estado(db, ficha):
    email = await db.fetchval("select email from public.end_customers where id = $1", ficha)
    verificados = await db.fetch(
        "select identificador from public.canales_cliente "
        "where end_customer_id = $1 and canal = 'email' and verificado_at is not null",
        ficha,
    )
    return email, [f["identificador"] for f in verificados]


async def test_la_puerta_publica_alinea_el_email_al_canal_verificado(conectar_como, db_superuser, escenario):
    conn = await conectar_como("dashboard_service")
    assert await _unir(conn, escenario["a"], escenario["ficha_p"], escenario["ficha_a1"]) is None
    esperado = f"a1-{escenario['sufijo']}@mail.com"
    assert await _estado(db_superuser, escenario["ficha_p"]) == (esperado, [esperado])
    descartado = await db_superuser.fetchval(
        "select metadata ->> 'email_descartado' from public.audit_log "
        "where action = 'customers_merged' and entity_id = $1",
        escenario["ficha_p"],
    )
    assert descartado == "true"


async def test_dos_uniones_simultaneas_sobre_la_misma_principal_dejan_una_sola_direccion(
    conectar_como, db_superuser, escenario
):
    c1 = await conectar_como("dashboard_service")
    c2 = await conectar_como("dashboard_service")
    resultados = await asyncio.gather(
        _unir(c1, escenario["a"], escenario["ficha_p"], escenario["ficha_a1"]),
        _unir(c2, escenario["a"], escenario["ficha_p"], escenario["ficha_a2"]),
    )
    # una gana; la otra encuentra otro email verificado en la principal y es un conflicto de dominio, nunca un 500
    assert sorted(r or "ok" for r in resultados) == ["UF003", "ok"]
    email, verificados = await _estado(db_superuser, escenario["ficha_p"])
    assert len(verificados) == 1 and email == verificados[0]


async def test_uniones_cruzadas_simultaneas_no_se_traban(conectar_como, escenario):
    c1 = await conectar_como("dashboard_service")
    c2 = await conectar_como("dashboard_service")
    resultados = await asyncio.wait_for(
        asyncio.gather(
            _unir(c1, escenario["a"], escenario["ficha_p"], escenario["ficha_a1"]),
            _unir(c2, escenario["a"], escenario["ficha_a1"], escenario["ficha_p"]),
        ),
        timeout=30,
    )
    assert all(r in (None, "UF002", "UF003") for r in resultados)
    assert None in resultados


async def test_union_simultanea_con_un_cambio_de_email_deja_la_ficha_coherente(
    conectar_como, db_superuser, escenario, esperar_bloqueada
):
    c_unir = await conectar_como("dashboard_service")
    c_email = await conectar_como("dashboard_service")

    unidas, soltar = asyncio.Event(), asyncio.Event()

    async def unir_lenta():
        tx = await _contexto(c_unir, escenario["a"])
        await c_unir.execute(UNIR, escenario["ficha_p"], escenario["ficha_a1"])
        unidas.set()
        await asyncio.wait_for(soltar.wait(), 60)  # sigue sin confirmar
        await tx.commit()

    async def cambiar_email():
        tx = await _contexto(c_email, escenario["a"])
        await c_email.execute(
            "update public.end_customers set email = $2 where id = $1",
            escenario["ficha_p"],
            f"nuevo-{escenario['sufijo']}@mail.com",
        )
        await tx.commit()

    union = asyncio.create_task(unir_lenta())
    await asyncio.wait_for(unidas.wait(), 60)
    cambio = asyncio.create_task(cambiar_email())
    await esperar_bloqueada(db_superuser, c_email, cambio)  # el cambio llega con la unión sin confirmar
    soltar.set()
    await asyncio.gather(union, cambio)
    email, verificados = await _estado(db_superuser, escenario["ficha_p"])
    assert email is not None
    assert verificados in ([], [email])


async def test_un_negocio_no_une_ni_ve_las_fichas_del_otro(conectar_como, db_superuser, escenario):
    conn = await conectar_como("dashboard_service")
    assert await _unir(conn, escenario["b"], escenario["ficha_b"], escenario["ficha_p"]) == "UF001"
    assert await _unir(conn, escenario["a"], escenario["ficha_p"], escenario["ficha_b"]) == "UF001"
    tx = await _contexto(conn, escenario["b"])
    try:
        assert await conn.fetchval("select count(*) from public.end_customers where id = $1", escenario["ficha_p"]) == 0
        assert (
            await conn.fetchval(
                "select count(*) from public.canales_cliente where end_customer_id = $1", escenario["ficha_a1"]
            )
            == 0
        )
        modificadas = await conn.execute(
            "update public.canales_cliente set verificado_at = null where end_customer_id = $1", escenario["ficha_a1"]
        )
        assert modificadas == "UPDATE 0"
    finally:
        await tx.rollback()
    assert (await _estado(db_superuser, escenario["ficha_p"]))[1] == []


@pytest.mark.parametrize("rol", ["bot_service", "web_reservas"])
async def test_otros_roles_no_pueden_unir(conectar_como, escenario, rol):
    conn = await conectar_como(rol)
    assert await _unir(conn, escenario["a"], escenario["ficha_p"], escenario["ficha_a1"]) == "42501"
