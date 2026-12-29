"""`SondeoCacheado`: un solo sondeo real a la vez y el último resultado se reutiliza unos segundos."""

import asyncio

import pytest

from turnos_http import SondeoCacheado


class Reloj:
    def __init__(self) -> None:
        self.ahora = 100.0

    def __call__(self) -> float:
        return self.ahora


class Base:
    def __init__(self, demora: float = 0.0, falla: Exception | None = None) -> None:
        self.llamadas = 0
        self.en_curso = 0
        self.maximo = 0
        self.demora = demora
        self.falla = falla

    async def sondear(self) -> None:
        self.llamadas += 1
        self.en_curso += 1
        self.maximo = max(self.maximo, self.en_curso)
        try:
            await asyncio.sleep(self.demora)
            if self.falla is not None:
                raise self.falla
        finally:
            self.en_curso -= 1


async def test_cien_sondeos_concurrentes_hacen_una_sola_consulta():
    base = Base(demora=0.05)
    cache = SondeoCacheado(vigencia_seg=5.0)
    await asyncio.gather(*(cache.ejecutar(base.sondear) for _ in range(100)))
    assert base.llamadas == 1
    assert base.maximo == 1


async def test_dentro_de_la_vigencia_se_reutiliza_y_despues_se_vuelve_a_sondear():
    reloj, base = Reloj(), Base()
    cache = SondeoCacheado(vigencia_seg=5.0, reloj=reloj)
    await cache.ejecutar(base.sondear)
    reloj.ahora += 4.9
    await cache.ejecutar(base.sondear)
    assert base.llamadas == 1
    reloj.ahora += 0.2
    await cache.ejecutar(base.sondear)
    assert base.llamadas == 2


async def test_la_falla_tambien_se_reutiliza_y_los_que_esperaban_la_reciben():
    reloj, base = Reloj(), Base(demora=0.02, falla=ConnectionError("sin base"))
    cache = SondeoCacheado(vigencia_seg=5.0, reloj=reloj)
    resultados = await asyncio.gather(*(cache.ejecutar(base.sondear) for _ in range(20)), return_exceptions=True)
    assert all(isinstance(r, ConnectionError) for r in resultados)
    assert base.llamadas == 1
    base.falla = None
    reloj.ahora += 5.1  # recuperada la base, el siguiente sondeo real da sano
    await cache.ejecutar(base.sondear)
    assert base.llamadas == 2


async def test_un_sondeo_cancelado_no_deja_cacheado_un_resultado():
    base = Base(demora=10)
    cache = SondeoCacheado(vigencia_seg=5.0)
    tarea = asyncio.create_task(cache.ejecutar(base.sondear))
    await asyncio.sleep(0.01)
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    base.demora = 0
    await cache.ejecutar(base.sondear)  # no quedó trabado ni cacheado
    assert base.llamadas == 2


async def test_vigencia_cero_no_cachea():
    base = Base()
    cache = SondeoCacheado(vigencia_seg=0)
    await cache.ejecutar(base.sondear)
    await cache.ejecutar(base.sondear)
    assert base.llamadas == 2


def test_una_vigencia_negativa_se_rechaza():
    with pytest.raises(ValueError):
        SondeoCacheado(vigencia_seg=-1)
