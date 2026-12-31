"""/health público: cientos de sondeos concurrentes no agotan el pool (resultado cacheado, un sondeo a la vez)."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from turnos_http import salud

from dashboard_backend.tests.soporte import PoolFalso, app_de_prueba, http


class PoolLento(PoolFalso):
    """Cuenta las conexiones tomadas y cuántas había en uso a la vez; cada una tarda como la ida y vuelta a la base."""

    def __init__(self):
        super().__init__()
        self.tomadas = 0
        self.en_uso = 0
        self.maximo = 0
        self.falla = None

    @asynccontextmanager
    async def acquire(self):
        self.tomadas += 1
        self.en_uso += 1
        self.maximo = max(self.maximo, self.en_uso)
        try:
            await asyncio.sleep(0.05)
            if self.falla is not None:
                raise self.falla
            yield self.conn
        finally:
            self.en_uso -= 1


@pytest.fixture(autouse=True)
def _vigencia_real(monkeypatch):
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 5.0)
    # Con la máquina cargada, atender los cien pedidos puede demorar más que el plazo del sondeo, que acá no se prueba.
    monkeypatch.setattr("dashboard_backend.app.TIMEOUT_HEALTH_SEG", 60.0)


async def test_cien_sondeos_concurrentes_usan_una_sola_conexion():
    pool = PoolLento()
    app, _, _ = app_de_prueba(pool=pool)
    cliente = http(app)
    respuestas = await asyncio.gather(*(cliente.get("/health") for _ in range(100)))
    assert {r.status_code for r in respuestas} == {200}
    assert pool.tomadas == 1
    assert pool.maximo == 1
    assert (await cliente.get("/health")).status_code == 200
    assert pool.tomadas == 1  # dentro de la ventana, ni siquiera un sondeo nuevo


async def test_con_la_base_caida_cien_sondeos_dan_503_con_una_sola_conexion():
    pool = PoolLento()
    pool.falla = ConnectionError("sin base")
    app, _, _ = app_de_prueba(pool=pool)
    cliente = http(app)
    respuestas = await asyncio.gather(*(cliente.get("/health") for _ in range(100)))
    assert {r.status_code for r in respuestas} == {503}
    assert {r.json()["estado"] for r in respuestas} == {"no_disponible"}
    assert pool.tomadas == 1
