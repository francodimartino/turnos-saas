"""Los topes por IP cuentan la red IPv6 /64 como un solo origen: rotar de dirección dentro de ella no los esquiva.

Un solo cliente recibe una /64 entera; si cada dirección tuviera su propio tope, los pedidos de código, los canjes
fallidos, las reservas y las denuncias quedarían sin freno. La base es el doble en memoria de `soporte_acceso`.
"""

from web_backend.tests.soporte import TENANT_A, app_de_prueba, config_prueba, http
from web_backend.tests.test_acceso_unitario import _entrar, _equivocado, _pedir
from web_backend.tests.test_reportes_unitario import _denunciar
from web_backend.tests.test_reservas_unitario import LUNES_10, LUNES_11, LUNES_12, _escenario, _reservar
from web_backend.tests.test_reservas_unitario import _entrar as _abrir_sesion


def _de_la_red(n: int, red: str = "2001:db8:1:2") -> str:
    """Una dirección distinta cada vez dentro de la misma /64."""
    return f"{red}::{n:x}"


async def test_los_pedidos_de_codigo_desde_direcciones_de_una_misma_64_comparten_el_tope():
    app, _ = app_de_prueba()
    cliente = http(app)
    estados = [
        (await _pedir(cliente, email=f"persona{i}@ejemplo.test", ip=_de_la_red(i + 1))).status_code for i in range(21)
    ]
    assert estados[:20] == [202] * 20
    assert estados[20] == 429


async def test_otra_red_64_tiene_su_propio_tope_de_codigos():
    app, _ = app_de_prueba()
    cliente = http(app)
    for i in range(20):
        await _pedir(cliente, email=f"persona{i}@ejemplo.test", ip=_de_la_red(i + 1))
    assert (await _pedir(cliente, email="otra@ejemplo.test", ip=_de_la_red(1, "2001:db8:1:3"))).status_code == 202


async def test_los_canjes_fallidos_desde_direcciones_de_una_misma_64_comparten_el_tope():
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente, ip="198.51.100.7")).status_code == 202
    real = app.state.cliente_email.ultimo_codigo()
    malo = _equivocado(real)
    estados = [(await _entrar(cliente, malo, ip=_de_la_red(i + 1, "2001:db8:9:0"))).status_code for i in range(4)]
    assert estados == [401, 401, 401, 429]
    # la víctima, desde su propia IP, todavía puede entrar con el código correcto
    assert (await _entrar(cliente, real, ip="198.51.100.7")).status_code == 200


async def test_los_canjes_con_ipv4_siguen_contando_por_direccion_exacta():
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente, ip="198.51.100.7")).status_code == 202
    malo = _equivocado(app.state.cliente_email.ultimo_codigo())
    estados = [(await _entrar(cliente, malo, ip=f"192.0.2.{i + 1}")).status_code for i in range(3)]
    assert estados == [401, 401, 401]


async def test_las_reservas_desde_direcciones_de_una_misma_64_comparten_el_tope():
    app, pool = _escenario(limite_reservas_por_ip=2)
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "60", "booking_max_active_per_customer": "50"}
    cookie = await _abrir_sesion(app, ip=_de_la_red(1))
    assert (await _reservar(app, cookie, ip=_de_la_red(2), inicio=LUNES_10)).status_code == 201
    assert (await _reservar(app, cookie, ip=_de_la_red(3), inicio=LUNES_11)).status_code == 201
    r = await _reservar(app, cookie, ip=_de_la_red(4), inicio=LUNES_12)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiadas_reservas"
    assert len(pool.conn.reservas.bookings) == 2


async def test_las_denuncias_desde_direcciones_de_una_misma_64_comparten_el_tope():
    app, _ = app_de_prueba(config=config_prueba(limite_reportes_por_ip=3))
    cliente = http(app)
    estados = [
        (await _denunciar(cliente, slug, ip=_de_la_red(i + 1))).status_code
        for i, slug in enumerate(("sol", "luna", "no-existe", "sol"))
    ]
    assert estados == [202, 202, 202, 429]
    assert (await _denunciar(cliente, "luna", ip=_de_la_red(1, "2001:db8:1:3"))).status_code == 202
