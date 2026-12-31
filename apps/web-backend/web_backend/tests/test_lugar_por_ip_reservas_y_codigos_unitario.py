"""Reservar y pedir un código hacen fila en un candado por IP con la conexión tomada: una IP no puede tener más de
`MAX_PEDIDOS_SIMULTANEOS_IP` de esas transacciones a la vez, así el pool (chico y común a todos los negocios) no se
agota. Base: el doble en memoria."""

from web_backend.dependencias import MAX_PEDIDOS_SIMULTANEOS_IP
from web_backend.tests.soporte import http
from web_backend.tests.test_acceso_unitario import _pedir
from web_backend.tests.test_reservas_unitario import IP, _entrar, _escenario, _no_escribio_nada, _reservar

OTRA_IP = "203.0.113.99"


def _llenar(app, ip):
    lugares = [app.state.pedidos_simultaneos.lugar(ip) for _ in range(MAX_PEDIDOS_SIMULTANEOS_IP)]
    for lugar in lugares:
        assert lugar.__enter__()
    return lugares


def _liberar(lugares):
    for lugar in lugares:
        lugar.__exit__(None, None, None)


def _candados_de_ip(pool):
    return [c for c in pool.conn.acceso.bloqueos if c.startswith(("ip:", "reserva_ip:"))]


async def test_con_el_cupo_de_la_ip_lleno_reservar_no_llega_al_candado():
    app, pool = _escenario()
    cookie = await _entrar(app)
    antes = len(_candados_de_ip(pool))
    lugares = _llenar(app, IP)

    r = await _reservar(app, cookie)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_intentos"), r.text
    assert r.headers["retry-after"] == "1"
    assert len(_candados_de_ip(pool)) == antes
    _no_escribio_nada(pool)
    _liberar(lugares)
    assert (await _reservar(app, cookie)).status_code == 201
    assert app.state.pedidos_simultaneos.cantidad_claves() == 0


async def test_con_el_cupo_de_la_ip_lleno_pedir_un_codigo_no_llega_al_candado_y_otra_red_si_puede():
    app, pool = _escenario()
    lugares = _llenar(app, IP)

    r = await _pedir(http(app), ip=IP)

    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_intentos"), r.text
    assert _candados_de_ip(pool) == []
    assert (await _pedir(http(app), ip=OTRA_IP)).status_code == 202
    _liberar(lugares)
