"""/health público: cientos de sondeos concurrentes no agotan el pool (resultado cacheado, un sondeo a la vez)."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from turnos_http import salud

from dashboard_backend.tests.soporte import PoolFalso, app_de_prueba, http


class PoolLento(PoolFalso):
    """Cuenta las conexiones tomadas y cuántas había en uso a la vez; el sondeo queda retenido."""

    def __init__(self):
        super().__init__()
        self.tomadas = 0
        self.en_uso = 0
        self.maximo = 0
        self.falla = None
        self.soltar = asyncio.Event()  # retiene el sondeo hasta que la prueba lo suelta

    @asynccontextmanager
    async def acquire(self):
        self.tomadas += 1
        self.en_uso += 1
        self.maximo = max(self.maximo, self.en_uso)
        try:
            await self.soltar.wait()
            if self.falla is not None:
                raise self.falla
            yield self.conn
        finally:
            self.en_uso -= 1


# Solo para que una prueba rota no se cuelgue.
CORTE_SI_SE_CUELGA_SEG = 60


@pytest.fixture(autouse=True)
def _vigencia_real(monkeypatch):
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 5.0)
    # Con la máquina cargada, atender los cien pedidos puede demorar más que el plazo del sondeo, que acá no se prueba.
    monkeypatch.setattr("dashboard_backend.app.TIMEOUT_HEALTH_SEG", 60.0)


async def _cien_a_la_vez(cliente, pool, monkeypatch):
    """Cien sondeos que llegan mientras el primero sigue sin respuesta de la base."""
    llegados, todos = [], asyncio.Event()
    real = salud.SondeoCacheado.ejecutar

    async def ejecutar(self, sondeo):
        llegados.append(self)
        if len(llegados) == 100:
            todos.set()
        await real(self, sondeo)

    monkeypatch.setattr(salud.SondeoCacheado, "ejecutar", ejecutar)
    pedidos = asyncio.gather(*(cliente.get("/health") for _ in range(100)))
    await asyncio.wait_for(todos.wait(), CORTE_SI_SE_CUELGA_SEG)
    pool.soltar.set()
    return await asyncio.wait_for(pedidos, CORTE_SI_SE_CUELGA_SEG)


async def test_cien_sondeos_concurrentes_usan_una_sola_conexion(monkeypatch):
    pool = PoolLento()
    app, _, _ = app_de_prueba(pool=pool)
    cliente = http(app)
    respuestas = await _cien_a_la_vez(cliente, pool, monkeypatch)
    assert {r.status_code for r in respuestas} == {200}
    assert pool.tomadas == 1
    assert pool.maximo == 1
    assert (await cliente.get("/health")).status_code == 200
    assert pool.tomadas == 1  # dentro de la ventana, ni siquiera un sondeo nuevo


async def test_con_la_base_caida_cien_sondeos_dan_503_con_una_sola_conexion(monkeypatch):
    pool = PoolLento()
    pool.falla = ConnectionError("sin base")
    app, _, _ = app_de_prueba(pool=pool)
    cliente = http(app)
    respuestas = await _cien_a_la_vez(cliente, pool, monkeypatch)
    assert {r.status_code for r in respuestas} == {503}
    assert {r.json()["estado"] for r in respuestas} == {"no_disponible"}
    assert pool.tomadas == 1
