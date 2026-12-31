"""Confirmar un teléfono: `POST /clientes/{id}/telefono/confirmar` y `telefono_sin_comprobar` en la ficha.

La marca la escribe la función `confirmar_telefono_cliente` de la base (probada con pgTAP y contra Postgres real).
"""

import uuid

import pytest

from dashboard_backend import clientes as c
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_clientes import app_clientes
from dashboard_backend.tests.test_clientes_unitario import TENANT, _h
from dashboard_backend.tests.test_turnos_unitario import _con_permisos

FICHA = uuid.uuid4()
OTRA = uuid.uuid4()
TEL = "+5491155500101"
ACCION = "customer_phone_confirmed"


def _app(*, confiable=False, **ficha):
    app, conn, _ = app_clientes()
    datos = {"id": FICHA, "tenant_id": TENANT, "phone": TEL, "name": "Ana Prueba", "telefono_confiable": confiable}
    conn.clientes[FICHA] = conn._fila(**(datos | ficha))
    return app, conn


async def _confirmar(app, telefono=TEL, cliente=FICHA, **kw):
    return await http(app).post(
        f"/clientes/{cliente}/telefono/confirmar", json={"telefono": telefono}, headers=_h(escribe=True, **kw)
    )


def _marcas(conn):
    return [args for sql, args in conn.ejecutado if sql == c.SQL_CONFIRMAR_TELEFONO]


def _auditadas(conn):
    return [(a[0], a[1], a[2], a[3]) for a in conn.auditoria]


@pytest.mark.parametrize(
    ("confiable", "telefono", "esperado"),
    [(False, TEL, True), (True, TEL, False), (False, None, False)],
)
async def test_la_ficha_dice_si_el_telefono_esta_sin_comprobar(confiable, telefono, esperado):
    app, _ = _app(confiable=confiable, phone=telefono)
    r = await http(app).get(f"/clientes/{FICHA}", headers=_h(escribe=False))
    assert r.status_code == 200, r.text
    assert r.json()["telefono_sin_comprobar"] is esperado
    assert "telefono_confiable" not in r.json()


async def test_confirmar_marca_el_numero_que_se_vio_y_audita_sin_datos_personales():
    app, conn = _app()
    r = await _confirmar(app)
    assert r.status_code == 200, r.text
    assert (r.json()["id"], r.json()["telefono_sin_comprobar"]) == (str(FICHA), False)
    assert _marcas(conn) == [(FICHA, TEL)]
    assert _auditadas(conn) == [(ACCION, "end_customers", FICHA, None)]
    # Se serializa con las altas y ediciones del mismo número antes de mirar si otra ficha lo tiene.
    orden = conn.sentencias()
    assert orden.index(c.SQL_BLOQUEO_ALTA) < orden.index(c.SQL_DUPLICADO) < orden.index(c.SQL_CONFIRMAR_TELEFONO)


async def test_confirmar_uno_ya_confirmado_no_escribe_ni_audita():
    app, conn = _app(confiable=True)
    r = await _confirmar(app)
    assert (r.status_code, r.json()["telefono_sin_comprobar"]) == (200, False)
    assert not _marcas(conn)
    assert not conn.auditoria


@pytest.mark.parametrize("actual", ["+5491155500999", None])
async def test_si_el_numero_cambio_desde_que_se_vio_no_se_confirma(actual):
    app, conn = _app(phone=actual)
    r = await _confirmar(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "telefono_cambiado")
    assert not _marcas(conn)
    assert not conn.auditoria


async def test_si_cambia_entre_la_lectura_y_la_marca_no_se_confirma():
    app, conn = _app()
    conn.al_confirmar = lambda fila: fila.update(phone="+5491155500999")
    r = await _confirmar(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "telefono_cambiado")
    assert not conn.auditoria


async def test_si_otra_persona_lo_confirmo_en_el_medio_responde_bien_sin_auditar_de_nuevo():
    app, conn = _app()
    conn.al_confirmar = lambda fila: fila.update(telefono_confiable=True)
    r = await _confirmar(app)
    assert (r.status_code, r.json()["telefono_sin_comprobar"]) == (200, False)
    assert not conn.auditoria


async def test_en_otra_ficha_responde_cual_es_con_su_nombre_sin_marcar_ni_unir():
    app, conn = _app()
    conn.clientes[OTRA] = conn._fila(id=OTRA, tenant_id=TENANT, phone=TEL, name="Ana P.")
    conn.duplicado = OTRA
    r = await _confirmar(app)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "codigo": "cliente_duplicado",
        "mensaje": "Ese teléfono ya está en otra ficha",
        "cliente_id": str(OTRA),
        "cliente_nombre": "Ana P.",
    }
    assert not _marcas(conn)
    assert not conn.sentencias_que_contienen("unir_end_customers")
    assert not conn.auditoria


async def test_sin_permiso_de_ver_clientes_la_otra_ficha_va_sin_nombre():
    app, conn = _app()
    conn.clientes[OTRA] = conn._fila(id=OTRA, tenant_id=TENANT, phone=TEL, name="Ana P.")
    conn.duplicado = OTRA
    _con_permisos(conn, "manage_customers")
    r = await _confirmar(app)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["cliente_id"] == str(OTRA)
    assert "cliente_nombre" not in r.json()["detail"]
    assert "Ana P." not in r.text


async def test_sin_gestionar_clientes_es_403_y_no_marca():
    app, conn = _app()
    _con_permisos(conn, "view_bookings", "approve_bookings")
    r = await _confirmar(app)
    assert r.status_code == 403, r.text
    assert not _marcas(conn)


async def test_una_ficha_de_otro_negocio_es_igual_que_una_inexistente():
    app, conn = _app(tenant_id=uuid.uuid4())
    for cliente in (FICHA, uuid.uuid4()):
        r = await _confirmar(app, cliente=cliente)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "cliente_no_encontrado")
    assert not _marcas(conn)


async def test_una_ficha_anonimizada_no_se_confirma():
    app, conn = _app(phone=None, name=None, deleted_at="2026-01-01T00:00:00+00:00")
    r = await _confirmar(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "cliente_anonimizado")
    assert not _marcas(conn)


@pytest.mark.parametrize("cuerpo", [{}, {"telefono": ""}, {"telefono": "1" * 65}, {"telefono": 5}])
async def test_el_cuerpo_invalido_es_422(cuerpo):
    app, conn = _app()
    r = await http(app).post(f"/clientes/{FICHA}/telefono/confirmar", json=cuerpo, headers=_h(escribe=True))
    assert r.status_code == 422, r.text
    assert not _marcas(conn)
