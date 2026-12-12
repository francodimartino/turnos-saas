"""Tests unitarios de platform_tenancy con una conexión falsa: verifican el orden de comandos."""

import asyncio
import time
import uuid
from contextlib import asynccontextmanager

import pytest

from platform_tenancy import (
    ACQUIRE_TIMEOUT_DEFECTO,
    COMMAND_TIMEOUT_DEFECTO,
    CONNECT_TIMEOUT_DEFECTO,
    TAMANOS_POOL,
    ContextoTenantInvalido,
    PoolConTimeout,
    admin_tx,
    opciones_pool,
    readonly_tx,
    tenant_tx,
)
from platform_tenancy.testing import TransaccionPorExecute

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
ACTOR = uuid.UUID("22222222-2222-2222-2222-222222222222")


class ConexionFalsa(TransaccionPorExecute):
    def __init__(self, falla_en: str | None = None):
        self.comandos: list[tuple[str, tuple]] = []
        self.falla_en = falla_en

    async def execute(self, sql: str, *args):
        self.comandos.append((sql, args))
        if self.falla_en and self.falla_en in sql:
            raise RuntimeError(f"falla simulada en {self.falla_en}")
        return "OK"

    async def fetch(self, sql: str, *args):
        self.comandos.append((sql, args))
        return []


class PoolFalso:
    def __init__(self, conexion: ConexionFalsa):
        self.conexion = conexion
        self.adquiridas = 0
        self.liberadas = 0

    @asynccontextmanager
    async def acquire(self):
        self.adquiridas += 1
        try:
            yield self.conexion
        finally:
            self.liberadas += 1


def _sqls(conn: ConexionFalsa) -> list[str]:
    return [c[0] for c in conn.comandos]


async def test_orden_begin_set_local_query_commit():
    conn = ConexionFalsa()
    pool = PoolFalso(conn)
    async with tenant_tx(pool, TENANT, ACTOR) as c:
        await c.fetch("select 1")
    sqls = _sqls(conn)
    assert sqls[0] == "BEGIN"
    assert "set_config('app.current_tenant_id'" in sqls[1]
    assert "set_config('app.current_actor_id'" in sqls[1]
    assert sqls[2] == "select 1"
    assert sqls[3] == "COMMIT"
    assert len(sqls) == 4
    assert pool.adquiridas == pool.liberadas == 1


async def test_contexto_va_parametrizado_no_interpolado():
    conn = ConexionFalsa()
    async with tenant_tx(PoolFalso(conn), TENANT, ACTOR):
        pass
    sql, args = conn.comandos[1]
    assert str(TENANT) not in sql and str(ACTOR) not in sql
    assert args == (str(TENANT), str(ACTOR))


async def test_acepta_tenant_como_string_y_actor_opcional():
    conn = ConexionFalsa()
    async with tenant_tx(PoolFalso(conn), str(TENANT)):
        pass
    assert conn.comandos[1][1] == (str(TENANT), "")


async def test_rollback_ante_excepcion_y_se_propaga():
    conn = ConexionFalsa()
    with pytest.raises(ValueError, match="boom"):
        async with tenant_tx(PoolFalso(conn), TENANT, ACTOR):
            raise ValueError("boom")
    sqls = _sqls(conn)
    assert sqls[-1] == "ROLLBACK"
    assert "COMMIT" not in sqls


async def test_rollback_si_falla_el_set_local():
    conn = ConexionFalsa(falla_en="set_config")
    with pytest.raises(RuntimeError):
        async with tenant_tx(PoolFalso(conn), TENANT, ACTOR):
            pytest.fail("no debe ejecutarse el cuerpo")
    assert _sqls(conn)[-1] == "ROLLBACK"


async def test_si_falla_el_rollback_se_propaga_el_error_original():
    conn = ConexionFalsa(falla_en="ROLLBACK")
    with pytest.raises(ValueError, match="original"):
        async with tenant_tx(PoolFalso(conn), TENANT):
            raise ValueError("original")


class _TxAsyncpgFalsa:
    """Imita `asyncpg.transaction.Transaction`: solo ella abre y cierra la transacción."""

    def __init__(self, conn: "ConexionAsyncpgFalsa", readonly: bool):
        self.conn = conn
        self.readonly = readonly

    async def __aenter__(self):
        self.conn.transaccion_abierta = True
        self.conn.readonly = self.readonly
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.conn.transaccion_abierta = False
        self.conn.cierre = "commit" if exc_type is None else "rollback"


class ConexionAsyncpgFalsa:
    """Conexión sin `BEGIN`/`COMMIT` por `execute`: cualquiera de esos comandos a mano hace fallar el test."""

    def __init__(self):
        self.transaccion_abierta = False
        self.readonly = None
        self.cierre: str | None = None
        self.sqls: list[str] = []
        self.en_transaccion_al_ejecutar: list[bool] = []

    def transaction(self, *, readonly: bool = False):
        return _TxAsyncpgFalsa(self, readonly)

    async def execute(self, sql: str, *args):
        assert sql.strip().upper() not in {"BEGIN", "BEGIN READ ONLY", "COMMIT", "ROLLBACK"}
        self.sqls.append(sql)
        self.en_transaccion_al_ejecutar.append(self.transaccion_abierta)
        return "OK"


@pytest.mark.parametrize(
    ("fabrica", "readonly"),
    [
        (lambda pool: tenant_tx(pool, TENANT, ACTOR), False),
        (lambda pool: admin_tx(pool, ACTOR), False),
        (lambda pool: readonly_tx(pool, TENANT, ACTOR), True),
    ],
)
async def test_la_transaccion_la_maneja_conn_transaction_y_el_contexto_va_dentro(fabrica, readonly):
    conn = ConexionAsyncpgFalsa()
    async with fabrica(PoolFalso(conn)):
        assert conn.transaccion_abierta
    assert conn.readonly is readonly
    assert conn.cierre == "commit" and not conn.transaccion_abierta
    assert "set_config" in conn.sqls[0] and "true" in conn.sqls[0]
    assert conn.en_transaccion_al_ejecutar == [True]


async def test_cancelacion_a_mitad_de_transaccion_devuelve_la_conexion_sin_transaccion_abierta():
    conn = ConexionAsyncpgFalsa()
    pool = PoolFalso(conn)
    dentro = asyncio.Event()

    async def trabajo():
        async with tenant_tx(pool, TENANT, ACTOR):
            dentro.set()
            await asyncio.sleep(60)

    tarea = asyncio.create_task(trabajo())
    await dentro.wait()
    assert conn.transaccion_abierta
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert conn.cierre == "rollback" and not conn.transaccion_abierta
    assert pool.adquiridas == pool.liberadas == 1


@pytest.mark.parametrize("invalido", [None, "", "no-es-uuid", 123, "1111"])
async def test_tenant_invalido_falla_sin_tocar_la_base(invalido):
    conn = ConexionFalsa()
    pool = PoolFalso(conn)
    with pytest.raises(ContextoTenantInvalido):
        async with tenant_tx(pool, invalido, ACTOR):
            pytest.fail("no debe ejecutarse el cuerpo")
    assert conn.comandos == []
    assert pool.adquiridas == 0


async def test_actor_invalido_falla():
    conn = ConexionFalsa()
    with pytest.raises(ContextoTenantInvalido):
        async with tenant_tx(PoolFalso(conn), TENANT, "basura"):
            pass
    assert conn.comandos == []


async def test_admin_tx_no_setea_tenant():
    conn = ConexionFalsa()
    async with admin_tx(PoolFalso(conn)) as c:
        await c.fetch("select 1")
    assert _sqls(conn) == ["BEGIN", "select 1", "COMMIT"]


async def test_admin_tx_con_actor_lo_setea_y_hace_rollback_ante_error():
    conn = ConexionFalsa()
    with pytest.raises(ValueError):
        async with admin_tx(PoolFalso(conn), actor_id=ACTOR):
            raise ValueError("x")
    assert "app.current_actor_id" in conn.comandos[1][0]
    assert "app.current_tenant_id" not in conn.comandos[1][0]
    assert _sqls(conn)[-1] == "ROLLBACK"


async def test_readonly_tx_abre_transaccion_de_solo_lectura_con_tenant_y_actor():
    conn = ConexionFalsa()
    async with readonly_tx(PoolFalso(conn), TENANT, ACTOR) as c:
        await c.fetch("select 1")
    sqls = _sqls(conn)
    assert sqls[0] == "BEGIN READ ONLY"
    assert "app.current_tenant_id" in sqls[1] and "app.current_actor_id" in sqls[1]
    assert conn.comandos[1][1] == (str(TENANT), str(ACTOR))
    assert sqls[2:] == ["select 1", "COMMIT"]


@pytest.mark.parametrize("invalido", [None, "", "no-es-uuid", 123])
async def test_readonly_tx_sin_tenant_valido_falla_sin_tocar_la_base(invalido):
    conn = ConexionFalsa()
    pool = PoolFalso(conn)
    with pytest.raises(ContextoTenantInvalido):
        async with readonly_tx(pool, invalido, ACTOR):
            pytest.fail("no debe ejecutarse el cuerpo")
    assert conn.comandos == []
    assert pool.adquiridas == 0


def test_opciones_pool_por_defecto_conserva_cache_de_asyncpg():
    assert "statement_cache_size" not in opciones_pool()


def test_opciones_pool_sin_cache_para_pooler_en_modo_transaccion():
    assert opciones_pool(statement_cache_size=0)["statement_cache_size"] == 0


def test_opciones_pool_rechaza_cache_negativo():
    with pytest.raises(ValueError):
        opciones_pool(statement_cache_size=-1)


# --- Pool: timeouts finitos por defecto y tamaños por servicio ---


def test_opciones_pool_trae_timeouts_finitos_por_defecto():
    o = opciones_pool()
    assert o["command_timeout"] == COMMAND_TIMEOUT_DEFECTO > 0
    assert o["timeout"] == CONNECT_TIMEOUT_DEFECTO > 0
    assert o["acquire_timeout"] == ACQUIRE_TIMEOUT_DEFECTO > 0


def test_opciones_pool_permite_sobrescribir_los_timeouts():
    o = opciones_pool(command_timeout=3.0, timeout=2.0, acquire_timeout=1.0)
    assert (o["command_timeout"], o["timeout"], o["acquire_timeout"]) == (3.0, 2.0, 1.0)


def test_tamanos_de_pool_por_servicio_en_un_solo_lugar():
    assert set(TAMANOS_POOL) == {"bot", "dashboard", "web", "admin", "admin_readonly", "jobs", "enviador"}
    for min_size, max_size in TAMANOS_POOL.values():
        assert 1 <= min_size <= max_size


def _asyncpg_falso(monkeypatch):
    import sys
    import types

    capturado = {}

    async def create_pool(dsn, **kw):
        capturado.update(kw)
        return object()

    monkeypatch.setitem(sys.modules, "asyncpg", types.SimpleNamespace(create_pool=create_pool))
    return capturado


def test_crear_pool_toma_los_tamanos_del_servicio(monkeypatch):
    from platform_tenancy import crear_pool

    capturado = _asyncpg_falso(monkeypatch)
    asyncio.run(crear_pool("dsn", servicio="admin_readonly"))
    assert (capturado["min_size"], capturado["max_size"]) == TAMANOS_POOL["admin_readonly"]


def test_crear_pool_servicio_desconocido_falla(monkeypatch):
    from platform_tenancy import crear_pool

    _asyncpg_falso(monkeypatch)
    with pytest.raises(ValueError):
        asyncio.run(crear_pool("dsn", servicio="nope"))


def test_crear_pool_explicito_pisa_el_tamano_del_servicio(monkeypatch):
    from platform_tenancy import crear_pool

    capturado = _asyncpg_falso(monkeypatch)
    asyncio.run(crear_pool("dsn", servicio="bot", max_size=2))
    assert capturado["max_size"] == 2


class _PoolAsyncpgFalso:
    """Imita Pool.acquire(timeout=...) de asyncpg con 1 conexión."""

    def __init__(self):
        self._libre = asyncio.Semaphore(1)

    @asynccontextmanager
    async def acquire(self, *, timeout=None):  # noqa: ASYNC109 - imita la firma de asyncpg.Pool.acquire
        await asyncio.wait_for(self._libre.acquire(), timeout)
        try:
            yield object()
        finally:
            self._libre.release()


async def test_segundo_acquire_con_pool_agotado_falla_por_timeout():
    pool = PoolConTimeout(_PoolAsyncpgFalso(), acquire_timeout=0.2)
    inicio = time.monotonic()
    async with pool.acquire():
        with pytest.raises(asyncio.TimeoutError):
            async with pool.acquire():
                pass
    assert time.monotonic() - inicio < 0.2 + 1.0


async def test_acquire_acepta_timeout_explicito():
    pool = PoolConTimeout(_PoolAsyncpgFalso(), acquire_timeout=30.0)
    async with pool.acquire():
        with pytest.raises(asyncio.TimeoutError):
            async with pool.acquire(timeout=0.1):
                pass


def test_pool_con_timeout_delega_el_resto_de_atributos():
    class Interno(_PoolAsyncpgFalso):
        def get_size(self):
            return 7

    assert PoolConTimeout(Interno(), acquire_timeout=1.0).get_size() == 7
