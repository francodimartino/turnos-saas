"""/health público del enviador: cientos de sondeos concurrentes no agotan el pool."""

import asyncio

import httpx
import pytest
from turnos_http import salud

from enviador_app.app import crear_app
from enviador_app.config import Config
from enviador_app.tests.soporte import CorreoSimulado, Mundo, Reportes, Telegram
from enviador_app.tests.test_app import ENTORNO


class MundoLento(Mundo):
    def __init__(self):
        super().__init__()
        self.sondeos = 0
        self.en_uso = 0
        self.maximo = 0

    async def fetchrow(self, sql, *args):
        self.sondeos += 1
        self.en_uso += 1
        self.maximo = max(self.maximo, self.en_uso)
        try:
            await asyncio.sleep(0.05)
            return await super().fetchrow(sql, *args)
        finally:
            self.en_uso -= 1


@pytest.fixture(autouse=True)
def _vigencia_real(monkeypatch):
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 5.0)
    # Con la máquina cargada, atender los cien pedidos puede demorar más que el plazo del sondeo, que acá no se prueba.
    monkeypatch.setattr("enviador_app.app.TIMEOUT_HEALTH_SEG", 60.0)


async def test_cien_sondeos_concurrentes_hacen_una_sola_consulta_a_la_base():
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
        respuestas = await asyncio.gather(*(cliente.get("/health") for _ in range(100)))
        assert {r.status_code for r in respuestas} == {200}
        assert mundo.sondeos - usados_al_arrancar == 1
        assert mundo.maximo == 1
