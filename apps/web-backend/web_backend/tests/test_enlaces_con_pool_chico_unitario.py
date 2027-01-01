"""El pool de la web es chico y común a todos los negocios: ni muchos pedidos de una IP con su propio enlace lo agotan,
ni muchos intentos simultáneos pasan el tope de fallos. El pool y el candado son simulados."""

import asyncio
import uuid
from contextlib import asynccontextmanager

import pytest
from platform_tenancy.pool import TAMANOS_POOL
from turnos_dominio import enlace_turno as dominio

from web_backend import consultas_acceso, dependencias, enlace_turno, reservas, tope_enlaces
from web_backend.tests import test_aviso_hueco_unitario as hueco
from web_backend.tests.avance import CORTE_SI_SE_CUELGA_SEG, en_fila, hasta_que
from web_backend.tests.soporte import CLAVE_HMAC, TENANT_A, app_de_prueba
from web_backend.tests.test_enlace_turno_unitario import _pedir
from web_backend.tests.test_reservas_unitario import IP

CONEXIONES = TAMANOS_POOL["web"][1]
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
    retenidos, sin_conexion = 0, False

    @asynccontextmanager
    async def transaccion(_pool, _tenant_id):
        nonlocal sin_conexion
        sin_conexion = sin_conexion or conexiones.locked()
        async with conexiones, base.transaccion() as conn:
            yield conn

    async def ver(_conn, *, tenant_id, **_):
        nonlocal retenidos
        if tenant_id == TENANT_A:
            retenidos += 1
            await soltar.wait()  # el pedido sigue en curso, con su conexión
        raise enlace_turno.EnlaceNoDisponible

    monkeypatch.setattr(dependencias, "tenant_tx", transaccion)
    monkeypatch.setattr(enlace_turno, "ver", ver)
    muchos = [asyncio.create_task(_pedir(app, TOKEN)) for _ in range(4 * CONEXIONES)]
    try:
        # Cada pedido de la IP queda retenido con su conexión, en fila por un lugar o respondido; o alguno encuentra
        # el pool sin conexiones.
        await hasta_que(lambda: sin_conexion or retenidos + en_fila(app) + sum(p.done() for p in muchos) == len(muchos))
        assert not sin_conexion, "los pedidos de una IP agotaron el pool"
        # El otro negocio consigue conexión y responde sin esperar a los de la IP que acapara.
        pedido = _pedir(app, TOKEN, slug="luna", ip="203.0.113.99")
        otro = await asyncio.wait_for(pedido, timeout=CORTE_SI_SE_CUELGA_SEG)
        assert otro.status_code == 404
        assert not sin_conexion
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


class ConnConCandados:
    """El doble en memoria, con un candado simulado por clave que dura lo que la transacción."""

    def __init__(self, real, candados, ajenos=(), retenida=None):
        self.real, self.candados, self.tomados = real, candados, []
        self.ajenos, self.retenida = ajenos, retenida

    def __getattr__(self, nombre):
        return getattr(self.real, nombre)

    async def fetchval(self, sql, *args):
        intento = getattr(consultas_acceso, "SQL_INTENTAR_BLOQUEO", None)
        if sql not in (consultas_acceso.SQL_BLOQUEAR_PEDIDOS, intento):
            return await self.real.fetchval(sql, *args)
        candado = self.candados.setdefault(args[0], asyncio.Lock())
        if sql == intento and candado.locked():
            return False
        if candado.locked() and args[0] in self.ajenos:
            self.retenida.set()  # se queda esperando un candado ajeno con la conexión tomada
        await candado.acquire()
        self.tomados.append(candado)
        return True


@pytest.mark.parametrize(("accion", "esperado"), [("leer", 200), ("confirmar", 429)])
async def test_con_los_candados_de_la_red_ocupados_las_rutas_de_hueco_no_retienen_conexiones(
    monkeypatch, accion, esperado
):
    app, pool, cookie, _, _, token = await hueco._con_aviso()
    conexiones, candados = asyncio.Semaphore(CONEXIONES), {}
    ip_del_enlace = tope_enlaces._hmac(CLAVE_HMAC, "ip_enlace_hueco", str(TENANT_A), IP)
    ajenos = [
        f"enlace:{TENANT_A}:{ip_del_enlace}",
        f"reserva_ip:{TENANT_A}:{reservas.hash_ip_reserva(CLAVE_HMAC, TENANT_A, IP)}",
    ]
    for clave in ajenos:  # otra transacción de la misma red los tiene
        candados[clave] = asyncio.Lock()
        await candados[clave].acquire()
    retenida = asyncio.Event()

    @asynccontextmanager
    async def transaccion(_pool, tenant_id):
        async with conexiones:
            pool.conn.acceso.tenant_del_contexto = str(tenant_id)
            conn = ConnConCandados(pool.conn, candados, ajenos, retenida)
            try:
                yield conn
            finally:
                for candado in conn.tomados:
                    candado.release()

    monkeypatch.setattr(dependencias, "tenant_tx", transaccion)

    def pedir():
        return hueco._leer(app, token, ip=IP) if accion == "leer" else hueco._confirmar(app, cookie, token)

    muchos = [asyncio.create_task(pedir()) for _ in range(4 * CONEXIONES)]
    try:
        # Nadie suelta los candados ajenos: todos terminan igual, sin haberlos esperado.
        await hasta_que(lambda: retenida.is_set() or all(t.done() for t in muchos))
        assert not retenida.is_set(), "un pedido espera un candado ajeno con una conexión tomada"
        estados = {t.result().status_code for t in muchos}
        assert esperado in estados and estados <= {esperado, 429}  # 429: además, el máximo de pedidos en curso
        # Terminados, no queda ninguna conexión, candado propio ni lugar de la IP tomado.
        assert conexiones._value == CONEXIONES
        assert [clave for clave, candado in candados.items() if candado.locked()] == ajenos
        assert app.state.pedidos_simultaneos.cantidad_claves() == 0
        pedido = hueco._leer(app, "A" * 43, slug="luna", ip="203.0.113.99")
        otro = await asyncio.wait_for(pedido, timeout=CORTE_SI_SE_CUELGA_SEG)
        assert otro.status_code == 404
    finally:
        for tarea in muchos:
            tarea.cancel()
        await asyncio.gather(*muchos, return_exceptions=True)
