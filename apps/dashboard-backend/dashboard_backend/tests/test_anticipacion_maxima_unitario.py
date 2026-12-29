"""Anticipación máxima de reserva en los settings del local: solo el owner la cambia, rango entero 1..365 con código
estable, valor efectivo en las lecturas y auditoría solo con el nombre de la clave. Sin base real."""

import json
import uuid

import pytest

from dashboard_backend.tests import test_catalogo_unitario
from dashboard_backend.tests.soporte import ORIGEN, apariciones, http, token
from dashboard_backend.tests.test_catalogo_unitario import TENANT, USUARIO, _pedir, entorno  # noqa: F401

CLAVE = "booking_max_advance_days"


def _owner(conn):
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}


def _crudo(app, cuerpo: bytes):
    h = {"Origin": ORIGEN, "Cookie": f"__Host-dash_acceso={token(user_id=USUARIO, tenant_id=TENANT)}"}
    return http(app).request(
        "PATCH", "/local/settings", content=cuerpo, headers={**h, "Content-Type": "application/json"}
    )


async def test_staff_que_no_es_owner_recibe_403_y_no_se_escribe(entorno):  # noqa: F811
    app, conn = entorno
    conn.fila = {"settings": {}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: 30}})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "no_es_owner"
    assert conn.escrituras() == []


async def test_staff_que_no_es_owner_tampoco_puede_borrarla(entorno):  # noqa: F811
    app, conn = entorno
    conn.fila = {"settings": {CLAVE: 30}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: None}})
    assert r.status_code == 403, r.text
    assert conn.escrituras() == []


async def test_el_403_gana_sobre_el_422_de_un_valor_invalido(entorno):  # noqa: F811
    app, conn = entorno
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: 9999}})
    assert r.status_code == 403, r.text
    assert conn.escrituras() == []


async def test_el_staff_sigue_editando_el_resto_de_los_settings(entorno):  # noqa: F811
    app, conn = entorno
    conn.fila = {"settings": {}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {"local_direccion": "Calle 1"}})
    assert r.status_code == 200, r.text


async def test_el_owner_la_guarda_y_la_respuesta_la_trae(entorno):  # noqa: F811
    app, conn = entorno
    _owner(conn)
    conn.fila = {"settings": {"local_direccion": "Calle 1"}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: 30}})
    assert r.status_code == 200, r.text
    escrituras = [args for sql, args in conn.ejecutado if sql.lstrip().lower().startswith("update")]
    assert json.loads(escrituras[0][1]) == {"local_direccion": "Calle 1", CLAVE: 30}


@pytest.mark.parametrize("valor", [1, 365])
async def test_los_bordes_del_rango_se_aceptan(entorno, valor):  # noqa: F811
    app, conn = entorno
    _owner(conn)
    conn.fila = {"settings": {}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: valor}})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("valor", [0, -1, 366, 10**12, 30.5, 30.0, "30", "", True, False, [], {}, [30]])
async def test_valor_invalido_es_422_con_codigo_de_dominio_y_sin_escribir(entorno, valor):  # noqa: F811
    app, conn = entorno
    _owner(conn)
    conn.fila = {"settings": {}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: valor}})
    assert r.status_code == 422, r.text
    detalle = r.json()["detail"]
    assert detalle["codigo"] == "anticipacion_maxima_invalida"
    assert CLAVE in detalle["mensaje"]
    assert conn.escrituras() == []


@pytest.mark.parametrize("literal", ["Infinity", "-Infinity", "NaN"])
async def test_no_finitos_son_422_y_no_500(entorno, literal):  # noqa: F811
    app, conn = entorno
    _owner(conn)
    conn.fila = {"settings": {}}
    r = await _crudo(app, f'{{"settings": {{"{CLAVE}": {literal}}}}}'.encode())
    assert r.status_code == 422, r.text
    assert conn.escrituras() == []


async def test_el_owner_puede_borrarla_y_vuelve_el_default(entorno):  # noqa: F811
    app, conn = entorno
    _owner(conn)
    conn.fila = {"settings": {CLAVE: 30}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: None}})
    assert r.status_code == 200, r.text
    escrituras = [args for sql, args in conn.ejecutado if sql.lstrip().lower().startswith("update")]
    assert json.loads(escrituras[0][1]) == {}


async def test_la_auditoria_lleva_solo_el_nombre_de_la_clave(entorno):  # noqa: F811
    app, conn = entorno
    _owner(conn)
    conn.fila = {"settings": {}}
    r = await _pedir(app, "PATCH", "/local/settings", {"settings": {CLAVE: 217}})
    assert r.status_code == 200, r.text
    assert len(conn.auditoria) == 1
    args = conn.auditoria[0]
    assert "settings_updated" in args
    assert {"claves": [CLAVE]} in [json.loads(a) for a in args if isinstance(a, str) and a.startswith("{")]
    assert apariciones("217", args) == []


@pytest.mark.parametrize(
    ("guardado", "esperado"),
    [
        ({}, 90),
        ({CLAVE: 30}, 30),
        ({CLAVE: 30.0}, 30),
        ({CLAVE: 1}, 1),
        ({CLAVE: 365}, 365),
        ({CLAVE: 999}, 90),
        ({CLAVE: "x"}, 90),
    ],
)
async def test_la_lectura_trae_el_valor_del_negocio_o_90(entorno, guardado, esperado):  # noqa: F811
    app, conn = entorno
    conn.fila = {"settings": guardado}
    r = await http(app).get(
        "/local/settings",
        headers={"Origin": ORIGEN, "Cookie": f"__Host-dash_acceso={token(user_id=USUARIO, tenant_id=TENANT)}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["settings"][CLAVE] == esperado


async def test_la_auditoria_no_depende_de_que_un_uuid_contenga_el_valor(entorno, monkeypatch):  # noqa: F811
    """El negocio es un argumento de la auditoría: con un id aleatorio podía contener "217" por casualidad."""
    monkeypatch.setattr(test_catalogo_unitario, "TENANT", uuid.UUID("a1b2c3d4-0217-4217-a217-f4bf6c7f217d"))
    await test_la_auditoria_lleva_solo_el_nombre_de_la_clave(entorno)


@pytest.mark.parametrize(
    "argumento",
    [
        '{"claves": ["x"], "valor": 217}',
        '{"a": {"b": ["de 90 a 217 dias"]}}',
        '{"217": 1}',
        "quedó en 217",
        "[filtrado] 217",
        "20261217",
        217,
    ],
)
def test_una_fuga_del_valor_en_la_auditoria_se_detecta(argumento):
    assert apariciones("217", ("settings_updated", uuid.uuid4(), argumento))


def test_los_identificadores_y_las_marcas_de_tiempo_no_cuentan_como_fuga():
    con_217 = uuid.UUID("a1b2c3d4-0217-4217-a217-f4bf6c7f217d")
    assert apariciones("217", (con_217, str(con_217), "217" + "a" * 61, "2026-12-29T10:21:07.000217+00:00")) == []
