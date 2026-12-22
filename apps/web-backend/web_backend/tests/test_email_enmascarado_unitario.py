"""El email enmascarado de la sesión: la función pura y `GET /negocios/{slug}/sesion` con el doble en memoria.

El email completo no sale de este endpoint (solo `GET /mis-datos`, con un código reciente, lo devuelve); lo que depende
del SQL real, los grants y el aislamiento entre negocios está en `test_integracion_email_sesion`.
"""

import logging

import pytest

from web_backend import consultas_datos
from web_backend.datos_propios import enmascarar_email
from web_backend.tests.soporte import TENANT_A, TENANT_B, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import (
    COOKIE_B,
    EMAIL,
    EMAIL_NORMALIZADO,
    _con_cookie,
    _sesion_abierta,
)

# --- La función pura -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("email", "esperado"),
    [
        ("franco@gmail.com", "f***@gmail.com"),
        ("ab@ejemplo.test", "a***@ejemplo.test"),
        ("abc@ejemplo.test", "a***@ejemplo.test"),
        # Un local de un solo carácter no se puede mostrar: sería el email entero.
        ("a@ejemplo.test", "***@ejemplo.test"),
        ("ana.perez+reservas@mail.ejemplo.com.ar", "a***@mail.ejemplo.com.ar"),
        # Mayúsculas: el resultado sale siempre en minúsculas, como el email normalizado de la ficha.
        ("Franco@GMAIL.com", "f***@gmail.com"),
        ("  franco@gmail.com  ", "f***@gmail.com"),
        # Más de una arroba (dato viejo): el dominio es lo que sigue a la última.
        ("a@b@ejemplo.test", "a***@ejemplo.test"),
    ],
)
def test_enmascarar_deja_el_primer_caracter_del_local_tres_asteriscos_y_el_dominio_completo(email, esperado):
    assert enmascarar_email(email) == esperado


@pytest.mark.parametrize(
    "email",
    [None, "", "   ", "sin-arroba", "@ejemplo.test", "ana@", "@", "ana@ejemplo .test", "ana@\nejemplo.test", "x" * 300],
)
def test_enmascarar_un_dato_que_no_es_un_email_da_none_y_nunca_devuelve_el_original(email):
    assert enmascarar_email(email) is None


def test_el_resultado_nunca_contiene_mas_del_primer_caracter_del_local():
    for local in ("franco", "marcelo.diaz", "zz", "q1w2e3"):
        enmascarado = enmascarar_email(f"{local}@ejemplo.test")
        assert enmascarado is not None
        assert enmascarado.split("@")[0] == local[0] + "***"
        assert local not in enmascarado


# --- GET /sesion ------------------------------------------------------------------------------------------------------


async def test_la_sesion_vigente_trae_el_email_enmascarado_y_nunca_el_completo(caplog):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    with caplog.at_level(logging.DEBUG):
        r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["email_enmascarado"] == "a***@ejemplo.test"
    assert set(cuerpo) == {"autenticada", "expira_en_seg", "email_enmascarado"}
    assert EMAIL_NORMALIZADO not in r.text and EMAIL not in r.text
    assert EMAIL_NORMALIZADO not in caplog.text


async def test_sin_cookie_o_con_un_token_de_otro_negocio_es_401_sin_email():
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    sin = await http(app).get("/negocios/sol/sesion")
    assert sin.status_code == 401 and "email" not in sin.text
    ajena = await http(app).get("/negocios/luna/sesion", headers=_con_cookie(token, COOKIE_B))
    assert ajena.status_code == 401 and "email" not in ajena.text


async def test_cada_negocio_enmascara_el_email_de_su_propia_ficha():
    app, _ = app_de_prueba()
    en_sol = await _sesion_abierta(app, slug="sol", email="ana@ejemplo.test")
    en_luna = await _sesion_abierta(app, slug="luna", email="bruno@otro.test")
    cliente = http(app)
    r_sol = await cliente.get("/negocios/sol/sesion", headers=_con_cookie(en_sol))
    r_luna = await cliente.get("/negocios/luna/sesion", headers=_con_cookie(en_luna, COOKIE_B))
    assert r_sol.json()["email_enmascarado"] == "a***@ejemplo.test"
    assert r_luna.json()["email_enmascarado"] == "b***@otro.test"


async def test_una_ficha_con_email_viejo_sin_arroba_responde_200_con_el_campo_nulo():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    fichas = pool.conn.acceso.fichas
    fichas[(TENANT_A, "sinarroba")] = fichas.pop((TENANT_A, EMAIL_NORMALIZADO))
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 200
    assert r.json() == {"autenticada": True, "expira_en_seg": r.json()["expira_en_seg"], "email_enmascarado": None}
    assert "sinarroba" not in r.text


async def test_una_ficha_sin_email_responde_200_con_el_campo_nulo():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    fichas = pool.conn.acceso.fichas
    ficha = fichas.pop((TENANT_A, EMAIL_NORMALIZADO))
    fichas[(TENANT_B, "otra@ejemplo.test")] = ficha  # la ficha queda sin email en este negocio
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 200 and r.json()["email_enmascarado"] is None


async def test_una_ficha_anonimizada_no_devuelve_email():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)]
    pool.conn.acceso.datos[ficha]["borrada"] = True
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 200 and r.json()["email_enmascarado"] is None


async def test_la_ruta_de_sesion_no_relaja_la_regla_de_los_diez_minutos_de_mis_datos():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(11 * 60)
    cliente = http(app)
    assert (await cliente.get("/negocios/sol/sesion", headers=_con_cookie(token))).status_code == 200
    r = await cliente.get("/negocios/sol/mis-datos", headers=_con_cookie(token))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "requiere_codigo_reciente"


@pytest.mark.parametrize("error", [ConnectionResetError("conexión cortada"), OSError("base caída")])
async def test_si_la_base_falla_al_leer_el_email_es_503_y_no_500(error):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    original = pool.conn.fetchrow

    async def falla_en_la_base(sql, *args):
        if sql == consultas_datos.SQL_EMAIL_PROPIO:
            raise error
        return await original(sql, *args)

    pool.conn.fetchrow = falla_en_la_base  # type: ignore[method-assign]
    r = await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert "ejemplo.test" not in r.text
