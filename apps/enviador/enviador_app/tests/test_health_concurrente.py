"""/health público del enviador: cientos de sondeos concurrentes no agotan el pool."""

import asyncio

import httpx
import pytest
from turnos_http import salud

from enviador_app.app import crear_app
from enviador_app.config import Config
from enviador_app.tests.soporte import (
    CORTE_SI_SE_CUELGA_SEG,
    CorreoSimulado,
    Mundo,
    Reportes,
    Telegram,
)
from enviador_app.tests.test_app import ENTORNO


class MundoLento(Mundo):
    def __init__(self):
        super().__init__()
        self.sondeos = 0
        self.en_uso = 0
        self.maximo = 0
        self.soltar = asyncio.Event()
        self.soltar.set()

    async def fetchrow(self, sql, *args):
        self.sondeos += 1
        self.en_uso += 1
        self.maximo = max(self.maximo, self.en_uso)
        try:
            await self.soltar.wait()
            return await super().fetchrow(sql, *args)
        finally:
            self.en_uso -= 1


@pytest.fixture(autouse=True)
def _vigencia_real(monkeypatch):
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 5.0)
    # Con la máquina cargada, atender los cien pedidos puede demorar más que el plazo del sondeo, que acá no se prueba.
    monkeypatch.setattr("enviador_app.app.TIMEOUT_HEALTH_SEG", 60.0)


async def test_cien_sondeos_concurrentes_hacen_una_sola_consulta_a_la_base(monkeypatch):
    llegados, todos = [], asyncio.Event()
    real = salud.SondeoCacheado.ejecutar

    async def ejecutar(self, sondeo):
        llegados.append(self)
        if len(llegados) == 100:
            todos.set()
        await real(self, sondeo)

    monkeypatch.setattr(salud.SondeoCacheado, "ejecutar", ejecutar)
    mundo = MundoLento()
    app = crear_app(
        Config.desde_entorno(ENTORNO),
        pool=mundo,
        cliente_http=Telegram().cliente,
        cliente_email=CorreoSimulado(),
        reportar=Reportes(),
    )
    async with app.router.lifespan_context(app):
        usados_al_arrancar = mundo.sondeos  # la verificación del rol del arranque no cuenta
        cliente = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://enviador")
        mundo.soltar.clear()
        pedidos = asyncio.gather(*(cliente.get("/health") for _ in range(100)))
        await asyncio.wait_for(todos.wait(), CORTE_SI_SE_CUELGA_SEG)  # los cien llegaron al sondeo compartido
        mundo.soltar.set()
        respuestas = await asyncio.wait_for(pedidos, CORTE_SI_SE_CUELGA_SEG)
        assert {r.status_code for r in respuestas} == {200}
        assert mundo.sondeos - usados_al_arrancar == 1
        assert mundo.maximo == 1
