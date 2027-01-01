"""Nunca se convierte más de un logo a la vez por proceso: abrir una imagen grande ocupa mucha memoria.

La conversión está simulada y frenada con `threading.Event`, así que ningún test depende de cuánto tarde algo.
"""

import asyncio
import threading
import uuid

import httpx
import pytest

from turnos_almacenamiento import ClienteAlmacenamiento, LogoInvalido, LogoOcupado, cliente
from turnos_almacenamiento.imagen import ImagenInvalida
from turnos_almacenamiento.testing import imagen_png

PNG = imagen_png()
TENANT = uuid.UUID("11111111-2222-3333-4444-555555555555")
PLAZO = 5.0  # tope de los tests para no colgarse; ninguno lo espera si el código está bien


class Conversion:
    """Reemplaza a la conversión real: cada llamada queda frenada hasta `soltar` y se cuenta cuántas corren juntas."""

    def __init__(self):
        self.entro = threading.Event()
        self.soltar = threading.Event()
        self.llamadas = 0
        self.en_curso = 0
        self.maximo = 0
        self._cuenta = threading.Lock()

    def __call__(self, contenido, formato, max_bytes=None):
        with self._cuenta:
            self.llamadas += 1
            self.en_curso += 1
            self.maximo = max(self.maximo, self.en_curso)
        self.entro.set()
        try:
            self.soltar.wait(PLAZO * 2)
            return contenido
        finally:
            with self._cuenta:
                self.en_curso -= 1


@pytest.fixture
def conversion(monkeypatch):
    c = Conversion()
    monkeypatch.setattr(cliente, "reencodificar_logo", c)
    yield c
    c.soltar.set()


def _cliente():
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})))
    return ClienteAlmacenamiento("https://proy.supabase.co", "clave", http=http)


def _sin_espera(monkeypatch):
    monkeypatch.setattr(cliente, "ESPERA_TURNO_SEG", 0.05)


async def _primera_adentro(c: ClienteAlmacenamiento, conversion: Conversion) -> asyncio.Task:
    tarea = asyncio.create_task(c.subir(TENANT, PNG))
    assert await asyncio.to_thread(conversion.entro.wait, PLAZO)
    return tarea


async def test_subidas_simultaneas_no_convierten_juntas_y_las_que_no_entran_no_abren_la_imagen(conversion, monkeypatch):
    _sin_espera(monkeypatch)
    c = _cliente()
    primera = await _primera_adentro(c, conversion)
    otras = await asyncio.wait_for(
        asyncio.gather(*(c.subir(TENANT, PNG) for _ in range(3)), return_exceptions=True), PLAZO
    )
    assert [type(e) for e in otras] == [LogoOcupado] * 3
    assert conversion.llamadas == 1 and conversion.maximo == 1
    conversion.soltar.set()
    assert (await primera).endswith(".png")


async def test_quien_espera_convierte_cuando_se_libera_el_turno(conversion):
    c = _cliente()
    primera = await _primera_adentro(c, conversion)
    segunda = asyncio.create_task(c.subir(TENANT, PNG))
    await asyncio.sleep(0)  # la segunda ya intentó tomar el turno
    assert conversion.llamadas == 1
    conversion.soltar.set()
    rutas = await asyncio.wait_for(asyncio.gather(primera, segunda), PLAZO)
    assert len(set(rutas)) == 2
    assert conversion.llamadas == 2 and conversion.maximo == 1


async def test_cancelar_el_pedido_no_libera_el_turno_hasta_que_el_hilo_termina(conversion, monkeypatch):
    _sin_espera(monkeypatch)
    c = _cliente()
    primera = await _primera_adentro(c, conversion)
    primera.cancel()
    with pytest.raises(asyncio.CancelledError):
        await primera
    assert conversion.en_curso == 1  # el hilo sigue, con la imagen en memoria
    with pytest.raises(LogoOcupado):
        await asyncio.wait_for(c.subir(TENANT, PNG), PLAZO)
    assert conversion.llamadas == 1
    conversion.soltar.set()
    monkeypatch.setattr(cliente, "ESPERA_TURNO_SEG", PLAZO)
    assert (await c.subir(TENANT, PNG)).endswith(".png")
    assert conversion.maximo == 1


async def test_cancelar_a_quien_espera_no_se_queda_con_el_turno(conversion, monkeypatch):
    c = _cliente()
    primera = await _primera_adentro(c, conversion)
    segunda = asyncio.create_task(c.subir(TENANT, PNG))
    await asyncio.sleep(0)
    segunda.cancel()
    with pytest.raises(asyncio.CancelledError):
        await segunda
    conversion.soltar.set()
    await primera
    _sin_espera(monkeypatch)
    assert (await c.subir(TENANT, PNG)).endswith(".png")
    assert conversion.llamadas == 2


async def test_una_conversion_que_falla_libera_el_turno(monkeypatch):
    _sin_espera(monkeypatch)
    llamadas = []

    def falla(*_a):
        llamadas.append(1)
        raise ImagenInvalida

    monkeypatch.setattr(cliente, "reencodificar_logo", falla)
    c = _cliente()
    for _ in range(2):
        with pytest.raises(LogoInvalido):
            await c.subir(TENANT, PNG)
    assert len(llamadas) == 2


def test_el_limite_sirve_con_un_event_loop_tras_otro_y_con_dos_a_la_vez(conversion, monkeypatch):
    """El turno es del proceso: no queda atado al primer event loop ni se duplica en otro."""
    _sin_espera(monkeypatch)
    c = _cliente()

    async def con_contencion():
        conversion.entro.clear()
        conversion.soltar.clear()
        primera = await _primera_adentro(c, conversion)
        with pytest.raises(LogoOcupado):
            await c.subir(TENANT, PNG)
        # Otro event loop (en otro hilo) tampoco convierte mientras este tiene el turno.
        with pytest.raises(LogoOcupado):
            await asyncio.to_thread(lambda: asyncio.run(_cliente().subir(TENANT, PNG)))
        conversion.soltar.set()
        await primera

    asyncio.run(con_contencion())
    asyncio.run(con_contencion())
    assert conversion.maximo == 1 and conversion.llamadas == 2
