"""Rechazar un turno con el motivo del negocio, sin base real.

La base: `supabase/tests/turnos_120_rechazo_de_turno.sql` y los tests de integración."""

import json
import uuid

import pytest

from dashboard_backend import turnos as t
from dashboard_backend.tests.soporte import ORIGEN, http, token
from dashboard_backend.tests.soporte_turnos import ConnTurnos, app_turnos, fila_turno

TENANT = uuid.uuid4()
MOTIVO = "Ese día <no> atendemos & avisamos"


def _h():
    return {"Cookie": "__Host-dash_acceso=" + token(user_id=uuid.uuid4(), tenant_id=TENANT), "Origin": ORIGEN}


def _turno(conn: ConnTurnos, **cambios):
    fila = fila_turno(TENANT, **cambios)
    conn.turnos[fila["id"]] = fila
    return fila


async def _rechazar(app, fila, **kwargs):
    return await http(app).post(f"/turnos/{fila['id']}/rechazar", headers=_h(), **kwargs)


@pytest.mark.parametrize("cuerpo", [None, {}, {"motivo": None}, {"motivo": "   "}])
async def test_sin_motivo_rechaza_como_siempre(cuerpo):
    app, conn, _, bot = app_turnos()
    fila = _turno(conn)
    r = await _rechazar(app, fila, **({} if cuerpo is None else {"json": cuerpo}))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert conn.ejecuciones(t.SQL_MARCAR_RECHAZADO) == [(TENANT, fila["id"])]
    assert not conn.ejecuciones(t.SQL_GUARDAR_MOTIVO)
    assert json.loads(conn.auditoria[0][3]) == {"de": "pending", "a": "cancelled"}
    assert "Motivo" not in bot.mensajes[0]["text"]


async def test_el_motivo_se_guarda_recortado_y_va_en_el_aviso():
    app, conn, _, bot = app_turnos()
    fila = _turno(conn)
    r = await _rechazar(app, fila, json={"motivo": f"  {MOTIVO}  "})
    assert r.status_code == 200, r.text
    assert conn.ejecuciones(t.SQL_GUARDAR_MOTIVO) == [(TENANT, fila["id"], MOTIVO)]
    assert bot.mensajes[0]["text"].endswith(f"Motivo del negocio: {MOTIVO}")
    assert "parse_mode" not in bot.mensajes[0]  # texto plano: nada del motivo se interpreta


async def test_el_audit_log_dice_que_hubo_motivo_pero_no_cual():
    app, conn, _, _ = app_turnos()
    fila = _turno(conn)
    await _rechazar(app, fila, json={"motivo": MOTIVO})
    assert conn.auditoria[0][0] == "booking_rejected"
    assert json.loads(conn.auditoria[0][3]) == {"de": "pending", "a": "cancelled", "con_motivo": True}
    assert all(MOTIVO not in str(a) for a in conn.auditoria)
    encolados = [args for sql, args in conn.ejecutado if "enqueue_notification" in sql]
    assert encolados and MOTIVO not in str(encolados)


async def test_el_motivo_admite_hasta_200_caracteres():
    app, conn, _, _ = app_turnos()
    assert (await _rechazar(app, _turno(conn), json={"motivo": "x" * 200})).status_code == 200


@pytest.mark.parametrize("motivo", ["x" * 201, "uno\ndos", "nulo\x00", "borrar\x7f"])
async def test_un_motivo_invalido_es_422_y_no_rechaza(motivo):
    app, conn, _, bot = app_turnos()
    fila = _turno(conn)
    r = await _rechazar(app, fila, json={"motivo": motivo})
    assert r.status_code == 422, r.text
    assert fila["status"] == "pending" and not conn.auditoria and not bot.mensajes


async def test_de_una_ficha_anonimizada_no_se_guarda_el_motivo():
    app, conn, _, _ = app_turnos()
    fila = _turno(conn, customer_deleted_at="2030-01-01", customer_name=None, customer_phone=None)
    r = await _rechazar(app, fila, json={"motivo": MOTIVO})
    assert r.status_code == 200, r.text
    assert not conn.ejecuciones(t.SQL_GUARDAR_MOTIVO)
    assert "con_motivo" not in json.loads(conn.auditoria[0][3])


async def test_cancelar_no_marca_rechazado_ni_toma_el_motivo():
    app, conn, _, _ = app_turnos()
    fila = _turno(conn)
    r = await http(app).post(f"/turnos/{fila['id']}/cancelar", headers=_h(), json={"motivo": MOTIVO})
    assert r.status_code == 200
    assert not conn.ejecuciones(t.SQL_MARCAR_RECHAZADO) and not conn.ejecuciones(t.SQL_GUARDAR_MOTIVO)
