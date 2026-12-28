"""Denunciar un negocio: motivo, texto, Turnstile, topes, email a la casilla de contacto y respuesta uniforme.

La base es el doble en memoria de `soporte_acceso`; los topes contra la función real de la base y el aislamiento con los
roles reales están en `test_integracion_reportes`.
"""

import secrets

import pytest
from turnos_email import ErrorEmail
from turnos_proteccion_login import TurnstileNoDisponible

from web_backend import reportes
from web_backend.config import Config, ConfigInvalida
from web_backend.esquemas_reportes import MAX_LARGO_TEXTO, DenunciaIn
from web_backend.tests.soporte import CLAVE_HMAC, ORIGEN, app_de_prueba, config_prueba, http
from web_backend.tests.test_config_unitario import entorno

IP = "203.0.113.10"
CAPTCHA = "captcha-" + secrets.token_hex(4)


def _cuerpo(**cambios) -> dict:
    cuerpo = {"motivo": "fraude", "texto": "Cobra señas y no atiende.", "turnstile_token": CAPTCHA}
    cuerpo.update(cambios)
    return {k: v for k, v in cuerpo.items() if v is not None}


async def _denunciar(cliente, slug="sol", *, ip=IP, **cambios):
    return await cliente.post(
        f"/negocios/{slug}/reportes",
        json=_cuerpo(**cambios),
        headers={"Origin": ORIGEN, "CF-Connecting-IP": ip},
    )


# --- Camino feliz --------------------------------------------------------------------------------------------------


async def test_una_denuncia_se_envia_a_la_casilla_de_contacto_con_el_negocio_el_motivo_y_el_texto():
    app, _ = app_de_prueba()
    r = await _denunciar(http(app))
    assert r.status_code == 202 and r.json() == {"estado": "recibida"}
    (enviado,) = app.state.cliente_email.enviados
    assert enviado["destino"] == "seguridad@agendemos.ar"
    assert "Fraude" in enviado["asunto"] and "Estética Sol" in enviado["asunto"]
    assert "Estética Sol" in enviado["texto"] and "sol" in enviado["texto"] and "Cobra señas" in enviado["texto"]
    assert enviado["cabeceras"]["Auto-Submitted"] == "auto-generated"


async def test_la_denuncia_no_lleva_la_ip_ni_datos_de_quien_denuncia_ni_se_guarda_en_claro():
    app, pool = app_de_prueba()
    await _denunciar(http(app))
    (enviado,) = app.state.cliente_email.enviados
    assert IP not in enviado["texto"] and IP not in enviado["asunto"]
    guardado = repr(pool.conn.acceso.pedidos_globales) + repr(pool.conn.ejecutado)
    assert IP not in guardado and "Cobra señas" not in guardado
    assert all(len(p["email_hash"]) == 64 for p in pool.conn.acceso.pedidos_globales)


async def test_el_captcha_se_verifica_con_la_ip_real_antes_de_tocar_la_base():
    app, pool = app_de_prueba()
    await _denunciar(http(app))
    assert app.state.turnstile.consultas == [(CAPTCHA, IP)]
    assert pool.conn.bitacora.index("turnstile") < pool.conn.bitacora.index("BEGIN")


async def test_el_captcha_se_verifica_con_la_action_de_denunciar():
    app, _ = app_de_prueba()
    await _denunciar(http(app))
    assert app.state.turnstile.acciones == ["denunciar"]


async def test_el_email_sale_despues_de_cerrar_la_transaccion_de_los_topes():
    app, pool = app_de_prueba()
    await _denunciar(http(app))
    antes = pool.conn.bitacora[: pool.conn.bitacora.index("email")]
    assert antes.count("BEGIN") == antes.count("COMMIT") == 1


# --- Sin enumeración -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slug", ["no-existe", "SOL", "con.punto", "sol-viejo"])
async def test_un_negocio_inexistente_responde_igual_que_uno_existente_y_no_envia_nada(slug):
    app, _ = app_de_prueba()
    existente = await _denunciar(http(app), "luna")
    app.state.cliente_email.enviados.clear()
    otro = await _denunciar(http(app), slug, ip="203.0.113.99")
    if slug in ("no-existe", "SOL", "con.punto"):
        assert app.state.cliente_email.enviados == []
    assert (otro.status_code, otro.json(), dict(otro.headers).keys() - {"content-length"}) == (
        existente.status_code,
        existente.json(),
        dict(existente.headers).keys() - {"content-length"},
    )


async def test_el_aviso_nunca_nombra_a_otro_negocio():
    app, _ = app_de_prueba()
    await _denunciar(http(app), "luna")
    (enviado,) = app.state.cliente_email.enviados
    assert "Barbería Luna" in enviado["texto"] and "Estética Sol" not in enviado["texto"] + enviado["asunto"]


# --- Validación ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cambios", "campo"),
    [
        ({"motivo": "no-existe"}, "motivo"),
        ({"motivo": ""}, "motivo"),
        ({"texto": "<script>alert(1)</script>"}, "texto"),
        ({"texto": "a > b"}, "texto"),
        ({"texto": "hola\x00mundo"}, "texto"),
        ({"texto": "x" * (MAX_LARGO_TEXTO + 1)}, "texto"),
        ({"motivo": "otro", "texto": ""}, "texto"),
        ({"motivo": "otro", "texto": "corto"}, "texto"),
        ({"texto": 7}, "texto"),
        ({"extra": "campo"}, "extra"),
    ],
)
async def test_una_entrada_invalida_es_422_con_el_nombre_del_campo_y_no_gasta_captcha_ni_tope(cambios, campo):
    app, pool = app_de_prueba()
    r = await _denunciar(http(app), **cambios)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert campo in r.json()["detail"]["campos"]
    assert app.state.turnstile.consultas == [] and pool.conn.acceso.pedidos_globales == []
    for valor in ("script", "alert", "mundo"):
        assert valor not in r.text


@pytest.mark.parametrize("cuerpo", ["", "no es json", "[]", "null", '{"motivo": null}', "{}"])
async def test_un_cuerpo_que_no_es_una_denuncia_es_422_y_nunca_500(cuerpo):
    app, _ = app_de_prueba()
    r = await http(app).post(
        "/negocios/sol/reportes",
        content=cuerpo,
        headers={"Origin": ORIGEN, "CF-Connecting-IP": IP, "Content-Type": "application/json"},
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"


async def test_valores_en_el_borde_del_texto():
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _denunciar(cliente, texto="x" * MAX_LARGO_TEXTO, ip="203.0.113.1")).status_code == 202
    assert (await _denunciar(cliente, texto="  espacios al borde  ", ip="203.0.113.2")).status_code == 202
    assert (await _denunciar(cliente, texto="", ip="203.0.113.3")).status_code == 202
    assert (await _denunciar(cliente, texto="línea uno\nlínea dos", ip="203.0.113.4")).status_code == 202
    assert (await _denunciar(cliente, motivo="otro", texto="x" * 10, ip="203.0.113.5")).status_code == 202
    textos = [e["texto"] for e in app.state.cliente_email.enviados]
    assert "(sin detalle)" in textos[2] and "línea uno\nlínea dos" in textos[3]
    assert "  espacios" not in textos[1] and "espacios al borde" in textos[1]


def test_el_texto_se_recorta_y_sin_el_motivo_otro_puede_ir_vacio():
    assert DenunciaIn(motivo="spam", texto="  hola \r\n chau  ").texto == "hola \n chau"
    assert DenunciaIn(motivo="spam").texto == ""


def test_cada_motivo_del_esquema_tiene_su_etiqueta():
    from typing import get_args

    motivos = get_args(DenunciaIn.model_fields["motivo"].annotation)
    assert set(motivos) == set(reportes.ETIQUETAS_DE_MOTIVO)


async def test_un_cuerpo_demasiado_grande_es_413():
    app, _ = app_de_prueba()
    r = await _denunciar(http(app), texto="x" * 20000)
    assert r.status_code == 413


async def test_sin_origen_propio_es_403():
    app, _ = app_de_prueba()
    r = await http(app).post("/negocios/sol/reportes", json=_cuerpo(), headers={"CF-Connecting-IP": IP})
    assert r.status_code == 403


async def test_un_slug_mas_largo_que_el_tope_es_422_sin_gastar_captcha_ni_tope():
    app, pool = app_de_prueba()
    r = await _denunciar(http(app), "a" * 200)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert app.state.turnstile.consultas == [] and pool.conn.acceso.pedidos_globales == []


# --- Captcha -------------------------------------------------------------------------------------------------------


async def test_con_turnstile_invalido_es_400_y_no_hay_tope_ni_email():
    app, pool = app_de_prueba()
    app.state.turnstile.valido = False
    r = await _denunciar(http(app))
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert app.state.cliente_email.enviados == [] and pool.conn.acceso.pedidos_globales == []


async def test_si_turnstile_no_responde_es_503_con_retry_after():
    app, _ = app_de_prueba()
    app.state.turnstile.error = TurnstileNoDisponible()
    r = await _denunciar(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    assert r.headers["retry-after"] == "5"


# --- Topes ---------------------------------------------------------------------------------------------------------


async def test_la_ip_tiene_un_tope_por_hora_entre_todos_los_negocios_con_retry_after():
    app, _ = app_de_prueba(config=config_prueba(limite_reportes_por_ip=3))
    cliente = http(app)
    estados = [(await _denunciar(cliente, slug)).status_code for slug in ("sol", "luna", "no-existe", "sol")]
    assert estados == [202, 202, 202, 429]
    r = await _denunciar(cliente, "luna")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_pedidos"
    assert int(r.headers["retry-after"]) >= 1
    otra = await _denunciar(cliente, "luna", ip="203.0.113.77")
    assert otra.status_code == 202


async def test_la_misma_denuncia_repetida_al_mismo_negocio_se_corta_a_la_tercera():
    app, _ = app_de_prueba()
    cliente = http(app)
    estados = [(await _denunciar(cliente, "sol")).status_code for _ in range(3)]
    assert estados == [202, 202, 429]
    assert len(app.state.cliente_email.enviados) == 2
    assert (await _denunciar(cliente, "luna")).status_code == 202


async def test_un_pedido_rechazado_por_el_tope_del_negocio_no_gasta_el_tope_de_la_ip():
    app, pool = app_de_prueba(config=config_prueba(limite_reportes_por_ip=3))
    cliente = http(app)
    for _ in range(3):
        await _denunciar(cliente, "sol")
    cuenta = len(pool.conn.acceso.pedidos_globales)
    assert (await _denunciar(cliente, "sol")).status_code == 429
    assert len(pool.conn.acceso.pedidos_globales) == cuenta


async def test_con_ip_desconocida_comparten_un_cupo_y_los_hashes_son_hmac_con_dominio_propio():
    assert reportes.hash_ip_denuncia(CLAVE_HMAC, IP) != reportes.hash_ip_y_negocio_denuncia(CLAVE_HMAC, IP, "sol")
    assert reportes.hash_ip_denuncia(CLAVE_HMAC, "") == reportes.hash_ip_denuncia(CLAVE_HMAC, "desconocida")
    assert reportes.hash_ip_y_negocio_denuncia(CLAVE_HMAC, IP, "sol") != reportes.hash_ip_y_negocio_denuncia(
        CLAVE_HMAC, IP, "luna"
    )


# --- Fallas del envío: nunca 500 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error", [ErrorEmail(), ErrorEmail(estado_http=503), ErrorEmail(estado_http=429, retry_after=3), RuntimeError("x")]
)
async def test_si_el_envio_falla_es_503_con_su_codigo_y_sin_filtrar_el_texto(error):
    app, _ = app_de_prueba()
    app.state.cliente_email.error = error
    r = await _denunciar(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    assert r.headers["retry-after"] == "5" and "Cobra" not in r.text


async def test_si_la_base_no_esta_disponible_es_503_y_no_500():
    app, pool = app_de_prueba()
    pool.conn.error = ConnectionResetError()
    r = await _denunciar(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert app.state.cliente_email.enviados == []


# --- Configuración -------------------------------------------------------------------------------------------------


def test_la_configuracion_tiene_la_casilla_y_el_tope_por_defecto():
    config = Config.desde_entorno(entorno())
    assert (config.reportes_destino, config.limite_reportes_por_ip) == ("seguridad@agendemos.ar", 5)


def test_la_configuracion_admite_otra_casilla_de_la_plataforma_y_otro_tope():
    config = Config.desde_entorno(entorno(REPORTES_EMAIL_DESTINO="denuncias@agendemos.ar", REPORTES_LIMITE_IP_HORA="9"))
    assert (config.reportes_destino, config.limite_reportes_por_ip) == ("denuncias@agendemos.ar", 9)


@pytest.mark.parametrize(
    "valor", ["a@otro.com", "sin-arroba", "Nombre <a@agendemos.ar>", "a@agendemos.ar,b@x.com", "@agendemos.ar"]
)
def test_una_casilla_que_no_es_de_la_plataforma_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="REPORTES_EMAIL_DESTINO"):
        Config.desde_entorno(entorno(REPORTES_EMAIL_DESTINO=valor))


@pytest.mark.parametrize("valor", ["", "   ", "\t\n"])
def test_una_casilla_vacia_cae_en_la_de_seguridad_y_no_en_la_de_contacto_general(valor):
    config = Config.desde_entorno(entorno(REPORTES_EMAIL_DESTINO=valor))
    assert config.reportes_destino == "seguridad@agendemos.ar" != "hola@agendemos.ar"


def test_la_casilla_de_contacto_general_solo_se_usa_si_el_entorno_la_pide_explicitamente():
    config = Config.desde_entorno(entorno(REPORTES_EMAIL_DESTINO=" hola@agendemos.ar "))
    assert config.reportes_destino == "hola@agendemos.ar"


@pytest.mark.parametrize("valor", ["seguridad@agendemos.ar.otro.com", "seguridad@@agendemos.ar", "a b@agendemos.ar"])
def test_una_casilla_con_forma_dudosa_impide_arrancar_con_error_claro(valor):
    with pytest.raises(ConfigInvalida, match="REPORTES_EMAIL_DESTINO"):
        Config.desde_entorno(entorno(REPORTES_EMAIL_DESTINO=valor))


@pytest.mark.parametrize("valor", ["0", "-1", "x", "1001"])
def test_un_tope_de_denuncias_invalido_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="REPORTES_LIMITE_IP_HORA"):
        Config.desde_entorno(entorno(REPORTES_LIMITE_IP_HORA=valor))


def test_una_config_armada_a_mano_tambien_se_valida():
    with pytest.raises(ConfigInvalida):
        config_prueba(reportes_destino="a@otro.com")
    with pytest.raises(ConfigInvalida):
        config_prueba(limite_reportes_por_ip=0)
