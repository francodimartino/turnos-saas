"""Reautenticar con el email de otra ficha: el mismo trabajo y la misma respuesta que con un código equivocado.

No se mide tiempo (inestable en CI): se comparan las sentencias que ejecuta cada camino, que es lo que determina el
tiempo, y las respuestas completas.
"""

from web_backend.tests.soporte import app_de_prueba, http
from web_backend.tests.test_acceso_unitario import EMAIL, _pedir, _sesion_abierta
from web_backend.tests.test_datos_propios_unitario import _con_codigo_nuevo, _reautenticar

OTRO = "otra.persona@ejemplo.test"
INEXISTENTE = "nadie.de.aca@ejemplo.test"
IP_PRUEBA = "192.0.2.77"


async def _sentencias_de(pool, accion) -> tuple[list[str], object]:
    """Las sentencias ejecutadas por `accion` (una corrutina que hace el pedido) y su respuesta."""
    desde = len(pool.conn.ejecutado)
    respuesta = await accion()
    return [s for s, _ in pool.conn.ejecutado[desde:]], respuesta


async def _escenario():
    app, pool = app_de_prueba()
    cliente = http(app)
    token = await _sesion_abierta(app)  # la sesión es de EMAIL y su código ya quedó usado
    codigo_otro = await _con_codigo_nuevo(app, cliente, email=OTRO)
    return app, pool, cliente, token, codigo_otro


def _forma(respuesta) -> tuple:
    return respuesta.status_code, respuesta.json(), sorted(k for k in respuesta.headers if k != "content-length")


async def test_con_un_email_ajeno_las_sentencias_y_la_respuesta_son_las_de_un_codigo_equivocado():
    _, pool, cliente, token, codigo_otro = await _escenario()
    propio_sentencias, propio = await _sentencias_de(
        pool, lambda: _reautenticar(cliente, token, "123456", email=EMAIL, ip="192.0.2.10")
    )
    ajeno_sentencias, ajeno = await _sentencias_de(
        pool, lambda: _reautenticar(cliente, token, "123456", email=OTRO, ip="192.0.2.11")
    )
    assert propio.status_code == 401
    assert ajeno_sentencias == propio_sentencias
    assert _forma(ajeno) == _forma(propio)


async def test_que_el_email_ajeno_exista_o_tenga_un_codigo_pedido_no_cambia_nada():
    _, pool, cliente, token, codigo_otro = await _escenario()
    con_ficha_y_codigo, r1 = await _sentencias_de(
        pool, lambda: _reautenticar(cliente, token, codigo_otro, email=OTRO, ip="192.0.2.21")
    )
    inexistente, r2 = await _sentencias_de(
        pool, lambda: _reautenticar(cliente, token, codigo_otro, email=INEXISTENTE, ip="192.0.2.22")
    )
    assert (await _pedir(cliente, email="solo.codigo@ejemplo.test")).status_code == 202  # código sin ficha
    sin_ficha_con_codigo, r3 = await _sentencias_de(
        pool, lambda: _reautenticar(cliente, token, codigo_otro, email="solo.codigo@ejemplo.test", ip="192.0.2.23")
    )
    assert con_ficha_y_codigo == inexistente == sin_ficha_con_codigo
    assert _forma(r1) == _forma(r2) == _forma(r3)
    assert r1.status_code == 401 and r1.json()["detail"]["codigo"] == "codigo_invalido"


async def test_el_codigo_correcto_de_otra_persona_no_se_acepta_ni_se_gasta():
    _, pool, cliente, token, codigo_otro = await _escenario()
    r = await _reautenticar(cliente, token, codigo_otro, email=OTRO, ip=IP_PRUEBA)
    assert r.status_code == 401
    otro = pool.conn.acceso.codigos[-1]
    assert otro["usado"] is False and otro["intentos"] == 0


async def test_la_secuencia_de_respuestas_repetidas_es_la_misma_para_cualquier_email():
    secuencias = []
    for email in (EMAIL, OTRO, INEXISTENTE):
        _, _, cliente, token, _ = await _escenario()
        respuestas = [await _reautenticar(cliente, token, "123456", email=email, ip=IP_PRUEBA) for _ in range(6)]
        secuencias.append([(r.status_code, r.json()["detail"]["codigo"]) for r in respuestas])
    assert secuencias[0] == secuencias[1] == secuencias[2]
    assert [c for c, _ in secuencias[0]] == [401, 401, 401, 429, 429, 429]


async def test_el_tope_de_la_ip_corta_igual_con_el_email_propio_que_con_uno_ajeno():
    _, pool, cliente, token, _ = await _escenario()
    ajenos = [(await _reautenticar(cliente, token, "123456", email=OTRO, ip=IP_PRUEBA)).status_code for _ in range(4)]
    _, pool2, cliente2, token2, _ = await _escenario()
    propios = [
        (await _reautenticar(cliente2, token2, "123456", email=EMAIL, ip=IP_PRUEBA)).status_code for _ in range(4)
    ]
    assert ajenos == propios == [401, 401, 401, 429]


async def test_un_email_mal_formado_es_un_error_de_dominio_y_no_un_500():
    _, pool, cliente, token, _ = await _escenario()
    for malo in ["", "sin-arroba", " ", "a@" + "b" * 400]:
        r = await _reautenticar(cliente, token, "123456", email=malo, ip=IP_PRUEBA)
        assert r.status_code < 500 and "codigo" in r.json()["detail"], malo
