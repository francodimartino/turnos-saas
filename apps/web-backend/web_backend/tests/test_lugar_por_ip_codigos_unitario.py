"""El pool de la web es chico y común a todos los negocios, y pedir un código hace fila en un candado por IP con la
conexión tomada: muchos pedidos de una IP a la vez no dejan sin conexiones a los demás. El pool y el candado son
simulados."""

import asyncio
from contextlib import asynccontextmanager

from platform_tenancy import TAMANOS_POOL

from web_backend import acceso, consultas_acceso
from web_backend.dependencias import MAX_PEDIDOS_SIMULTANEOS_IP
from web_backend.tests.soporte import CLAVE_HMAC, TENANT_A, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import _pedir

CONEXIONES = TAMANOS_POOL["web"][1]
IP = "203.0.113.10"
OTRA_IP = "203.0.113.99"


async def test_muchos_pedidos_de_codigo_de_una_ip_no_dejan_sin_conexion_a_otra(monkeypatch):
    app, pool = app_de_prueba()
    conexiones, soltar = asyncio.Semaphore(CONEXIONES), asyncio.Event()
    tomadas = 0
    adquirir, consultar = pool.acquire, pool.conn.fetchval
    candado_de_la_ip = f"ip:{TENANT_A}:{acceso.hash_ip(CLAVE_HMAC, TENANT_A, IP)}"

    @asynccontextmanager
    async def adquirir_del_pool_chico():
        nonlocal tomadas
        async with conexiones, adquirir() as conn:
            tomadas += 1
            try:
                yield conn
            finally:
                tomadas -= 1

    async def fetchval(sql, *args):
        if sql == consultas_acceso.SQL_BLOQUEAR_PEDIDOS and args[0] == candado_de_la_ip:
            await soltar.wait()  # el candado de la IP está ocupado: el pedido espera con su conexión
        return await consultar(sql, *args)

    monkeypatch.setattr(pool, "acquire", adquirir_del_pool_chico)
    monkeypatch.setattr(pool.conn, "fetchval", fetchval)
    muchos = [
        asyncio.create_task(_pedir(http(app), email=f"persona{n}@ejemplo.test", ip=IP)) for n in range(4 * CONEXIONES)
    ]
    try:
        await asyncio.wait(muchos, timeout=1)
        assert 0 < tomadas <= MAX_PEDIDOS_SIMULTANEOS_IP < CONEXIONES
        otra = await asyncio.wait_for(_pedir(http(app), ip=OTRA_IP), timeout=2)
        assert otra.status_code == 202, otra.text
    finally:
        # Lo que respondan los que esperaban no se mira: la conexión simulada es una sola y sus transacciones
        # superpuestas se pisan el contexto del negocio.
        soltar.set()
        await asyncio.gather(*muchos, return_exceptions=True)


async def test_con_el_cupo_de_la_ip_lleno_pedir_un_codigo_no_llega_al_candado_y_otra_red_si_puede():
    app, pool = app_de_prueba()
    app.state.pedidos_simultaneos.espera_seg = 0.05
    lugares = [app.state.pedidos_simultaneos.lugar(IP) for _ in range(MAX_PEDIDOS_SIMULTANEOS_IP)]
    for lugar in lugares:
        assert lugar.__enter__()

    r = await _pedir(http(app), ip=IP)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_intentos"), r.text
    assert r.headers["retry-after"] == "1"
    assert [c for c in pool.conn.acceso.bloqueos if c.startswith("ip:")] == []
    assert (await _pedir(http(app), ip=OTRA_IP)).status_code == 202
    for lugar in lugares:
        lugar.__exit__(None, None, None)
    assert (await _pedir(http(app), ip=IP)).status_code == 202
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0
