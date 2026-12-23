"""El 422 de validación de este backend es un error de dominio y el contrato no declara `HTTPValidationError`."""

import logging

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http

ERROR_FIJO = {"detail": {"codigo": "parametros_invalidos", "mensaje": "Los parámetros del pedido no son válidos."}}
CABECERAS = {"Origin": ORIGEN}
SECRETO = "contrasena-de-prueba-" + "z" * 30


async def test_login_con_password_invalido_no_lo_repite_ni_en_la_respuesta_ni_en_los_logs(caplog):
    app = app_de_prueba()[0]
    caplog.set_level(logging.DEBUG)
    async with http(app) as c:
        for password in ([SECRETO], {"p": SECRETO}, SECRETO * 100, None, 5):
            r = await c.post("/auth/login", json={"email": "a@b.co", "password": password}, headers=CABECERAS)
            assert r.status_code == 422, r.text
            assert r.json() == ERROR_FIJO
            assert SECRETO not in r.text
    assert SECRETO not in caplog.text


async def test_cuerpos_que_no_son_un_objeto_json_son_422_de_dominio_y_nunca_500():
    app = app_de_prueba()[0]
    async with http(app) as c:
        for contenido in (b"", b"[]", b"null", b'"texto"', b"{", b"\xff\xfe\x00"):
            r = await c.post(
                "/auth/login", content=contenido, headers={**CABECERAS, "Content-Type": "application/json"}
            )
            assert r.status_code in (400, 422), (contenido, r.status_code)
            if r.status_code == 422:
                assert r.json() == ERROR_FIJO, contenido


def test_el_contrato_no_declara_httpvalidationerror():
    esquema = app_de_prueba()[0].openapi()
    assert "HTTPValidationError" not in str(esquema)
    assert "ValidationError" not in esquema["components"]["schemas"]
    respuestas_422 = [
        op["responses"]["422"] for ruta in esquema["paths"].values() for op in ruta.values() if "422" in op["responses"]
    ]
    assert respuestas_422
    for r in respuestas_422:
        assert r["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/ErrorOut"}
