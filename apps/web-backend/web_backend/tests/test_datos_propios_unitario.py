"""Ver y borrar los propios datos: sesión, código verificado hace menos de 10 minutos, re-autenticación y borrado.

La base es el doble en memoria de `soporte_acceso` (el reloj de la base se simula con `avanzar`); lo que depende del
SQL (la anonimización real, los turnos futuros, los grants, la RLS con el rol real) está en `test_integracion_datos`.
"""

import io
import json
import logging
import secrets
import uuid
from datetime import datetime
from http.cookies import SimpleCookie

import asyncpg
import pytest
import sentry_sdk
from turnos_observabilidad import configurar_logging
from turnos_observabilidad.testing import apariciones

from web_backend import acceso, consultas_datos
from web_backend import app as modulo_app
from web_backend.tests.soporte import ORIGEN, TENANT_A, TENANT_B, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import (
    COOKIE_A,
    COOKIE_B,
    EMAIL,
    EMAIL_NORMALIZADO,
    _acciones,
    _con_cookie,
    _entrar,
    _equivocado,
    _pedir,
    _sesion_abierta,
)
from web_backend.tests.test_observabilidad_unitario import _TransporteEnMemoria

RUTA = "/negocios/sol/mis-datos"
REAUTENTICAR = "/negocios/sol/sesion/reautenticar"
NOMBRE = "Ana Perez Gomez"
TELEFONO = "+54 9 11 5555-0123"
# Con letras fuera del hexadecimal: solo con dígitos puede aparecer por azar en un UUID, un id de Sentry o una hora.
CODIGO_DE_PRUEBA = "ZQ493817"


def _con_origen(token: str, **otros) -> dict:
    return _con_cookie(token, Origin=ORIGEN, **otros)


def _ficha(pool, email: str = EMAIL_NORMALIZADO):
    return pool.conn.acceso.fichas[(TENANT_A, email)]


async def _reautenticar(cliente, token, codigo, *, email=EMAIL, slug="sol", origen=ORIGEN, ip=None):
    encabezados = _con_cookie(
        token, **({"Origin": origen} if origen else {}), **({"CF-Connecting-IP": ip} if ip else {})
    )
    return await cliente.post(
        f"/negocios/{slug}/sesion/reautenticar", json={"email": email, "codigo": codigo}, headers=encabezados
    )


async def _con_codigo_nuevo(app, cliente, *, email=EMAIL) -> str:
    assert (await _pedir(cliente, email=email)).status_code == 202
    return app.state.cliente_email.ultimo_codigo()


def _borrada(respuesta, nombre: str = COOKIE_A) -> bool:
    cookie = SimpleCookie(respuesta.headers["set-cookie"])[nombre]
    return cookie.value == "" and cookie["max-age"] == "0"


# --- Sin sesión o con una sesión que no vale: 401 -----------------------------------------------------------------


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
async def test_sin_cookie_es_401_borra_la_cookie_y_no_toca_nada(metodo):
    app, pool = app_de_prueba()
    r = await http(app).request(metodo, RUTA, headers={"Origin": ORIGEN})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert _borrada(r)
    assert pool.conn.acceso.auditoria == [] and pool.conn.acceso.anonimizados == []


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
@pytest.mark.parametrize("estado", ["revocada", "vencida"])
async def test_una_sesion_revocada_o_vencida_es_401(metodo, estado):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.sesiones[0][estado] = True
    r = await http(app).request(metodo, RUTA, headers=_con_origen(token))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida" and _borrada(r)
    assert pool.conn.acceso.anonimizados == []
    assert pool.conn.acceso.fichas  # la ficha sigue


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
@pytest.mark.parametrize("cookie", ["corto", "x" * 44, "!" * 43])
async def test_un_token_mal_formado_es_401_sin_consultar_la_base(metodo, cookie):
    app, pool = app_de_prueba()
    r = await http(app).request(metodo, RUTA, headers=_con_origen(cookie))
    assert r.status_code == 401
    sentencias = pool.conn.sentencias()
    assert consultas_datos.SQL_DATOS_PROPIOS not in sentencias and consultas_datos.SQL_ANONIMIZAR not in sentencias


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
async def test_la_sesion_de_un_negocio_no_sirve_en_otro(metodo):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).request(metodo, "/negocios/luna/mis-datos", headers=_con_origen(token))
    assert r.status_code == 401  # la cookie de un negocio no se manda al otro
    # Tampoco con la cookie de su propio negocio puesta con el nombre del otro: el token no existe allí.
    r = await http(app).request(
        metodo, "/negocios/luna/mis-datos", headers={"Cookie": f"{COOKIE_B}={token}", "Origin": ORIGEN}
    )
    assert r.status_code == 401 and _borrada(r, COOKIE_B)
    assert pool.conn.acceso.anonimizados == [] and (TENANT_A, EMAIL_NORMALIZADO) in pool.conn.acceso.fichas


# --- GET: solo los campos del criterio, de la propia ficha ---------------------------------------------------------


async def test_ver_los_datos_devuelve_solo_los_campos_de_la_propia_ficha():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    estado = pool.conn.acceso
    estado.datos[ficha].update(
        nombre=NOMBRE,
        telefono=TELEFONO,
        politica_version="v1",
        politica_aceptada_at=datetime.fromisoformat("2026-10-01T12:00:00+00:00"),
    )
    estado.agregar_canal(TENANT_A, ficha, "telegram", "123456789", verificado=False)
    # Otra persona del mismo negocio y de otro: no aparece nada de ellas.
    otra = uuid.uuid4()
    estado.fichas[(TENANT_A, "otra@ejemplo.test")] = otra
    estado.datos[otra] = {"nombre": "Otra Persona", "telefono": "+5491100000000"}
    r = await http(app).get(RUTA, headers=_con_cookie(token))
    assert r.status_code == 200
    assert r.json() == {
        "nombre": NOMBRE,
        "telefono": TELEFONO,
        "email": EMAIL_NORMALIZADO,
        "canales": [
            {"canal": "email", "identificador": EMAIL_NORMALIZADO, "verificado": True},
            {"canal": "telegram", "identificador": "123456789", "verificado": False},
        ],
        "politica": {"version": "v1", "aceptada_at": "2026-10-01T12:00:00Z"},
        "lista_espera": [],
    }
    assert "Otra Persona" not in r.text and str(ficha) not in r.text and token not in r.text
    assert r.headers["cache-control"] == "no-store"


async def test_una_ficha_sin_nombre_ni_telefono_ni_politica_devuelve_nulos():
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).get(RUTA, headers=_con_cookie(token))
    assert r.status_code == 200
    assert r.json()["nombre"] is None and r.json()["telefono"] is None and r.json()["politica"] is None
    assert r.json()["email"] == EMAIL_NORMALIZADO


async def test_ver_los_datos_no_escribe_nada():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    antes = len(pool.conn.acceso.auditoria)
    await http(app).get(RUTA, headers=_con_cookie(token))
    assert len(pool.conn.acceso.auditoria) == antes


async def test_si_la_ficha_ya_no_existe_es_404_sin_datos():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    del pool.conn.acceso.datos[_ficha(pool)]
    r = await http(app).get(RUTA, headers=_con_cookie(token))
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"


# --- El código reciente: 10 minutos, borde exacto ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("segundos", "esperado"),
    [(0, 200), (9 * 60 + 59, 200), (10 * 60, 403), (10 * 60 + 1, 403), (3600, 403)],
    ids=["recien_entrada", "9:59", "10:00", "10:01", "una_hora"],
)
async def test_el_codigo_vale_menos_de_diez_minutos_para_ver_los_datos(segundos, esperado):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(segundos)
    r = await http(app).get(RUTA, headers=_con_cookie(token))
    assert r.status_code == esperado
    if esperado == 403:
        assert r.json()["detail"]["codigo"] == "requiere_codigo_reciente"
        assert "set-cookie" not in r.headers  # la sesión sigue valiendo: solo falta una verificación nueva
    # La sesión misma sigue vigente en cualquier caso.
    assert (await http(app).get("/negocios/sol/sesion", headers=_con_cookie(token))).status_code == 200


@pytest.mark.parametrize(
    ("segundos", "esperado"), [(9 * 60 + 59, 204), (10 * 60, 403), (10 * 60 + 1, 403)], ids=["9:59", "10:00", "10:01"]
)
async def test_el_codigo_vale_menos_de_diez_minutos_para_borrar(segundos, esperado):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(segundos)
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == esperado
    if esperado == 403:
        assert r.json()["detail"]["codigo"] == "requiere_codigo_reciente"
        assert pool.conn.acceso.anonimizados == [] and "set-cookie" not in r.headers
        assert pool.conn.acceso.sesiones[0]["revocada"] is False
    else:
        assert pool.conn.acceso.anonimizados == [_ficha_borrada(pool)]


def _ficha_borrada(pool):
    return pool.conn.acceso.anonimizados[0]


def test_la_vigencia_de_la_verificacion_es_de_diez_minutos_en_la_aplicacion_y_en_la_consulta():
    assert acceso.VIGENCIA_VERIFICACION_SEG == 600
    assert acceso.VIGENCIA_VERIFICACION_SEG == acceso.VIGENCIA_CODIGO_MIN * 60


# --- Re-autenticar: un código nuevo renueva la verificación -------------------------------------------------------


async def test_un_codigo_nuevo_renueva_la_verificacion_y_deja_auditoria_sin_datos_personales():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    pool.conn.acceso.avanzar(11 * 60)
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403
    codigo = await _con_codigo_nuevo(app, cliente)
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 200 and r.json() == {"estado": "reautenticada", "vigencia_minutos": 10}
    assert token not in r.text and codigo not in r.text and "set-cookie" not in r.headers
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 200
    # La nueva verificación vale otros 10 minutos, no más.
    pool.conn.acceso.avanzar(9 * 60 + 59)
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 200
    pool.conn.acceso.avanzar(2)
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403
    ultima = [a for a in pool.conn.acceso.auditoria if a["accion"] == "web_sesion_reautenticada"]
    assert len(ultima) == 1
    (fila,) = ultima
    assert (fila["entidad"], fila["entidad_id"], fila["tenant"]) == (
        "sesiones_web",
        pool.conn.acceso.sesiones[0]["id"],
        str(TENANT_A),
    )
    assert fila["actor"] == str(_ficha(pool)) and fila["metadata"] is None
    assert _acciones(pool)[-3:] == ["web_codigo_pedido", "web_codigo_usado", "web_sesion_reautenticada"]


async def test_reautenticar_no_crea_otra_sesion_ni_otra_ficha_ni_cambia_la_cookie():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    antes = len(_acciones(pool))
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 200
    assert len(pool.conn.acceso.sesiones) == 1 and len(pool.conn.acceso.fichas) == 1
    assert _acciones(pool)[antes:] == ["web_codigo_usado", "web_sesion_reautenticada"]


async def test_reautenticar_sin_sesion_es_401_y_no_gasta_el_codigo():
    app, pool = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    r = await cliente.post(REAUTENTICAR, json={"email": EMAIL, "codigo": codigo}, headers={"Origin": ORIGEN})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida" and _borrada(r)
    assert pool.conn.acceso.codigos[0]["usado"] is False and pool.conn.acceso.codigos[0]["intentos"] == 0


async def test_reautenticar_con_la_sesion_revocada_es_401_y_no_gasta_el_codigo():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.sesiones[0]["revocada"] = True
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert pool.conn.acceso.codigos[-1]["usado"] is False


async def test_un_codigo_vencido_no_renueva_la_verificacion():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.codigos[-1]["vencido"] = True
    pool.conn.acceso.avanzar(11 * 60)
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403


async def test_el_codigo_que_abrio_la_sesion_ya_no_sirve_para_reautenticar():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    codigo = app.state.cliente_email.ultimo_codigo()
    r = await _entrar(cliente, codigo)
    token = r.headers["set-cookie"].split("=")[1].split(";")[0]
    pool.conn.acceso.avanzar(11 * 60)
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403


async def test_un_codigo_usado_una_vez_no_sirve_otra_vez():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    assert (await _reautenticar(cliente, token, codigo)).status_code == 200
    pool.conn.acceso.avanzar(11 * 60)
    segundo = await _reautenticar(cliente, token, codigo)
    assert segundo.status_code == 401 and segundo.json()["detail"]["codigo"] == "codigo_invalido"
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403


async def test_un_codigo_equivocado_gasta_un_intento_y_no_renueva():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.avanzar(11 * 60)
    equivocado = _equivocado(codigo)
    r = await _reautenticar(cliente, token, equivocado)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert pool.conn.acceso.codigos[-1]["intentos"] == 1
    fallido = pool.conn.acceso.auditoria[-1]
    assert (fallido["accion"], fallido["metadata"]) == ("web_codigo_fallido", {"intentos": 1})
    assert equivocado not in json.dumps([a["metadata"] for a in pool.conn.acceso.auditoria])
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403


async def test_el_sexto_intento_no_se_acepta_ni_con_el_codigo_correcto():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.avanzar(11 * 60)
    for n in range(1, 6):  # cada intento desde otra IP: el tope por IP no es lo que se prueba acá
        r = await _reautenticar(cliente, token, _equivocado(codigo), ip=f"192.0.2.{n}")
        assert r.status_code == 401
        assert pool.conn.acceso.codigos[-1]["intentos"] == n
    sexto = await _reautenticar(cliente, token, codigo, ip="192.0.2.9")
    assert sexto.status_code == 401 and sexto.json()["detail"]["codigo"] == "codigo_invalido"
    assert pool.conn.acceso.codigos[-1]["intentos"] == 5 and pool.conn.acceso.codigos[-1]["usado"] is False
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403


async def test_el_codigo_de_otro_email_no_renueva_ni_gasta_sus_intentos():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    otro = "otra.persona@ejemplo.test"
    codigo_ajeno = await _con_codigo_nuevo(app, cliente, email=otro)
    pool.conn.acceso.avanzar(11 * 60)
    # Con el email de la otra persona (y su código correcto): la sesión no es suya.
    r = await _reautenticar(cliente, token, codigo_ajeno, email=otro)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    # Con el email propio y el código de la otra persona: tampoco.
    r = await _reautenticar(cliente, token, codigo_ajeno)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    ajeno = next(
        c
        for c in pool.conn.acceso.codigos
        if c["email_hash"] == acceso.hash_email(app.state.config.clave_hmac, TENANT_A, otro)
    )
    assert ajeno["usado"] is False and ajeno["intentos"] == 0
    assert (await cliente.get(RUTA, headers=_con_cookie(token))).status_code == 403


async def test_reautenticar_con_el_codigo_de_otro_negocio_no_sirve():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    assert (await _pedir(cliente, slug="luna")).status_code == 202
    codigo = app.state.cliente_email.ultimo_codigo()
    pool.conn.acceso.avanzar(11 * 60)
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_invalido"
    assert pool.conn.acceso.codigos[-1]["intentos"] == 0


async def test_reautenticar_con_el_email_en_otras_mayusculas_funciona():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    pool.conn.acceso.avanzar(11 * 60)
    assert (await _reautenticar(cliente, token, codigo, email="  ANA.PEREZ@ejemplo.test ")).status_code == 200


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"email": EMAIL},
        {"codigo": "123456"},
        {"email": EMAIL, "codigo": "12345"},
        {"email": EMAIL, "codigo": "1234567"},
        {"email": EMAIL, "codigo": "12345a"},
        {"email": EMAIL, "codigo": "١٢٣٤٥٦"},
        {"email": EMAIL, "codigo": "123456", "extra": 1},
        {"email": "x" * 400, "codigo": "123456"},
        {"email": ["a@b.cd"], "codigo": "123456"},
    ],
)
async def test_un_cuerpo_invalido_es_422_sin_repetir_lo_recibido_y_sin_gastar_intentos(cuerpo):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    await _con_codigo_nuevo(app, cliente)
    r = await cliente.post(REAUTENTICAR, json=cuerpo, headers=_con_cookie(token, Origin=ORIGEN))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert "ana.perez" not in r.text.lower() and "xxx" not in r.text
    assert pool.conn.acceso.codigos[-1]["intentos"] == 0


async def test_un_email_sin_forma_de_email_es_422():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await _reautenticar(http(app), token, "123456", email="no es un email")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_invalido"
    assert "no es un email" not in r.text


async def test_un_cuerpo_demasiado_grande_es_413():
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).post(
        REAUTENTICAR, content=b'{"email": "' + b"a" * 100_000 + b'"}', headers=_con_cookie(token, Origin=ORIGEN)
    )
    assert r.status_code == 413


async def test_reautenticar_con_una_base_caida_es_503():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    original = pool.conn.fetchrow

    async def falla(sql, *args):
        if sql == consultas_datos.SQL_MARCAR_VERIFICACION:
            raise ConnectionResetError("conexión cortada")
        return await original(sql, *args)

    pool.conn.fetchrow = falla  # type: ignore[method-assign]
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    r = await _reautenticar(cliente, token, codigo)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"


# --- Origin: los métodos que escriben exigen el origen propio -------------------------------------------------------


@pytest.mark.parametrize("origen", [None, "https://otro.ejemplo.test", "null"])
async def test_un_pedido_que_escribe_con_origin_ajeno_o_ausente_es_403_y_no_hace_nada(origen):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    encabezados = _con_cookie(token, **({"Origin": origen} if origen else {}))
    borrar = await cliente.delete(RUTA, headers=encabezados)
    assert borrar.status_code == 403
    reauth = await cliente.post(REAUTENTICAR, json={"email": EMAIL, "codigo": "123456"}, headers=encabezados)
    assert reauth.status_code == 403
    assert pool.conn.acceso.anonimizados == [] and pool.conn.acceso.sesiones[0]["revocada"] is False


async def test_el_preflight_admite_delete_desde_el_origen_propio_con_credenciales():
    app, _ = app_de_prueba()
    r = await http(app).options(RUTA, headers={"Origin": ORIGEN, "Access-Control-Request-Method": "DELETE"})
    assert r.status_code == 200 and r.headers["access-control-allow-credentials"] == "true"
    assert "DELETE" in r.headers["access-control-allow-methods"]


async def test_un_delete_con_cuerpo_en_streaming_es_413():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).delete(RUTA, headers=_con_origen(token, **{"Transfer-Encoding": "chunked"}))
    assert r.status_code == 413 and pool.conn.acceso.anonimizados == []


# --- DELETE: anonimiza con el rol de la web y deja la sesión sin efecto --------------------------------------------


async def test_borrar_los_datos_anonimiza_la_ficha_borra_la_cookie_y_responde_204():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    pool.conn.acceso.datos[ficha].update(nombre=NOMBRE, telefono=TELEFONO)
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 204 and r.content == b"" and _borrada(r)
    assert pool.conn.acceso.anonimizados == [ficha]
    # La función de la base (no Python) es la que borra: acá solo se comprueba qué quedó.
    assert pool.conn.acceso.datos[ficha]["borrada"] is True
    assert pool.conn.acceso.canales == {} and pool.conn.acceso.sesiones == [] and pool.conn.acceso.codigos == []
    assert (TENANT_A, EMAIL_NORMALIZADO) not in pool.conn.acceso.fichas


async def test_despues_de_borrar_la_sesion_da_401_y_el_borrado_no_se_repite():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    assert (await cliente.delete(RUTA, headers=_con_origen(token))).status_code == 204
    for r in (
        await cliente.get("/negocios/sol/sesion", headers=_con_cookie(token)),
        await cliente.get(RUTA, headers=_con_cookie(token)),
        await cliente.delete(RUTA, headers=_con_origen(token)),
    ):
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida" and _borrada(r)
    assert len(pool.conn.acceso.anonimizados) == 1


async def test_borrar_deja_en_auditoria_una_accion_del_cliente_por_web_sin_valores_originales():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    pool.conn.acceso.datos[ficha].update(nombre=NOMBRE, telefono=TELEFONO)
    await http(app).delete(RUTA, headers=_con_origen(token))
    constancia = [a for a in pool.conn.acceso.auditoria if a["accion"] == "anonymize_end_customer"]
    assert len(constancia) == 1
    (fila,) = constancia
    assert (fila["entidad"], fila["entidad_id"], fila["tenant"], fila["actor"]) == (
        "end_customers",
        ficha,
        str(TENANT_A),
        str(ficha),
    )
    assert fila["actor_tipo"] == "web"
    texto = json.dumps(pool.conn.acceso.auditoria, default=str)
    for dato in (EMAIL_NORMALIZADO, NOMBRE, TELEFONO, token):
        assert dato not in texto


async def test_el_borrado_no_toca_a_otras_personas_ni_a_otros_negocios():
    app, pool = app_de_prueba()
    otra = await _sesion_abierta(app, email="otra@ejemplo.test")
    ajena = await _sesion_abierta(app, slug="luna", email="otra@ejemplo.test")
    token = await _sesion_abierta(app)
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    estado = pool.conn.acceso
    assert (TENANT_A, "otra@ejemplo.test") in estado.fichas and (TENANT_B, "otra@ejemplo.test") in estado.fichas
    assert len(estado.sesiones) == 2
    assert (await http(app).get(RUTA, headers=_con_cookie(otra))).status_code == 200
    assert (await http(app).get("/negocios/luna/mis-datos", headers=_con_cookie(ajena, COOKIE_B))).status_code == 200


async def test_los_codigos_pedidos_antes_de_existir_la_ficha_quedan_ligados_al_verificar_y_se_borran():
    app, pool = app_de_prueba()
    cliente = http(app)
    # Dos pedidos antes de que exista la ficha: ninguno queda ligado a ella.
    await _pedir(cliente)
    await _pedir(cliente)
    assert [c["end_customer_id"] for c in pool.conn.acceso.codigos] == [None, None]
    r = await _entrar(cliente, app.state.cliente_email.ultimo_codigo())
    assert r.status_code == 200
    ficha = _ficha(pool)
    assert [c["end_customer_id"] for c in pool.conn.acceso.codigos] == [ficha, ficha]
    assert "web_codigos_vinculados" in _acciones(pool)
    token = r.headers["set-cookie"].split("=")[1].split(";")[0]
    assert (await cliente.delete(RUTA, headers=_con_origen(token))).status_code == 204
    assert pool.conn.acceso.codigos == []


async def test_un_pedido_de_codigo_de_otro_email_no_se_liga_a_la_ficha():
    app, pool = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente, email="otra@ejemplo.test")
    await _sesion_abierta(app)
    ajeno = next(c for c in pool.conn.acceso.codigos if c["end_customer_id"] is None)
    assert ajeno["email_hash"] == acceso.hash_email(app.state.config.clave_hmac, TENANT_A, "otra@ejemplo.test")


async def test_no_se_vincula_ni_se_audita_si_no_hay_codigos_por_ligar():
    app, pool = app_de_prueba()
    cliente = http(app)
    ficha = uuid.uuid4()
    pool.conn.acceso.fichas[(TENANT_A, EMAIL_NORMALIZADO)] = ficha  # con la ficha ya creada el pedido sale ligado
    pool.conn.acceso.datos[ficha] = {}
    await _pedir(cliente)
    await _entrar(cliente, app.state.cliente_email.ultimo_codigo())
    assert "web_codigos_vinculados" not in _acciones(pool)


async def test_si_la_sesion_ya_no_existe_al_tomarla_para_borrar_es_401_y_no_anonimiza_ni_audita_otra_vez():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    original = pool.conn.fetchrow

    async def sesion_ya_borrada(sql, *args):
        if sql == consultas_datos.SQL_BLOQUEAR_SESION:
            return None  # el borrado simultáneo terminó entre la lectura de la sesión y este bloqueo
        return await original(sql, *args)

    pool.conn.fetchrow = sesion_ya_borrada  # type: ignore[method-assign]
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida" and _borrada(r)
    assert pool.conn.acceso.anonimizados == [] and consultas_datos.SQL_ANONIMIZAR not in pool.conn.sentencias()
    assert "anonymize_end_customer" not in [a["accion"] for a in pool.conn.acceso.auditoria]


async def test_si_la_base_falla_al_borrar_es_503_y_la_sesion_sigue():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    original = pool.conn.fetchval

    async def falla(sql, *args):
        if sql == consultas_datos.SQL_ANONIMIZAR:
            raise ConnectionResetError("conexión cortada")
        return await original(sql, *args)

    pool.conn.fetchval = falla  # type: ignore[method-assign]
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert pool.conn.acceso.anonimizados == [] and pool.conn.acceso.sesiones[0]["revocada"] is False


async def test_si_la_base_no_puede_pseudonimizar_el_canal_de_chat_es_503_sin_datos_y_la_sesion_sigue(logs):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    original = pool.conn.fetchval

    async def falla(sql, *args):
        if sql == consultas_datos.SQL_ANONIMIZAR:
            raise asyncpg.CheckViolationError(f"violates check constraint para {EMAIL_NORMALIZADO}")
        return await original(sql, *args)

    pool.conn.fetchval = falla  # type: ignore[method-assign]
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "borrado_no_disponible"
    assert EMAIL_NORMALIZADO not in r.text and "set-cookie" not in r.headers
    assert pool.conn.acceso.anonimizados == [] and pool.conn.acceso.sesiones[0]["revocada"] is False
    assert "ROLLBACK" in pool.conn.sentencias() or "COMMIT" not in pool.conn.sentencias()[-1:]
    assert EMAIL_NORMALIZADO not in logs.getvalue() and "borrado_no_disponible" in logs.getvalue()
    assert (await http(app).get(RUTA, headers=_con_cookie(token))).status_code == 200


# --- Entradas con tope y errores que no reflejan el input -----------------------------------------------------------


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
@pytest.mark.parametrize("slug", ["no-existe", "Sol Luna", "x/../y"])
async def test_un_negocio_que_no_resuelve_es_404_sin_repetir_el_slug(metodo, slug):
    app, pool = app_de_prueba()
    r = await http(app).request(metodo, f"/negocios/{slug}/mis-datos", headers={"Origin": ORIGEN})
    assert r.status_code == 404
    assert slug not in r.text and pool.conn.acceso.anonimizados == []


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
async def test_un_slug_mas_largo_que_el_tope_es_422_sin_repetirlo(metodo):
    app, pool = app_de_prueba()
    slug = "a" * 200
    r = await http(app).request(metodo, f"/negocios/{slug}/mis-datos", headers={"Origin": ORIGEN})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert slug not in r.text and pool.adquisiciones == 0


@pytest.mark.parametrize("metodo", ["PUT", "POST"])
async def test_mis_datos_no_admite_otros_metodos(metodo):
    app, _ = app_de_prueba()
    r = await http(app).request(metodo, RUTA, headers={"Origin": ORIGEN})
    assert r.status_code == 405 and r.json()["detail"]["codigo"] == "metodo_no_permitido"


@pytest.mark.parametrize("parametro", ["?email=ana@ejemplo.test", "?id=" + "1" * 36, "?x=" + "a" * 1500])
async def test_los_parametros_de_la_url_se_ignoran_y_no_se_reflejan(parametro):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).get(RUTA + parametro, headers=_con_cookie(token))
    assert r.status_code == 200 and r.json()["email"] == EMAIL_NORMALIZADO
    # Una URL demasiado larga ni siquiera llega a la ruta.
    larga = await http(app).get(RUTA + "?x=" + "a" * 3000, headers=_con_cookie(token))
    assert larga.status_code == 414 and "aaaa" not in larga.text


async def test_ningun_error_refleja_lo_que_mando_la_persona():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = "654321"
    respuestas = [
        await _reautenticar(cliente, token, codigo, email="otra.persona@ejemplo.test"),
        await _reautenticar(cliente, token, codigo, email="no es un email"),
        await cliente.get(RUTA, headers=_con_cookie("t" * 43)),
        await cliente.delete(RUTA, headers=_con_cookie(token, Origin="https://otro.ejemplo.test")),
    ]
    for r in respuestas:
        assert r.status_code >= 400
        for dato in ("otra.persona", "no es un email", codigo, "t" * 43, token, "otro.ejemplo.test"):
            assert dato not in r.text, (r.status_code, dato)


# --- Ningún dato de la persona en logs ni en Sentry -----------------------------------------------------------------


@pytest.fixture
def logs():
    raiz = logging.getLogger()
    antes = list(raiz.handlers)
    nivel = raiz.level
    buf = io.StringIO()
    configurar_logging(stream=buf)
    yield buf
    raiz.handlers = antes
    raiz.setLevel(nivel)


@pytest.fixture
def eventos_de_sentry(monkeypatch):
    eventos: list[dict] = []
    original = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: original(**kw, transport=_TransporteEnMemoria(eventos)))
    yield eventos
    sentry_sdk.flush(timeout=2)
    sentry_sdk.get_global_scope().set_client(None)


async def test_ver_reautenticar_y_borrar_no_dejan_datos_de_la_persona_en_los_logs(logs):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    pool.conn.acceso.datos[ficha].update(nombre=NOMBRE, telefono=TELEFONO)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    await _reautenticar(cliente, token, codigo)
    await _reautenticar(cliente, token, _equivocado(codigo))
    await cliente.get(RUTA + f"?email={EMAIL_NORMALIZADO}&codigo={codigo}", headers=_con_cookie(token))
    await cliente.delete(RUTA, headers=_con_origen(token))
    salida = logs.getvalue()
    assert '"ruta": "/negocios/sol/mis-datos"' in salida and '"estado": 204' in salida
    for dato in (EMAIL_NORMALIZADO, "ana.perez", NOMBRE, "Perez", TELEFONO, "5555-0123", token, str(ficha)):
        assert dato not in salida, dato
    # el código es de seis dígitos: se busca sin mirar horas ni identificadores, que pueden traerlos por azar
    assert apariciones(codigo, *salida.splitlines()) == []


async def test_un_error_al_borrar_no_deja_email_codigo_token_ni_datos_en_sentry_ni_en_los_logs(eventos_de_sentry, logs):
    modulo_app.iniciar_sentry("http://clave@localhost:9/1", modulo_app.SERVICIO, cuerpos_de_pedidos=False)
    token_de_prueba = "sesion-" + secrets.token_hex(6)
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.datos[_ficha(pool)].update(nombre=NOMBRE, telefono=TELEFONO)
    original = pool.conn.fetchval

    async def falla(sql, *args):
        if sql == consultas_datos.SQL_ANONIMIZAR:
            raise RuntimeError(
                f"fallo con {EMAIL_NORMALIZADO} y {TELEFONO} codigo={CODIGO_DE_PRUEBA} token={token_de_prueba}"
            )
        return await original(sql, *args)

    pool.conn.fetchval = falla  # type: ignore[method-assign]
    sentry_sdk.get_current_scope().set_extra("cliente", {"nombre": NOMBRE, "email": EMAIL_NORMALIZADO})
    r = await http(app).delete(
        RUTA + f"?email={EMAIL_NORMALIZADO}&codigo={CODIGO_DE_PRUEBA}", headers=_con_origen(token)
    )
    assert r.status_code == 500
    sentry_sdk.flush(timeout=2)
    assert eventos_de_sentry, "la excepción no llegó a Sentry"
    texto = json.dumps(eventos_de_sentry, default=str) + logs.getvalue()
    for dato in (EMAIL_NORMALIZADO, NOMBRE, "5555-0123", CODIGO_DE_PRUEBA, token_de_prueba, token):
        assert dato not in texto, dato


# --- Los eventos de Google Calendar de la persona ------------------------------------------------------------------


def _turno_con_evento(pool, ficha, evento="evento-de-google", status="confirmed"):
    turno = pool.conn.reservas.agregar_turno(
        TENANT_A, ficha, uuid.uuid4(), uuid.uuid4(), datetime.fromisoformat("2026-11-09T13:00:00+00:00"), status=status
    )
    turno["google_calendar_event_id"] = evento
    return turno


async def test_borrar_encola_la_sincronizacion_de_cada_turno_con_evento_o_confirmado_para_reescribirlo_anonimizado():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    con_evento = [_turno_con_evento(pool, ficha), _turno_con_evento(pool, ficha, "otro", status="completed")]
    ajeno = _turno_con_evento(pool, uuid.uuid4(), "de-otra-persona")
    # confirmado sin id guardado: una creación pudo llegar a Google sin que se guardara su id
    sin_id = pool.conn.reservas.agregar_turno(
        TENANT_A, ficha, uuid.uuid4(), uuid.uuid4(), datetime.fromisoformat("2026-11-12T13:00:00+00:00")
    )
    pendiente = pool.conn.reservas.agregar_turno(
        TENANT_A,
        ficha,
        uuid.uuid4(),
        uuid.uuid4(),
        datetime.fromisoformat("2026-11-13T13:00:00+00:00"),
        status="pending",
    )
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    filas = pool.conn.reservas.outbox
    assert {(f["destino"], f["template"], f["params"]["booking_id"]) for f in filas} == {
        ("negocio", "sincronizacion_calendar", str(t["id"])) for t in [*con_evento, sin_id]
    }
    assert str(pendiente["id"]) not in str(filas) and str(ajeno["id"]) not in str(filas)
    assert all(f["tenant_id"] == TENANT_A and f["demora"] == 0 for f in filas)


async def test_borrar_sin_turnos_con_evento_no_encola_nada():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    assert pool.conn.reservas.outbox == []


async def test_si_falla_encolar_la_sincronizacion_el_borrado_se_deshace_entero():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    _turno_con_evento(pool, _ficha(pool))
    pool.conn.reservas.plantillas_que_fallan.add("sincronizacion_calendar")
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert pool.conn.acceso.anonimizados == [] and pool.conn.acceso.sesiones[0]["revocada"] is False
    assert pool.conn.reservas.outbox == []


@pytest.mark.parametrize("cantidad", [0, 1, 499, 500, 501, 1200])
async def test_borrar_encola_todos_los_turnos_con_evento_por_lotes_sin_repetidos(cantidad):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    propios = [_turno_con_evento(pool, ficha, f"evento-{i}") for i in range(cantidad)]
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    encolados = [f["params"]["booking_id"] for f in pool.conn.reservas.outbox]
    assert len(encolados) == cantidad and set(encolados) == {str(t["id"]) for t in propios}


async def test_borrar_no_encola_turnos_de_la_misma_ficha_en_otro_negocio():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    ajeno = pool.conn.reservas.agregar_turno(
        uuid.uuid4(), ficha, uuid.uuid4(), uuid.uuid4(), datetime.fromisoformat("2026-11-09T13:00:00+00:00")
    )
    propio = _turno_con_evento(pool, ficha)
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    assert [f["params"]["booking_id"] for f in pool.conn.reservas.outbox] == [str(propio["id"])]
    assert str(ajeno["id"]) not in str(pool.conn.reservas.outbox)


# --- Los lotes: bordes, consultas hechas y falla de un lote intermedio -----------------------------------------------


def _contar_consultas_de_lotes(pool):
    """Cuenta cuántas veces se consulta un lote de turnos con evento, y devuelve el contador."""
    original = pool.conn.fetch
    contador = {"consultas": 0}

    async def contando(sql, *args):
        if sql == consultas_datos.SQL_TURNOS_CON_EVENTO:
            contador["consultas"] += 1
        return await original(sql, *args)

    pool.conn.fetch = contando  # type: ignore[method-assign]
    return contador


@pytest.mark.parametrize(
    ("cantidad", "consultas"),
    [(0, 1), (1, 1), (499, 1), (500, 2), (501, 2), (1000, 3), (1001, 3), (1200, 3)],
)
async def test_borrar_consulta_un_lote_mas_cuando_el_ultimo_viene_lleno(cantidad, consultas):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    propios = [_turno_con_evento(pool, ficha, f"evento-{i}") for i in range(cantidad)]
    contador = _contar_consultas_de_lotes(pool)
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    assert contador["consultas"] == consultas
    encolados = [f["params"]["booking_id"] for f in pool.conn.reservas.outbox]
    assert len(encolados) == cantidad and set(encolados) == {str(t["id"]) for t in propios}


@pytest.mark.parametrize(("lote", "cantidad"), [(1, 0), (1, 1), (1, 3), (3, 2), (3, 3), (3, 4), (3, 9), (3, 10)])
async def test_borrar_con_un_lote_chico_encola_cada_turno_una_vez_y_consulta_los_lotes_justos(
    monkeypatch, lote, cantidad
):
    monkeypatch.setattr(consultas_datos, "LOTE_TURNOS_CON_EVENTO", lote)
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    propios = [_turno_con_evento(pool, ficha, f"evento-{i}") for i in range(cantidad)]
    contador = _contar_consultas_de_lotes(pool)
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    assert contador["consultas"] == cantidad // lote + 1
    encolados = [f["params"]["booking_id"] for f in pool.conn.reservas.outbox]
    assert len(encolados) == cantidad and set(encolados) == {str(t["id"]) for t in propios}


def _hacer_fallar_el_lote(pool, numero):
    """Hace que la consulta del lote número `numero` (desde 1) falle una vez con la base cortada."""
    original = pool.conn.fetch
    estado = {"consultas": 0, "fallar": True}

    async def falla(sql, *args):
        if sql == consultas_datos.SQL_TURNOS_CON_EVENTO:
            estado["consultas"] += 1
            if estado["fallar"] and estado["consultas"] == numero:
                raise ConnectionResetError("conexión cortada")
        return await original(sql, *args)

    pool.conn.fetch = falla  # type: ignore[method-assign]
    return estado


async def test_si_falla_un_lote_intermedio_el_borrado_se_deshace_y_al_reintentar_se_completa_sin_repetir():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    propios = [_turno_con_evento(pool, ficha, f"evento-{i}") for i in range(1200)]  # tres lotes: 500, 500 y 200
    estado = _hacer_fallar_el_lote(pool, 2)  # el primero sale bien, el segundo falla

    r = await http(app).delete(RUTA, headers=_con_origen(token))
    # Error de dominio con su código (nunca un 500) y nada a medias: ni encolados del primer lote ni ficha anonimizada.
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert pool.conn.reservas.outbox == []
    assert pool.conn.acceso.anonimizados == [] and pool.conn.acceso.sesiones[0]["revocada"] is False

    # La sesión sigue valiendo: reintentar completa los tres lotes, cada turno una sola vez.
    estado["fallar"] = False
    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 204
    encolados = [f["params"]["booking_id"] for f in pool.conn.reservas.outbox]
    assert len(encolados) == 1200 and set(encolados) == {str(t["id"]) for t in propios}
    assert len(pool.conn.acceso.anonimizados) == 1


async def test_si_falla_la_consulta_del_ultimo_lote_el_borrado_se_deshace_y_al_reintentar_se_completa():
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    ficha = _ficha(pool)
    propios = [_turno_con_evento(pool, ficha, f"evento-{i}") for i in range(1200)]
    estado = _hacer_fallar_el_lote(pool, 3)

    r = await http(app).delete(RUTA, headers=_con_origen(token))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    assert pool.conn.reservas.outbox == [] and pool.conn.acceso.anonimizados == []

    estado["fallar"] = False
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    encolados = [f["params"]["booking_id"] for f in pool.conn.reservas.outbox]
    assert len(encolados) == 1200 and set(encolados) == {str(t["id"]) for t in propios}
