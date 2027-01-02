"""Confirmar un teléfono: `POST /clientes/{id}/telefono/confirmar` y `telefono_sin_comprobar` en la ficha.

La marca la escribe la función `confirmar_telefono_cliente` de la base (probada con pgTAP y contra Postgres real).
"""

import json
import logging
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
COMPROBACION = "customer_phone_checked"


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


def _comprobacion(resultado, ficha=FICHA):
    return [(COMPROBACION, "end_customers", ficha, json.dumps({"resultado": resultado}))]


def _quedo_confirmado(conn):
    """La transacción que escribió la auditoría terminó en COMMIT y no en ROLLBACK."""
    despues = conn.sentencias()[max(i for i, s in enumerate(conn.sentencias()) if "write_audit_log" in s) :]
    return "COMMIT" in despues and "ROLLBACK" not in despues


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


async def test_confirmar_uno_ya_confirmado_no_escribe_la_marca_y_deja_la_comprobacion():
    app, conn = _app(confiable=True)
    r = await _confirmar(app)
    assert (r.status_code, r.json()["telefono_sin_comprobar"]) == (200, False)
    assert not _marcas(conn)
    assert _auditadas(conn) == _comprobacion("ya_comprobado")
    assert _quedo_confirmado(conn)


@pytest.mark.parametrize("actual", ["+5491155500999", None])
async def test_si_el_numero_no_es_el_de_la_ficha_no_se_confirma_y_el_intento_queda(actual):
    app, conn = _app(phone=actual)
    r = await _confirmar(app)
    assert r.status_code == 409, r.text
    assert r.json() == {
        "detail": {
            "codigo": "telefono_cambiado",
            "mensaje": "El teléfono de esta ficha cambió. Revisalo antes de confirmarlo.",
        }
    }
    assert not _marcas(conn)
    assert _auditadas(conn) == _comprobacion("no_coincide")
    assert _quedo_confirmado(conn)


async def test_si_cambia_entre_la_lectura_y_la_marca_no_se_confirma():
    app, conn = _app()
    conn.al_confirmar = lambda fila: fila.update(phone="+5491155500999")
    r = await _confirmar(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "telefono_cambiado")
    assert _auditadas(conn) == _comprobacion("no_coincide")
    assert _quedo_confirmado(conn)


async def test_si_otra_persona_lo_confirmo_en_el_medio_responde_bien_sin_anotar_otra_marca():
    app, conn = _app()
    conn.al_confirmar = lambda fila: fila.update(telefono_confiable=True)
    r = await _confirmar(app)
    assert (r.status_code, r.json()["telefono_sin_comprobar"]) == (200, False)
    assert _auditadas(conn) == _comprobacion("ya_comprobado")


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
    assert _auditadas(conn) == _comprobacion("en_otra_ficha")
    assert _quedo_confirmado(conn)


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
    assert _auditadas(conn) == _comprobacion("en_otra_ficha")


async def test_sin_gestionar_clientes_es_403_y_no_marca():
    app, conn = _app()
    _con_permisos(conn, "view_bookings", "approve_bookings")
    r = await _confirmar(app)
    assert r.status_code == 403, r.text
    assert not _marcas(conn)
    assert not conn.auditoria


async def test_una_ficha_de_otro_negocio_es_igual_que_una_inexistente():
    app, conn = _app(tenant_id=uuid.uuid4())
    for cliente in (FICHA, uuid.uuid4()):
        r = await _confirmar(app, cliente=cliente)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "cliente_no_encontrado")
    assert not _marcas(conn)
    assert not conn.auditoria


async def test_una_ficha_anonimizada_no_se_confirma():
    app, conn = _app(phone=None, name=None, deleted_at="2026-01-01T00:00:00+00:00")
    r = await _confirmar(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "cliente_anonimizado")
    assert not _marcas(conn)
    assert _auditadas(conn) == _comprobacion("ficha_anonimizada")
    assert _quedo_confirmado(conn)


def _caso(caso):
    """La app preparada para cada resultado de una comprobación y el número que se escribe."""
    if caso == "no_coincide":
        return (*_app(), "+5491155500888")
    if caso == "en_otra_ficha":
        app, conn = _app()
        conn.clientes[OTRA] = conn._fila(id=OTRA, tenant_id=TENANT, phone=TEL, name="Ana P.")
        conn.duplicado = OTRA
        return app, conn, TEL
    return (*_app(confiable=caso == "ya_comprobado"), TEL)


CASOS = ["no_coincide", "marcado", "ya_comprobado", "en_otra_ficha"]


@pytest.mark.parametrize("caso", CASOS)
async def test_el_numero_escrito_no_queda_en_la_auditoria_ni_en_los_registros(caso, caplog):
    app, conn, escrito = _caso(caso)
    with caplog.at_level(logging.DEBUG):
        await _confirmar(app, telefono=escrito)
    assert len(conn.auditoria) == 1
    for digitos in (escrito[1:], escrito[-6:]):
        assert digitos not in str(conn.auditoria)
        assert digitos not in "".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


@pytest.mark.parametrize("caso", CASOS)
async def test_si_no_se_puede_registrar_no_se_dice_el_resultado(caso):
    app, conn, escrito = _caso(caso)
    anterior = conn.fetchval

    async def sin_auditoria(sql, *args):
        if "write_audit_log" in sql:
            raise OSError("sin base")
        return await anterior(sql, *args)

    conn.fetchval = sin_auditoria
    r = await _confirmar(app, telefono=escrito)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "servicio_no_disponible")
    assert "ROLLBACK" in conn.sentencias() and "COMMIT" not in conn.sentencias()


@pytest.mark.parametrize("caso", CASOS)
async def test_si_no_se_puede_guardar_el_registro_no_se_dice_el_resultado(caso):
    app, conn, escrito = _caso(caso)
    anterior = conn.execute

    async def sin_commit(sql, *args):
        if sql == "COMMIT":
            raise OSError("sin base")
        return await anterior(sql, *args)

    conn.execute = sin_commit
    r = await _confirmar(app, telefono=escrito)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "resultado_incierto")


@pytest.mark.parametrize("cuerpo", [{}, {"telefono": ""}, {"telefono": "1" * 65}, {"telefono": 5}])
async def test_el_cuerpo_invalido_es_422(cuerpo):
    app, conn = _app()
    r = await http(app).post(f"/clientes/{FICHA}/telefono/confirmar", json=cuerpo, headers=_h(escribe=True))
    assert r.status_code == 422, r.text
    assert not _marcas(conn)
