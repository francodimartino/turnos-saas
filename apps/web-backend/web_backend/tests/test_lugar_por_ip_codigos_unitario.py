"""Pedir un código hace fila en un candado por IP con la conexión tomada: una IP no puede tener más de
`MAX_PEDIDOS_SIMULTANEOS_IP` de esas transacciones a la vez, así el pool (chico y común a todos los negocios) no se
agota. Base: el doble en memoria."""

from web_backend.dependencias import MAX_PEDIDOS_SIMULTANEOS_IP
from web_backend.tests.soporte import app_de_prueba, http
from web_backend.tests.test_acceso_unitario import _pedir

IP = "203.0.113.10"
OTRA_IP = "203.0.113.99"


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
