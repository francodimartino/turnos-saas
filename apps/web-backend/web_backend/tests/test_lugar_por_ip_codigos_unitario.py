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
# No mide nada: solo evita que la prueba quede colgada.
CORTE_SI_SE_CUELGA_SEG = 60


async def test_muchos_pedidos_de_codigo_de_una_ip_no_dejan_sin_conexion_a_otra(monkeypatch):
    """Sin plazos de reloj: se avanza hasta que cada pedido de la IP quede en un estado del que no sale solo, o hasta
    que alguno encuentre el pool sin conexiones, que es lo que la protección tiene que impedir."""
    app, pool = app_de_prueba()
    # Los que esperan lugar no se rinden por reloj: siguen en la fila hasta que la prueba suelta el candado.
    app.state.pedidos_simultaneos.espera_seg = CORTE_SI_SE_CUELGA_SEG
    conexiones, soltar = asyncio.Semaphore(CONEXIONES), asyncio.Event()
    tomadas, en_el_candado, sin_conexion = 0, 0, False
    adquirir, consultar = pool.acquire, pool.conn.fetchval
    candado_de_la_ip = f"ip:{TENANT_A}:{acceso.hash_ip(CLAVE_HMAC, TENANT_A, IP)}"

    @asynccontextmanager
    async def adquirir_del_pool_chico():
        nonlocal tomadas, sin_conexion
        sin_conexion = sin_conexion or conexiones.locked()
        async with conexiones, adquirir() as conn:
            tomadas += 1
            try:
                yield conn
            finally:
                tomadas -= 1

    async def fetchval(sql, *args):
        nonlocal en_el_candado
        if sql == consultas_acceso.SQL_BLOQUEAR_PEDIDOS and args[0] == candado_de_la_ip:
            en_el_candado += 1
            await soltar.wait()  # el candado de la IP está ocupado: el pedido espera con su conexión
        return await consultar(sql, *args)

    monkeypatch.setattr(pool, "acquire", adquirir_del_pool_chico)
    monkeypatch.setattr(pool.conn, "fetchval", fetchval)
    muchos = [
        asyncio.create_task(_pedir(http(app), email=f"persona{n}@ejemplo.test", ip=IP)) for n in range(4 * CONEXIONES)
    ]

    def quietos():
        """Los que esperan en el candado, los que hacen fila por un lugar de su IP y los que ya respondieron."""
        en_fila = sum(len(fila) for fila in app.state.pedidos_simultaneos._filas.values())
        return en_el_candado + en_fila + sum(pedido.done() for pedido in muchos)

    async def hasta_que_no_avancen():
        # La entrada en la fila no tiene un evento que esperar: se mira el estado entre una vuelta y otra del bucle.
        while not sin_conexion and quietos() < len(muchos):  # noqa: ASYNC110
            await asyncio.sleep(0)

    try:
        await asyncio.wait_for(hasta_que_no_avancen(), timeout=CORTE_SI_SE_CUELGA_SEG)
        assert not sin_conexion, "los pedidos de una IP agotaron el pool"
        assert 0 < tomadas <= MAX_PEDIDOS_SIMULTANEOS_IP < CONEXIONES
        otra = await asyncio.wait_for(_pedir(http(app), ip=OTRA_IP), timeout=CORTE_SI_SE_CUELGA_SEG)
        assert otra.status_code == 202, otra.text
        assert not sin_conexion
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
