"""Poda global de los datos efímeros de la web con conexiones reales y simultáneas.

Lo que pgTAP no puede probar porque corre en una sola conexión: la poda no espera ni choca con las filas que otra
transacción tiene tomadas (un pedido de reserva en curso), y correr a la vez con reservas que podan por su cuenta no
provoca interbloqueos. También el aislamiento entre dos negocios con los roles reales (no superusuario).
"""

import asyncio
import uuid
from datetime import timedelta

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from platform_tenancy import tenant_tx  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _catalogo, _negocio, _PoolDeUnaConexion  # noqa: E402

PODAR = "select codigos, reservas_ip, fallos, claves from public.podar_datos_web_vencidos()"
HUELLA = "a" * 64


@pytest.fixture
async def escenario(db_superuser):
    """Dos negocios con una ficha cada uno y datos vencidos y vigentes en las cuatro tablas."""
    sufijo = uuid.uuid4().hex[:8]
    a = await _negocio(db_superuser, nombre="Estética Sol", slug=f"it-poda-a-{sufijo}")
    b = await _negocio(db_superuser, nombre="Barbería Luna", slug=f"it-poda-b-{sufijo}")
    s_a, p_a = await _catalogo(db_superuser, a, servicio="Corte", profesional="Ana")
    fichas = {}
    for nombre, tenant in (("a", a), ("b", b)):
        fichas[f"ficha_{nombre}"] = uuid.uuid4()
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name) values ($1, $2, $3)",
            fichas[f"ficha_{nombre}"],
            tenant,
            f"Ficha {nombre}",
        )
    try:
        yield {"a": a, "b": b, "s_a": s_a, "p_a": p_a, **fichas}
    finally:
        for tabla in (
            "claves_reserva_web",
            "codigos_web",
            "reservas_web_ip",
            "fallos_codigo_web",
            "bookings",
            "end_customers",
            "professional_services",
            "availability_rules",
        ):
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608
        for tabla in ("professionals", "services"):
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", [a, b])


async def _sembrar(db, escenario, *, claves_vencidas=3, marca="x"):
    """Filas vencidas (2 horas; 3 días las claves) y una vigente por tabla en cada negocio, sin los triggers."""
    await db.execute("set session_replication_role = replica")
    try:
        for tenant in (escenario["a"], escenario["b"]):
            for edad in (timedelta(hours=2), timedelta(minutes=5)):
                await db.execute(
                    "insert into public.codigos_web (tenant_id, email_hash, codigo_hash, created_at, expira_at) "
                    "values ($1, repeat('1', 64), repeat('2', 64), now() - $2::interval, "
                    "now() - $2::interval + interval '5 minutes')",
                    tenant,
                    edad,
                )
                await db.execute(
                    "insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) "
                    "values ($1, repeat('3', 64), now() - $2::interval)",
                    tenant,
                    edad,
                )
                await db.execute(
                    "insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash, created_at) "
                    "values ($1, repeat('4', 64), repeat('5', 64), now() - $2::interval)",
                    tenant,
                    edad,
                )
            ficha = await db.fetchval("select id from public.end_customers where tenant_id = $1", tenant)
            for i in range(claves_vencidas):
                await db.execute(
                    "insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella, "
                    "created_at) values ($1, $2, $3, gen_random_uuid(), $4, now() - interval '3 days')",
                    tenant,
                    ficha,
                    f"{marca}-vencida-{i:04d}",
                    HUELLA,
                )
            await db.execute(
                "insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella) "
                "values ($1, $2, $3, gen_random_uuid(), $4)",
                tenant,
                ficha,
                f"{marca}-vigente-0001",
                HUELLA,
            )
    finally:
        await db.execute("set session_replication_role = origin")


async def _podar_con_tope(job, db_superuser, segundos=90):
    """Corre la poda y, si no termina, falla mostrando qué hace cada sesión de la base (en vez de colgar el CI)."""
    tarea = asyncio.ensure_future(job.fetchrow(PODAR))
    terminadas, _ = await asyncio.wait({tarea}, timeout=segundos)
    if not terminadas:
        sesiones = await db_superuser.fetch(
            "select pid, state, wait_event_type, wait_event, now() - query_start as desde, left(query, 90) as consulta "
            "from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid()"
        )
        tarea.cancel()
        pytest.fail(f"la poda tardó más de {segundos} s: " + "; ".join(str(dict(f)) for f in sesiones))
    return tarea.result()


async def _contar(db, tabla, tenant):
    return await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", tenant)  # noqa: S608


async def test_la_poda_borra_lo_vencido_de_todos_los_negocios_con_el_rol_del_job(
    conectar_como, escenario, db_superuser
):
    await _sembrar(db_superuser, escenario)
    job = await conectar_como("scheduler_job")
    fila = await job.fetchrow(PODAR)
    assert (fila["codigos"], fila["reservas_ip"], fila["fallos"], fila["claves"]) == (2, 2, 2, 6)
    for tenant in (escenario["a"], escenario["b"]):
        for tabla in ("codigos_web", "reservas_web_ip", "fallos_codigo_web", "claves_reserva_web"):
            assert await _contar(db_superuser, tabla, tenant) == 1, tabla
    fila = await job.fetchrow(PODAR)
    assert (fila["codigos"], fila["reservas_ip"], fila["fallos"], fila["claves"]) == (0, 0, 0, 0)


@pytest.mark.parametrize("rol", ["web_reservas", "bot_service", "dashboard_service", "enviador", "purge_job"])
async def test_ningun_otro_rol_ejecuta_la_poda(conectar_como, escenario, db_superuser, rol):
    await _sembrar(db_superuser, escenario)
    conn = await conectar_como(rol)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.fetchrow(PODAR)
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 4


_TOMADAS = {
    "claves_reserva_web": "created_at < now() - interval '1 day'",
    "codigos_web": "created_at < now() - interval '1 hour'",
    "reservas_web_ip": "created_at < now() - interval '1 hour'",
    "fallos_codigo_web": "created_at < now() - interval '1 hour'",
}


@pytest.mark.parametrize("tabla", sorted(_TOMADAS))
async def test_la_poda_no_espera_ni_borra_las_filas_que_otro_pedido_tiene_tomadas(
    conectar_como, escenario, db_superuser, database_url, tabla
):
    await _sembrar(db_superuser, escenario)
    job = await conectar_como("scheduler_job")
    ocupada = await asyncpg.connect(database_url)
    try:
        tx = ocupada.transaction()
        await tx.start()
        # un pedido en curso tiene tomadas las filas vencidas del negocio A de esa tabla y todavía no cerró
        tomadas = await ocupada.fetch(
            f"select 1 from public.{tabla} where tenant_id = $1 and {_TOMADAS[tabla]} for update",  # noqa: S608
            escenario["a"],
        )
        assert tomadas
        fila = await asyncio.wait_for(job.fetchrow(PODAR), timeout=10)  # sin esperar el cierre de la otra conexión
        restantes = await _contar(db_superuser, tabla, escenario["a"])
        assert restantes == len(tomadas) + 1  # las tomadas más la vigente: no se borraron
        assert await _contar(db_superuser, tabla, escenario["b"]) == 1  # lo del otro negocio sí se podó
        total = sum(fila[c] for c in ("codigos", "reservas_ip", "fallos", "claves"))
        assert total == 12 - len(tomadas)  # 2 negocios x (1 + 1 + 1 + 3) vencidas, menos las tomadas
        await tx.rollback()
    finally:
        await ocupada.close()
    fila = await job.fetchrow(PODAR)  # ya sin nadie que las tenga: se podan
    assert sum(fila[c] for c in ("codigos", "reservas_ip", "fallos", "claves")) == len(tomadas)
    assert await _contar(db_superuser, tabla, escenario["a"]) == 1


async def test_podas_y_reservas_simultaneas_no_se_traban_ni_fallan(conectar_como, escenario, db_superuser):
    """La poda del job y las que hace cada reserva (con filas vencidas de todos los negocios) a la vez: sin deadlock."""
    await _sembrar(db_superuser, escenario, claves_vencidas=200)
    jobs = [await conectar_como("scheduler_job") for _ in range(4)]
    webs = [await conectar_como("web_reservas") for _ in range(6)]

    async def _reservar(conn, i):
        turno = uuid.uuid4()
        async with tenant_tx(_PoolDeUnaConexion(conn), escenario["a"]) as tx:
            fila = await tx.fetchrow(
                "select resultado from public.reclamar_clave_reserva_web($1, $2, $3, $4)",
                escenario["ficha_a"],
                f"reserva-simultanea-{i:04d}",
                HUELLA,
                turno,
            )
            await tx.execute(
                "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, "
                "time_range, status) values ($1, $2, $3, $4, $5, "
                "tstzrange('2031-03-03 10:00+00'::timestamptz + make_interval(hours => $6::int), "
                "'2031-03-03 10:30+00'::timestamptz + make_interval(hours => $6::int)), 'confirmed')",
                turno,
                escenario["a"],
                escenario["ficha_a"],
                escenario["s_a"],
                escenario["p_a"],
                i,
            )
        return fila["resultado"]

    async def _podar(conn):
        for _ in range(3):
            await conn.fetchrow(PODAR)

    tareas = [_podar(c) for c in jobs] + [_reservar(c, i) for i, c in enumerate(webs)]
    resultados = await asyncio.wait_for(asyncio.gather(*tareas), timeout=60)  # una excepción (deadlock) hace fallar
    assert resultados[len(jobs) :] == ["nueva"] * len(webs)
    await jobs[0].fetchrow(PODAR)  # sin nadie más trabajando: lo que quedó tomado en la carrera se poda ahora
    vencidas = await db_superuser.fetchval(
        "select count(*) from public.claves_reserva_web where created_at < now() - interval '24 hours'"
    )
    assert vencidas == 0


async def test_aislamiento_entre_negocios_con_los_roles_reales(conectar_como, escenario, db_superuser):
    await _sembrar(db_superuser, escenario)
    web = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(web)
    async with tenant_tx(pool, escenario["a"]) as tx:
        assert await tx.fetchval("select count(*) from public.fallos_codigo_web") == 2
        assert (
            await tx.fetchval("select count(*) from public.fallos_codigo_web where tenant_id = $1", escenario["b"]) == 0
        )
    for consulta, args in (
        ("delete from public.fallos_codigo_web", ()),
        ("update public.reservas_web_ip set created_at = now()", ()),
        ("select count(*) from public.claves_reserva_web", ()),
        (
            "insert into public.fallos_codigo_web (tenant_id, email_hash, ip_hash) "
            "values ($1, repeat('f', 64), repeat('f', 64))",
            (escenario["b"],),
        ),
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with tenant_tx(pool, escenario["a"]) as tx:
                await tx.execute(consulta, *args)
    assert await _contar(db_superuser, "fallos_codigo_web", escenario["b"]) == 2
    assert await _contar(db_superuser, "reservas_web_ip", escenario["b"]) == 2
    assert await _contar(db_superuser, "claves_reserva_web", escenario["b"]) == 4


async def test_cada_corrida_borra_como_maximo_cien_lotes_por_tabla_y_la_siguiente_sigue(
    conectar_como, escenario, db_superuser
):
    """Tope de 100 lotes de 1000 filas por tabla y por corrida: lo que sobra lo borra la corrida siguiente."""
    await db_superuser.execute("set session_replication_role = replica")
    try:
        await db_superuser.execute(
            "insert into public.reservas_web_ip (tenant_id, ip_hash, created_at) "
            "select $1, repeat('3', 64), now() - interval '2 hours' from generate_series(1, 100500)",
            escenario["a"],
        )
    finally:
        await db_superuser.execute("set session_replication_role = origin")
    await db_superuser.execute("analyze public.reservas_web_ip")  # estadísticas al día: plan estable en cada corrida
    job = await conectar_como("scheduler_job")

    primera = await _podar_con_tope(job, db_superuser)
    assert primera["reservas_ip"] == 100_000  # 100 lotes de 1000: el tope
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 500

    segunda = await _podar_con_tope(job, db_superuser)
    assert segunda["reservas_ip"] == 500
    assert await _contar(db_superuser, "reservas_web_ip", escenario["a"]) == 0
    assert (await _podar_con_tope(job, db_superuser))["reservas_ip"] == 0
