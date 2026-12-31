"""Anular el enlace privado de un turno: `POST /turnos/{id}/enlace/anular` y `enlace_en_uso` en el detalle.

La base (que el enlace anulado deje de servir en la web y el aislamiento entre negocios) se prueba contra Postgres
real en `tests/integracion/test_enlace_y_telefono_integracion.py`.
"""

import uuid

import pytest
from turnos_dominio import enlace_turno

from dashboard_backend import turnos as t
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_turnos import app_turnos, fila_turno
from dashboard_backend.tests.test_turnos_unitario import STAFF, TENANT, _con_permisos, _h, _permisos_consultados

ACCION = "booking_link_revoked"


def _app(enlaces=1):
    app, conn, _, _ = app_turnos()
    fila = fila_turno(TENANT, status="confirmed")
    conn.turnos[fila["id"]] = fila
    if enlaces:
        conn.enlaces[fila["id"]] = enlaces
    return app, conn, fila["id"]


async def _anular(app, turno_id, **kw):
    return await http(app).post(f"/turnos/{turno_id}/enlace/anular", headers=_h(**kw))


async def test_anular_revoca_los_enlaces_del_turno_y_audita_solo_ids():
    app, conn, turno_id = _app(enlaces=2)
    r = await _anular(app, turno_id)
    assert r.status_code == 200, r.text
    assert r.json() == {"enlace_en_uso": False}
    assert conn.ejecuciones(enlace_turno.SQL_REVOCAR) == [(TENANT, turno_id)]
    assert [(a[0], a[1], a[2], a[3]) for a in conn.auditoria] == [(ACCION, "bookings", turno_id, None)]
    # El turno se toma antes de revocar: el mismo orden que emitir un enlace (ficha, turno y enlace).
    orden = conn.sentencias()
    assert orden.index(t.SQL_TURNO) < orden.index(enlace_turno.SQL_REVOCAR) < orden.index("COMMIT")


async def test_la_segunda_vez_responde_igual_y_no_vuelve_a_auditar():
    app, conn, turno_id = _app()
    assert (await _anular(app, turno_id)).status_code == 200
    r = await _anular(app, turno_id)
    assert (r.status_code, r.json()) == (200, {"enlace_en_uso": False})
    assert [a[0] for a in conn.auditoria] == [ACCION]


async def test_un_turno_de_otro_negocio_es_igual_que_uno_inexistente():
    app, conn, _ = _app()
    ajeno = fila_turno(uuid.uuid4())
    conn.turnos[ajeno["id"]] = ajeno
    for turno_id in (ajeno["id"], uuid.uuid4()):
        r = await _anular(app, turno_id)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "turno_no_encontrado")
    assert not conn.ejecuciones(enlace_turno.SQL_REVOCAR)
    assert not conn.auditoria


@pytest.mark.parametrize("permisos", [(), ("view_bookings",), ("approve_bookings",)])
async def test_sin_ver_y_gestionar_turnos_no_anula(permisos):
    app, conn, turno_id = _app()
    _con_permisos(conn, *permisos)
    r = await _anular(app, turno_id)
    assert r.status_code == 403, r.text
    assert not conn.ejecuciones(enlace_turno.SQL_REVOCAR)
    assert not conn.auditoria


async def test_el_staff_con_los_dos_permisos_anula():
    app, conn, turno_id = _app()
    _con_permisos(conn, "view_bookings", "approve_bookings")
    assert (await _anular(app, turno_id, user=STAFF)).status_code == 200
    assert sorted(_permisos_consultados(conn)) == ["approve_bookings", "view_bookings"]


async def test_sin_sesion_no_anula():
    app, conn, turno_id = _app()
    r = await http(app).post(f"/turnos/{turno_id}/enlace/anular")
    assert r.status_code in (401, 403)
    assert not conn.ejecuciones(enlace_turno.SQL_REVOCAR)


@pytest.mark.parametrize("enlaces", [0, 1])
async def test_el_detalle_dice_si_hay_un_enlace_en_uso_y_nada_mas(enlaces):
    app, conn, turno_id = _app(enlaces)
    conn.detalle = conn.turnos[turno_id]
    r = await http(app).get(f"/turnos/{turno_id}", headers=_h(escribe=False))
    assert r.status_code == 200, r.text
    assert r.json()["enlace_en_uso"] is bool(enlaces)
    assert not [k for k in r.json() if "token" in k]
    assert conn.ejecuciones(t.SQL_ENLACE_EN_USO) == [(TENANT, turno_id)]


def test_en_uso_es_sin_revocar_sin_vencer_y_de_un_turno_vivo_que_no_empezo():
    sql = " ".join(t.SQL_ENLACE_EN_USO.split())
    for condicion in (
        "e.tenant_id = $1",
        "e.revocado_at is null",
        "e.vence_at > now()",
        "b.status in ('pending', 'confirmed')",
        "lower(b.time_range) > now()",
    ):
        assert condicion in sql
    assert "token" not in sql
