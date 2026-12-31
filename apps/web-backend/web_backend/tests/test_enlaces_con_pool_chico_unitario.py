"""El pool de la web es chico y común a todos los negocios: ni muchos pedidos de una IP con su propio enlace lo agotan,
ni muchos intentos simultáneos pasan el tope de fallos. El pool y el candado son simulados."""

import asyncio
import uuid
from contextlib import asynccontextmanager

import pytest
from turnos_dominio import enlace_turno as dominio

from web_backend import consultas_acceso, enlace_turno, rutas_enlace, tope_enlaces
from web_backend.tests.soporte import TENANT_A, app_de_prueba
from web_backend.tests.test_enlace_turno_unitario import _pedir

CONEXIONES = 5
TOKEN = "A" * 43


class BaseSimulada:
    """Un candado que dura lo que la transacción y los fallos anotados, comunes a todas las conexiones."""

    def __init__(self):
        self.candado = asyncio.Lock()
        self.fallos = 0

    @asynccontextmanager
    async def transaccion(self):
        conn = ConnSimulada(self)
        try:
            yield conn
        finally:
            if conn.con_candado:
                self.candado.release()


class ConnSimulada:
    def __init__(self, base):
        self.base = base
        self.con_candado = False

    async def fetchval(self, sql, *args):
        await asyncio.sleep(0)
        if sql == consultas_acceso.SQL_REGISTRAR_FALLO:
            self.base.fallos += 1
            return 1
        if sql == getattr(consultas_acceso, "SQL_INTENTAR_BLOQUEO", None) and self.base.candado.locked():
            return False
        await self.base.candado.acquire()
        self.con_candado = True
        return True

    async def fetchrow(self, sql, *args):
        await asyncio.sleep(0)
        if sql == dominio.SQL_ENLACE_VIGENTE:
            return {"booking_id": uuid.uuid4(), "end_customer_id": uuid.uuid4()}
        if sql == consultas_acceso.SQL_ESPERA_TOPE_FALLOS_HORA:
            return {"espera_seg": 60} if self.base.fallos >= args[-1] else None
        raise AssertionError(sql)


async def test_muchos_pedidos_de_una_ip_con_su_enlace_no_dejan_sin_conexion_a_otro_negocio(monkeypatch):
    app, _ = app_de_prueba()
    base, conexiones = BaseSimulada(), asyncio.Semaphore(CONEXIONES)
    soltar = asyncio.Event()

    @asynccontextmanager
    async def abrir_negocio(_pool, _tenant_id):
        async with conexiones, base.transaccion() as conn:
            yield conn

    async def ver(_conn, *, tenant_id, **_):
        if tenant_id == TENANT_A:
            await soltar.wait()  # el pedido sigue en curso, con su conexión
        raise enlace_turno.EnlaceNoDisponible

    monkeypatch.setattr(rutas_enlace, "abrir_negocio", abrir_negocio)
    monkeypatch.setattr(enlace_turno, "ver", ver)
    muchos = [asyncio.create_task(_pedir(app, TOKEN)) for _ in range(4 * CONEXIONES)]
    try:
        await asyncio.wait(muchos, timeout=1)
        # El otro negocio consigue conexión y responde sin esperar a los de la IP que acapara.
        otro = await asyncio.wait_for(_pedir(app, TOKEN, slug="luna", ip="203.0.113.99"), timeout=2)
        assert otro.status_code == 404
        assert not base.candado.locked()
    finally:
        soltar.set()
        await asyncio.gather(*muchos)


@pytest.mark.parametrize("de", ["turno", "hueco"])
async def test_los_intentos_fallidos_simultaneos_no_pasan_el_tope(de):
    base = BaseSimulada()

    async def intentar():
        async with base.transaccion() as conn:
            try:
                await tope_enlaces.anotar_fallo(conn, TENANT_A, "clave", "203.0.113.10", de)
            except tope_enlaces.DemasiadosIntentos:
                return False
            return True

    for _ in range(3):  # tandas simultáneas: con el candado ocupado no se anota
        await asyncio.gather(*(intentar() for _ in range(30)))
    assert base.fallos == 3
    for _ in range(2 * tope_enlaces.MAX_FALLOS_ENLACE_IP_HORA):
        await intentar()
    assert base.fallos == tope_enlaces.MAX_FALLOS_ENLACE_IP_HORA
