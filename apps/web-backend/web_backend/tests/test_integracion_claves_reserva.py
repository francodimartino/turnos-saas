"""Claves de idempotencia de las reservas web con Postgres real y conexiones simultáneas del rol `web_reservas`.

Lo que pgTAP no puede probar porque corre en una sola conexión: dos pedidos con la misma clave al mismo tiempo
terminan en un solo turno, el segundo espera al primero y recibe su turno, y si el primero se cae el segundo toma la
clave. También el aislamiento entre dos negocios con el rol real de la base.
"""

import asyncio
import uuid

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from platform_tenancy import tenant_tx  # noqa: E402

from web_backend.tests.avance import CORTE_SI_SE_CUELGA_SEG  # noqa: E402
from web_backend.tests.test_integracion import _borrar, _catalogo, _negocio, _PoolDeUnaConexion  # noqa: E402

HUELLA = "a" * 64
OTRA_HUELLA = "b" * 64
CLAVE = "clave-de-prueba-0001"

_RECLAMAR = "select resultado, turno_id from public.reclamar_clave_reserva_web($1, $2, $3, $4)"
_TURNO = (
    "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
    "values ($1, $2, $3, $4, $5, tstzrange('2031-03-03 10:00+00', '2031-03-03 10:30+00'), 'confirmed')"
)


@pytest.fixture
async def escenario(db_superuser):
    """Dos negocios con su catálogo y una ficha cada uno (más una segunda ficha del primero)."""
    sufijo = uuid.uuid4().hex[:8]
    a = await _negocio(db_superuser, nombre="Estética Sol", slug=f"it-clv-a-{sufijo}")
    b = await _negocio(db_superuser, nombre="Barbería Luna", slug=f"it-clv-b-{sufijo}")
    s_a, p_a = await _catalogo(db_superuser, a, servicio="Corte", profesional="Ana")
    s_b, p_b = await _catalogo(db_superuser, b, servicio="Barba", profesional="Beto")
    fichas = {}
    for nombre, tenant in (("a1", a), ("a2", a), ("b1", b)):
        fichas[nombre] = uuid.uuid4()
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name) values ($1, $2, $3)",
            fichas[nombre],
            tenant,
            f"Ficha {nombre}",
        )
    try:
        yield {"a": a, "b": b, "s_a": s_a, "p_a": p_a, "s_b": s_b, "p_b": p_b, **fichas}
    finally:
        for tabla in ("claves_reserva_web", "bookings", "end_customers", "professional_services", "availability_rules"):
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608
        for tabla in ("professionals", "services"):
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", [a, b])  # noqa: S608
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", [a, b])


async def _reclamar(tx, ficha, clave, huella, turno):
    fila = await tx.fetchrow(_RECLAMAR, ficha, clave, huella, turno)
    return fila["resultado"], fila["turno_id"]


class _Retencion:
    """Quien reclama la clave avisa y no cierra su transacción hasta que la prueba lo suelta."""

    def __init__(self):
        self.reclamada, self.soltar = asyncio.Event(), asyncio.Event()

    async def retener(self):
        self.reclamada.set()
        await asyncio.wait_for(self.soltar.wait(), CORTE_SI_SE_CUELGA_SEG)

    async def esperar_reclamo(self):
        await asyncio.wait_for(self.reclamada.wait(), CORTE_SI_SE_CUELGA_SEG)


async def _reservar_con_clave(conn, escenario, clave=CLAVE, huella=HUELLA, *, retencion=None):
    """Lo que hará el servicio: en una transacción, reclamar la clave y crear el turno solo si es nueva."""
    turno = uuid.uuid4()
    async with tenant_tx(_PoolDeUnaConexion(conn), escenario["a"]) as tx:
        resultado, id_turno = await _reclamar(tx, escenario["a1"], clave, huella, turno)
        if resultado == "nueva":
            if retencion:
                await retencion.retener()
            await tx.execute(_TURNO, turno, escenario["a"], escenario["a1"], escenario["s_a"], escenario["p_a"])
    return resultado, id_turno


async def _contar(db, tabla, tenant):
    return await db.fetchval(f"select count(*) from public.{tabla} where tenant_id = $1", tenant)  # noqa: S608


async def test_cinco_pedidos_simultaneos_con_la_misma_clave_crean_un_solo_turno(conectar_como, escenario, db_superuser):
    conexiones = [await conectar_como("web_reservas") for _ in range(5)]
    retencion = _Retencion()
    tareas = [asyncio.create_task(_reservar_con_clave(c, escenario, retencion=retencion)) for c in conexiones]
    await retencion.esperar_reclamo()

    async def las_otras_esperan():
        consulta = "select count(*) from pg_stat_activity where pid = any($1::int[]) and wait_event_type = 'Lock'"
        pids = [c.get_server_pid() for c in conexiones]
        while await db_superuser.fetchval(consulta, pids) != 4:  # noqa: ASYNC110 - lo que se mira está en la base
            await asyncio.sleep(0.02)

    await asyncio.wait_for(las_otras_esperan(), CORTE_SI_SE_CUELGA_SEG)
    retencion.soltar.set()
    resultados = await asyncio.gather(*tareas)
    assert sorted(r for r, _ in resultados) == ["nueva"] + ["repetida"] * 4
    assert len({t for _, t in resultados}) == 1
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 1
    turno = await db_superuser.fetchval("select id from public.bookings where tenant_id = $1", escenario["a"])
    assert turno == resultados[0][1]


async def test_el_segundo_pedido_espera_al_primero_y_recibe_su_turno(
    conectar_como, escenario, db_superuser, esperar_bloqueada
):
    primera, segunda = await conectar_como("web_reservas"), await conectar_como("web_reservas")
    retencion = _Retencion()
    primero = asyncio.create_task(_reservar_con_clave(primera, escenario, retencion=retencion))
    await retencion.esperar_reclamo()  # reclamó la clave y todavía no cerró su transacción
    pendiente = asyncio.create_task(_reservar_con_clave(segunda, escenario))
    await esperar_bloqueada(db_superuser, segunda, pendiente)
    retencion.soltar.set()
    segundo = await asyncio.wait_for(pendiente, CORTE_SI_SE_CUELGA_SEG)
    resultado_primero = await primero
    assert resultado_primero[0] == "nueva"
    assert segundo == ("repetida", resultado_primero[1])
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1


async def test_si_el_primero_se_cae_el_segundo_toma_la_clave(conectar_como, escenario, db_superuser, esperar_bloqueada):
    primera, segunda = await conectar_como("web_reservas"), await conectar_como("web_reservas")

    retencion = _Retencion()

    async def _que_falla():
        async with tenant_tx(_PoolDeUnaConexion(primera), escenario["a"]) as tx:
            resultado, _ = await _reclamar(tx, escenario["a1"], CLAVE, HUELLA, uuid.uuid4())
            assert resultado == "nueva"
            await retencion.retener()
            raise RuntimeError("el pedido se cayó después de reclamar la clave")

    caido = asyncio.create_task(_que_falla())
    await retencion.esperar_reclamo()
    pendiente = asyncio.create_task(_reservar_con_clave(segunda, escenario))
    await esperar_bloqueada(db_superuser, segunda, pendiente)
    retencion.soltar.set()
    resultado, turno = await asyncio.wait_for(pendiente, CORTE_SI_SE_CUELGA_SEG)
    with pytest.raises(RuntimeError):
        await caido
    assert resultado == "nueva"
    assert await _contar(db_superuser, "bookings", escenario["a"]) == 1
    assert await db_superuser.fetchval("select booking_id from public.claves_reserva_web") == turno


async def test_la_misma_clave_con_otro_pedido_es_un_conflicto_aunque_sea_simultanea(
    conectar_como, escenario, db_superuser, esperar_bloqueada
):
    primera, segunda = await conectar_como("web_reservas"), await conectar_como("web_reservas")
    retencion = _Retencion()
    primero = asyncio.create_task(_reservar_con_clave(primera, escenario, retencion=retencion))
    await retencion.esperar_reclamo()
    pendiente = asyncio.create_task(_reservar_con_clave(segunda, escenario, huella=OTRA_HUELLA))
    await esperar_bloqueada(db_superuser, segunda, pendiente)
    retencion.soltar.set()
    assert await asyncio.wait_for(pendiente, CORTE_SI_SE_CUELGA_SEG) == ("conflicto", None)
    assert (await primero)[0] == "nueva"


async def test_una_clave_no_cruza_fichas(conectar_como, escenario, db_superuser):
    conn = await conectar_como("web_reservas")
    turno_1, turno_2 = uuid.uuid4(), uuid.uuid4()
    async with tenant_tx(_PoolDeUnaConexion(conn), escenario["a"]) as tx:
        assert await _reclamar(tx, escenario["a1"], CLAVE, HUELLA, turno_1) == ("nueva", turno_1)
        assert await _reclamar(tx, escenario["a2"], CLAVE, HUELLA, turno_2) == ("nueva", turno_2)
        # con el contexto de A, la ficha de B no existe
        assert (await _reclamar(tx, escenario["b1"], CLAVE, HUELLA, uuid.uuid4()))[0] == "ficha_inexistente"
        await tx.execute(_TURNO, turno_1, escenario["a"], escenario["a1"], escenario["s_a"], escenario["p_a"])
        await tx.execute(
            "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, "
            "status) values ($1, $2, $3, $4, $5, tstzrange('2031-03-03 11:00+00', '2031-03-03 11:30+00'), 'confirmed')",
            turno_2,
            escenario["a"],
            escenario["a2"],
            escenario["s_a"],
            escenario["p_a"],
        )
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 2
    assert await _contar(db_superuser, "claves_reserva_web", escenario["b"]) == 0


async def test_el_rol_de_la_web_no_ve_la_tabla_y_cada_negocio_tiene_sus_claves(conectar_como, escenario, db_superuser):
    conn = await conectar_como("web_reservas")
    pool = _PoolDeUnaConexion(conn)
    turno_a, turno_b = uuid.uuid4(), uuid.uuid4()
    async with tenant_tx(pool, escenario["a"]) as tx:
        assert (await _reclamar(tx, escenario["a1"], CLAVE, HUELLA, turno_a))[0] == "nueva"
        await tx.execute(_TURNO, turno_a, escenario["a"], escenario["a1"], escenario["s_a"], escenario["p_a"])
    async with tenant_tx(pool, escenario["b"]) as tx:
        # la misma clave con el contexto de B es otra reserva: el turno de A no se devuelve
        resultado, turno = await _reclamar(tx, escenario["b1"], CLAVE, HUELLA, turno_b)
        assert (resultado, turno) == ("nueva", turno_b)
        await tx.execute(_TURNO, turno_b, escenario["b"], escenario["b1"], escenario["s_b"], escenario["p_b"])
    assert await _contar(db_superuser, "claves_reserva_web", escenario["a"]) == 1
    assert await _contar(db_superuser, "claves_reserva_web", escenario["b"]) == 1
    async with tenant_tx(pool, escenario["a"]) as tx:
        # reintento en A: devuelve el turno de A y no toca lo de B
        assert await _reclamar(tx, escenario["a1"], CLAVE, HUELLA, uuid.uuid4()) == ("repetida", turno_a)
    for consulta in (
        "select count(*) from public.claves_reserva_web",
        "update public.claves_reserva_web set huella = repeat('c', 64)",
        "delete from public.claves_reserva_web",
    ):
        with pytest.raises(Exception) as error:  # noqa: B017, PT011
            async with tenant_tx(pool, escenario["a"]) as tx:
                await tx.execute(consulta)
        assert getattr(error.value, "sqlstate", None) == "42501"
    assert await _contar(db_superuser, "claves_reserva_web", escenario["b"]) == 1
