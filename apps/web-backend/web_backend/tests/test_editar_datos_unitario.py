"""Editar los propios datos: nombre y teléfono con la sesión, y email con un código enviado al email nuevo.

La base es el doble en memoria de `soporte_acceso`; lo que depende del SQL y de los triggers (el cierre de acceso al
cambiar el email, los grants, la RLS, las carreras) está en `test_integracion_editar_datos`.
"""

import pytest
from turnos_observabilidad.testing import apariciones

from web_backend.tests.soporte import ORIGEN, TENANT_A, TENANT_B, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import (
    COOKIE_B,
    EMAIL,
    EMAIL_NORMALIZADO,
    _acciones,
    _con_cookie,
    _entrar,
    _equivocado,
    _sesion_abierta,
    _token_de,
)

RUTA = "/negocios/sol/mis-datos"
PEDIR = "/negocios/sol/mis-datos/email/codigos"
CONFIRMAR = "/negocios/sol/mis-datos/email"
NUEVO = "Nueva.Casilla@Ejemplo.test"
NUEVO_NORMALIZADO = "nueva.casilla@ejemplo.test"
OTRA = "otra.persona@ejemplo.test"


def _origen(token: str, **otros) -> dict:
    return _con_cookie(token, Origin=ORIGEN, **otros)


def _ficha(pool, email=EMAIL_NORMALIZADO, tenant=TENANT_A):
    return pool.conn.acceso.fichas[(tenant, email)]


async def _pedir_cambio(app, token, email=NUEVO, **cuerpo):
    cuerpo = {"email": email, "turnstile_token": "captcha", **cuerpo}
    return await http(app).post(PEDIR, json=cuerpo, headers=_origen(token))


async def _confirmar(app, token, codigo, email=NUEVO):
    return await http(app).post(CONFIRMAR, json={"email": email, "codigo": codigo}, headers=_origen(token))


async def _codigo_de_cambio(app, token, email=NUEVO) -> str:
    assert (await _pedir_cambio(app, token, email)).status_code == 202
    return app.state.cliente_email.ultimo_codigo()


# --- Nombre y teléfono --------------------------------------------------------------------------------------------


async def test_cambia_nombre_y_telefono_normalizado_de_la_propia_ficha_y_audita_solo_los_campos():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).patch(RUTA, json={"nombre": "  Ana Pérez ", "telefono": "11 5555-0123"}, headers=_origen(token))
    assert r.status_code == 200
    assert r.json()["nombre"] == "Ana Pérez" and r.json()["telefono"] == "+5491155550123"
    assert pool.conn.acceso.datos[_ficha(pool)] == {"nombre": "Ana Pérez", "telefono": "+5491155550123"}
    fila = pool.conn.acceso.auditoria[-1]
    assert fila["accion"] == "web_datos_editados" and fila["metadata"] == {"campos": ["name", "phone"]}
    assert fila["entidad_id"] == _ficha(pool) and fila["actor"] == str(_ficha(pool))
    assert "Ana" not in repr(fila)
    assert apariciones("5555", fila) == []  # sin mirar los uuid de la fila, que pueden traer esos dígitos por azar


async def test_solo_cambia_lo_enviado_y_sin_diferencias_no_audita():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.datos[_ficha(pool)] = {"nombre": "Ana", "telefono": "+5491155550123"}
    cliente = http(app)
    r = await cliente.patch(RUTA, json={"nombre": "Anita"}, headers=_origen(token))
    assert r.status_code == 200 and r.json()["telefono"] == "+5491155550123"
    assert pool.conn.acceso.auditoria[-1]["metadata"] == {"campos": ["name"]}
    antes = len(pool.conn.acceso.auditoria)
    r = await cliente.patch(RUTA, json={"nombre": "Anita"}, headers=_origen(token))
    assert r.status_code == 200 and len(pool.conn.acceso.auditoria) == antes


async def test_un_telefono_de_otra_ficha_se_guarda_sin_unir_ni_pisar_ni_revelar_nada():
    app, pool = app_de_prueba()
    await _sesion_abierta(app, email=OTRA)
    ajena = _ficha(pool, OTRA)
    pool.conn.acceso.datos[ajena] = {"nombre": "Beto Ajeno", "telefono": "+5491155550999"}
    token = await _sesion_abierta(app)
    r = await http(app).patch(RUTA, json={"telefono": "+5491155550999"}, headers=_origen(token))
    assert r.status_code == 200
    assert "Beto" not in r.text and OTRA not in r.text
    assert pool.conn.acceso.datos[ajena] == {"nombre": "Beto Ajeno", "telefono": "+5491155550999"}
    assert _ficha(pool) != ajena


@pytest.mark.parametrize(
    ("cuerpo", "codigo"),
    [
        ({"nombre": "   "}, "nombre_invalido"),
        ({"nombre": "Ana‮"}, "nombre_invalido"),
        ({"telefono": "123"}, "telefono_invalido"),
        ({"nombre": "Ana", "telefono": "abc"}, "telefono_invalido"),
        ({}, "sin_cambios"),
        ({"email": "otro@ejemplo.test"}, "parametros_invalidos"),
        ({"nombre": "a" * 101}, "parametros_invalidos"),
    ],
)
async def test_rechaza_lo_que_no_valida_igual_que_al_reservar(cuerpo, codigo):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).patch(RUTA, json=cuerpo, headers=_origen(token))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == codigo
    assert "web_datos_editados" not in _acciones(pool)


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("PATCH", RUTA, {"nombre": "Ana"}),
        ("POST", PEDIR, {"email": NUEVO}),
        ("POST", CONFIRMAR, {"email": NUEVO, "codigo": "123456"}),
    ],
)
async def test_exigen_origin_propio_y_sesion(metodo, ruta, cuerpo):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    for extra in ({}, {"Origin": "https://otro.example"}):
        r = await http(app).request(metodo, ruta, json=cuerpo, headers=_con_cookie(token, **extra))
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "origen_no_permitido"
    r = await http(app).request(metodo, ruta, json=cuerpo, headers={"Origin": ORIGEN})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"), [("PATCH", RUTA, {"nombre": "Ana"}), ("POST", PEDIR, {"email": NUEVO})]
)
async def test_exigen_un_codigo_verificado_hace_menos_de_diez_minutos(metodo, ruta, cuerpo):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    enviados = len(app.state.cliente_email.enviados)
    pool.conn.acceso.avanzar(601)
    r = await http(app).request(metodo, ruta, json=cuerpo, headers=_origen(token))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "requiere_codigo_reciente"
    assert len(app.state.cliente_email.enviados) == enviados


async def test_la_sesion_de_otro_negocio_no_edita():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).patch(
        "/negocios/luna/mis-datos",
        json={"nombre": "X y Z"},
        headers={"Cookie": f"{COOKIE_B}={token}", "Origin": ORIGEN},
    )
    assert r.status_code == 401


async def test_el_cambio_afecta_solo_la_ficha_de_ese_negocio():
    app, pool = app_de_prueba()
    token_b = await _sesion_abierta(app, slug="luna")
    token = await _sesion_abierta(app)
    ficha_b = _ficha(pool, tenant=TENANT_B)
    assert (await http(app).patch(RUTA, json={"nombre": "Solo Sol"}, headers=_origen(token))).status_code == 200
    codigo = await _codigo_de_cambio(app, token)
    assert (await _confirmar(app, token, codigo)).status_code == 200
    assert _ficha(pool, tenant=TENANT_B) == ficha_b and pool.conn.acceso.datos[ficha_b] == {}
    assert (TENANT_A, EMAIL_NORMALIZADO) not in pool.conn.acceso.fichas
    r = await http(app).get("/negocios/luna/sesion", headers={"Cookie": f"{COOKIE_B}={token_b}"})
    assert r.status_code == 200


# --- Email: pedir el código ----------------------------------------------------------------------------------------


async def test_el_codigo_va_al_email_nuevo_y_el_anterior_sigue_valiendo():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await _pedir_cambio(app, token)
    assert r.status_code == 202 and r.json() == {"estado": "enviado", "vigencia_minutos": 10}
    enviado = app.state.cliente_email.enviados[-1]
    assert enviado["destino"] == NUEVO_NORMALIZADO and "confirmar este email" in enviado["texto"]
    assert _ficha(pool) is not None and (TENANT_A, NUEVO_NORMALIZADO) not in pool.conn.acceso.fichas
    assert pool.conn.acceso.codigos[-1]["end_customer_id"] == _ficha(pool)
    assert app.state.turnstile.acciones[-1] == "pedir_codigo"


async def test_pedir_el_codigo_responde_igual_si_el_email_es_de_otra_ficha():
    app, pool = app_de_prueba()
    await _sesion_abierta(app, email=OTRA)
    token = await _sesion_abierta(app)
    libre = await _pedir_cambio(app, token, NUEVO)
    ocupado = await _pedir_cambio(app, token, OTRA)
    assert (libre.status_code, libre.json()) == (ocupado.status_code, ocupado.json())
    assert app.state.cliente_email.enviados[-1]["destino"] == OTRA


async def test_pedir_el_mismo_email_es_422_sin_enviar():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    enviados = len(app.state.cliente_email.enviados)
    r = await _pedir_cambio(app, token, EMAIL)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_sin_cambios"
    assert len(app.state.cliente_email.enviados) == enviados


async def test_los_pedidos_de_cambio_comparten_el_tope_por_email():
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    estados = [(await _pedir_cambio(app, token)).status_code for _ in range(6)]
    assert estados == [202] * 5 + [429]


async def test_el_captcha_invalido_no_envia():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    app.state.turnstile.valido = False
    enviados = len(app.state.cliente_email.enviados)
    r = await _pedir_cambio(app, token)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert len(app.state.cliente_email.enviados) == enviados


# --- Email: confirmar ----------------------------------------------------------------------------------------------


async def test_con_el_codigo_cambia_el_email_avisa_al_anterior_y_cierra_las_otras_sesiones():
    app, pool = app_de_prueba()
    otra_sesion = await _sesion_abierta(app)
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    codigo = await _codigo_de_cambio(app, token)
    r = await _confirmar(app, token, codigo)
    assert r.status_code == 200 and r.json()["email"] == NUEVO_NORMALIZADO
    assert _ficha(pool, NUEVO_NORMALIZADO) == ficha
    nuevo_token = _token_de(r)
    assert nuevo_token != token
    cliente = http(app)
    for viejo in (otra_sesion, token):
        assert (await cliente.get("/negocios/sol/sesion", headers=_con_cookie(viejo))).status_code == 401
    assert (await cliente.get(RUTA, headers=_con_cookie(nuevo_token))).status_code == 200
    aviso = app.state.cliente_email.enviados[-1]
    assert aviso["destino"] == EMAIL_NORMALIZADO and codigo not in aviso["texto"]
    assert NUEVO_NORMALIZADO not in aviso["texto"] and "n***@ejemplo.test" in aviso["texto"]
    fila = next(a for a in pool.conn.acceso.auditoria if a["accion"] == "web_email_cambiado")
    assert fila["metadata"] == {"campos": ["email"]} and "ejemplo" not in repr(fila)


async def test_si_el_aviso_al_anterior_falla_el_cambio_queda_hecho():
    from turnos_email import ErrorEmail

    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    codigo = await _codigo_de_cambio(app, token)
    app.state.cliente_email.error = ErrorEmail()
    r = await _confirmar(app, token, codigo)
    assert r.status_code == 200 and (TENANT_A, NUEVO_NORMALIZADO) in pool.conn.acceso.fichas


async def test_un_codigo_de_cambio_no_abre_sesion_ni_uno_de_ingreso_cambia_el_email():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    codigo = await _codigo_de_cambio(app, token)
    r = await _entrar(http(app), codigo, email=NUEVO)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    r = await http(app).post(
        "/negocios/sol/codigos", json={"email": NUEVO, "turnstile_token": "c"}, headers={"Origin": ORIGEN}
    )
    assert r.status_code == 202
    r = await _confirmar(app, token, app.state.cliente_email.ultimo_codigo())
    # El de ingreso no sirve para cambiar; el de cambio, que se pidió antes, sigue intacto.
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert (await _confirmar(app, token, codigo)).status_code == 200


async def test_el_codigo_de_cambio_vale_solo_para_la_ficha_y_el_email_que_lo_pidieron():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    codigo = await _codigo_de_cambio(app, token)
    otro = await _sesion_abierta(app, email=OTRA)
    assert (await _confirmar(app, otro, codigo)).status_code == 401
    assert (await _confirmar(app, token, codigo, "distinto@ejemplo.test")).status_code == 401
    assert (await _confirmar(app, token, codigo)).status_code == 200


async def test_se_usa_una_sola_vez_y_admite_cinco_intentos():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    codigo = await _codigo_de_cambio(app, token)
    for n in range(5):
        r = await http(app).post(
            CONFIRMAR,
            json={"email": NUEVO, "codigo": _equivocado(codigo)},
            headers=_origen(token, **{"CF-Connecting-IP": f"192.0.2.{n}"}),
        )
        assert r.status_code == 401
    r = await http(app).post(
        CONFIRMAR, json={"email": NUEVO, "codigo": codigo}, headers=_origen(token, **{"CF-Connecting-IP": "192.0.2.9"})
    )
    assert r.status_code == 401 and (TENANT_A, EMAIL_NORMALIZADO) in pool.conn.acceso.fichas


async def test_si_el_email_es_de_otra_ficha_no_une_ni_pisa_nada():
    app, pool = app_de_prueba()
    await _sesion_abierta(app, email=OTRA)
    ajena = _ficha(pool, OTRA)
    pool.conn.acceso.datos[ajena] = {"nombre": "Beto Ajeno"}
    token = await _sesion_abierta(app)
    propia = _ficha(pool)
    codigo = await _codigo_de_cambio(app, token, OTRA)
    r = await _confirmar(app, token, codigo, OTRA)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "email_no_disponible"
    assert "Beto" not in r.text
    assert _ficha(pool) == propia and _ficha(pool, OTRA) == ajena
    # El código quedó gastado y la sesión sigue.
    assert (await _confirmar(app, token, codigo, OTRA)).status_code == 401
    assert (await http(app).get(RUTA, headers=_con_cookie(token))).status_code == 200


async def test_el_preflight_admite_patch():
    app, _ = app_de_prueba()
    r = await http(app).options(RUTA, headers={"Origin": ORIGEN, "Access-Control-Request-Method": "PATCH"})
    assert r.status_code == 200 and "PATCH" in r.headers["access-control-allow-methods"]
