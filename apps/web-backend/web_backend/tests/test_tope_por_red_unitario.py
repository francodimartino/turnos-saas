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


# --- Los topes de reserva por cliente se cuentan por buzón: los alias de un mismo email comparten el cupo ---


async def _variantes_reservan(emails, *, cupo, horas=(LUNES_10, LUNES_11, LUNES_12)):
    """Cada email abre su sesión y reserva un horario distinto; devuelve el estado y el código de cada reserva."""
    app, pool = _escenario()
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "60", "booking_max_active_per_customer": str(cupo)}
    resultados = []
    for email, inicio in zip(emails, horas, strict=False):
        cookie = await _abrir_sesion(app, email=email)
        r = await _reservar(app, cookie, inicio=inicio)
        resultados.append((r.status_code, r.json().get("detail", {}).get("codigo") if r.status_code >= 400 else None))
    return resultados, pool


async def test_ana_perez_anaperez_y_ana_mas_uno_en_gmail_comparten_el_cupo_de_turnos_activos():
    resultados, pool = await _variantes_reservan(
        ["ana.perez@gmail.com", "anaperez@gmail.com", "ana.perez+1@gmail.com"], cupo=1
    )
    assert resultados == [(201, None), (409, "tope_de_turnos_activos"), (409, "tope_de_turnos_activos")]
    assert len(pool.conn.reservas.bookings) == 1


async def test_el_cupo_por_hora_tambien_se_comparte_entre_los_alias():
    app, pool = _escenario()
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "1", "booking_max_active_per_customer": "50"}
    primero = await _abrir_sesion(app, email="ana.perez@gmail.com")
    assert (await _reservar(app, primero, inicio=LUNES_10)).status_code == 201
    segundo = await _abrir_sesion(app, email="a.n.a.perez+x@googlemail.com")
    r = await _reservar(app, segundo, inicio=LUNES_11)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiadas_reservas"


async def test_fuera_de_gmail_los_puntos_distinguen_buzones_pero_el_mas_no():
    resultados, _ = await _variantes_reservan(["ana.perez@empresa.test", "anaperez@empresa.test"], cupo=1)
    assert resultados == [(201, None), (201, None)]
    resultados, _ = await _variantes_reservan(["ana@empresa.test", "ana+1@empresa.test"], cupo=1)
    assert resultados == [(201, None), (409, "tope_de_turnos_activos")]


async def test_otro_buzon_no_comparte_el_cupo_y_el_email_de_la_ficha_no_cambia():
    resultados, pool = await _variantes_reservan(["ana.perez@gmail.com", "beto@gmail.com"], cupo=1)
    assert resultados == [(201, None), (201, None)]
    emails = {e for (_, e) in pool.conn.acceso.fichas}
    assert emails == {"ana.perez@gmail.com", "beto@gmail.com"}  # el email que cargó la persona se conserva


async def test_turnstile_recibe_la_ip_real_del_visitante_y_no_la_clave_agrupada_del_tope():
    app, _ = app_de_prueba()
    cliente = http(app)
    ip = "2001:db8:1:2::abcd"
    assert (await _pedir(cliente, ip=ip)).status_code == 202
    assert (await _denunciar(cliente, "sol", ip=ip)).status_code == 202
    ips = [consulta[1] for consulta in app.state.turnstile.consultas]
    assert ips == [ip, ip]  # la dirección completa, no `2001:db8:1:2::`
