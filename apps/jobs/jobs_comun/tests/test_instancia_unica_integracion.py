"""El candado de una sola instancia contra Postgres real, con los roles reales de los jobs.

Dos conexiones distintas son dos procesos distintos para la base: el candado se decide en el servidor.
"""

import asyncio
from contextlib import asynccontextmanager

import pytest

from jobs_comun import clave_candado, instancia_unica

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")


class PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn
        self._turno = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self):
        async with self._turno:
            yield self._conn


@pytest.mark.parametrize("rol", ["scheduler_job", "purge_job"])
async def test_el_rol_del_job_puede_tomar_el_candado(conectar_como, rol):
    pool = PoolDeUnaConexion(await conectar_como(rol))
    async with instancia_unica(pool, f"it-rol-{rol}") as tomado:
        assert tomado is True


@pytest.mark.parametrize("rol", ["scheduler_job", "purge_job"])
async def test_la_segunda_instancia_no_lo_toma_mientras_la_primera_corre_y_si_cuando_termina(conectar_como, rol):
    primera = PoolDeUnaConexion(await conectar_como(rol))
    segunda = PoolDeUnaConexion(await conectar_como(rol))
    job = f"it-dos-{rol}"
    async with instancia_unica(primera, job) as tomado_1:
        assert tomado_1 is True
        async with instancia_unica(segunda, job) as tomado_2:
            assert tomado_2 is False
    async with instancia_unica(segunda, job) as tomado_3:
        assert tomado_3 is True


async def test_otro_job_no_se_bloquea_con_el_primero(conectar_como):
    uno = PoolDeUnaConexion(await conectar_como("scheduler_job"))
    otro = PoolDeUnaConexion(await conectar_como("purge_job"))
    async with instancia_unica(uno, "it-job-a") as a, instancia_unica(otro, "it-job-b") as b:
        assert (a, b) == (True, True)


async def test_si_el_primero_falla_el_candado_se_libera(conectar_como):
    primera = PoolDeUnaConexion(await conectar_como("scheduler_job"))
    segunda = PoolDeUnaConexion(await conectar_como("scheduler_job"))
    with pytest.raises(RuntimeError):
        async with instancia_unica(primera, "it-falla"):
            raise RuntimeError("se cayó el job")
    async with instancia_unica(segunda, "it-falla") as tomado:
        assert tomado is True


async def test_si_el_proceso_muere_la_base_cierra_su_conexion_y_el_candado_se_libera(conectar_como, db_superuser):
    conn_muerta = await conectar_como("scheduler_job")
    pid = await conn_muerta.fetchval("select pg_backend_pid()")
    resultado_muerte: list[str] = []
    tomado = asyncio.Event()
    seguir = asyncio.Event()

    async def proceso_que_muere():
        try:
            async with instancia_unica(PoolDeUnaConexion(conn_muerta), "it-muere") as ok:
                assert ok is True
                tomado.set()
                await seguir.wait()
        except Exception:  # noqa: BLE001 - la conexión murió a propósito: asyncpg lo informa con varios tipos de error
            resultado_muerte.append("conexion_cerrada")

    tarea = asyncio.ensure_future(proceso_que_muere())
    await asyncio.wait_for(tomado.wait(), timeout=10)
    otra = PoolDeUnaConexion(await conectar_como("scheduler_job"))
    async with instancia_unica(otra, "it-muere") as mientras_vive:
        assert mientras_vive is False

    await db_superuser.execute("select pg_terminate_backend($1)", pid)  # equivale a que el proceso desaparezca
    liberado = False
    for _ in range(50):
        async with instancia_unica(otra, "it-muere") as ahora:
            liberado = ahora
        if liberado:
            break
        await asyncio.sleep(0.1)
    seguir.set()
    await tarea
    assert resultado_muerte == ["conexion_cerrada"]
    assert liberado is True


def test_la_clave_del_candado_es_la_que_usa_la_base():
    assert clave_candado("vencimiento") == "job:vencimiento"
