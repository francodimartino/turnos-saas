"""En toda ruta con sesión que recibe cuerpo se verifica primero la sesión y después el cuerpo: un anónimo con un
cuerpo inválido recibe 401 (no 422) y no se entera de la forma que el pedido espera."""

import uuid

import pytest

from web_backend.tests.soporte import ORIGEN, app_de_prueba, http
from web_backend.tests.test_acceso_unitario import _con_cookie, _sesion_abierta

ID_TURNO = str(uuid.uuid4())

RUTAS_CON_CUERPO = [
    "/negocios/sol/reservas",
    f"/negocios/sol/reservas/{ID_TURNO}/mover",
    "/negocios/sol/sesion/reautenticar",
    "/negocios/sol/mis-datos/email/codigos",
    "/negocios/sol/mis-datos/email",
]

CUERPOS_INVALIDOS = [
    pytest.param(b"", id="vacio"),
    pytest.param(b"no es json {", id="no_es_json"),
    pytest.param(b"null", id="nulo"),
    pytest.param(b"[]", id="lista"),
    pytest.param(b"{}", id="objeto_vacio"),
    pytest.param(b'{"email": 5, "codigo": 5, "inicio": 5}', id="tipos_cambiados"),
    pytest.param(b"\xff\xfe\x00", id="bytes_invalidos"),
    pytest.param(b'{"email": "no es un email", "codigo": "1"}', id="email_sin_forma"),
]


@pytest.mark.parametrize("ruta", RUTAS_CON_CUERPO)
@pytest.mark.parametrize("contenido", CUERPOS_INVALIDOS)
async def test_sin_sesion_un_cuerpo_invalido_es_401_y_no_422(ruta, contenido):
    app, _ = app_de_prueba()
    r = await http(app).post(ruta, content=contenido, headers={"Origin": ORIGEN, "Content-Type": "application/json"})
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert "campos" not in r.text and "email" not in r.text.lower().replace("sesion_invalida", "")


@pytest.mark.parametrize("ruta", RUTAS_CON_CUERPO)
@pytest.mark.parametrize("contenido", CUERPOS_INVALIDOS[:7])
async def test_con_sesion_un_cuerpo_invalido_sigue_siendo_422(ruta, contenido):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).post(
        ruta, content=contenido, headers=_con_cookie(token, Origin=ORIGEN, **{"Content-Type": "application/json"})
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"


async def test_con_sesion_un_email_sin_forma_de_email_sigue_siendo_422_con_su_codigo():
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    r = await http(app).post(
        "/negocios/sol/sesion/reautenticar",
        json={"email": "no es un email", "codigo": "123456"},
        headers=_con_cookie(token, Origin=ORIGEN),
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_invalido"
