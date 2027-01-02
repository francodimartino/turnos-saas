"""Los turnos de quien ya no atiende en Hoy, y quién los ve; y lo que Hoy no ofrece recordar."""

import uuid

import pytest

from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_agenda import armar, hora
from dashboard_backend.tests.soporte_hoy import ConnHoy
from dashboard_backend.tests.test_hoy_unitario import _tarea, _tipos, _ver
from dashboard_backend.turnos_sin_resolver import SQL_SIN_RESOLVER


def _conn_con_pendientes():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 18))
    conn.sin_resolver = [
        {"id": uuid.uuid4(), "name": "Juanita", "cantidad": 2, "primero_at": hora(15)},
        {"id": uuid.uuid4(), "name": "Caro", "cantidad": 1, "primero_at": hora(16)},
    ]
    return conn


@pytest.mark.parametrize(
    "permisos, owner, la_ve",
    [
        (("view_bookings", "approve_bookings"), False, True),
        ((), True, True),
        (("view_bookings",), False, False),
    ],
    ids=["ve_y_gestiona", "owner", "solo_ve"],
)
async def test_la_tarea_es_solo_para_quien_ve_y_gestiona_turnos(permisos, owner, la_ve):
    conn = _conn_con_pendientes()
    app, headers = armar(conn, permisos=permisos, owner=owner)

    r = await http(app).get("/hoy", headers=headers)

    assert r.status_code == 200, r.text
    assert ("sin_atencion" in [t["tipo"] for t in r.json()["tareas"]]) is la_ve
    assert (SQL_SIN_RESOLVER in conn.sentencias()) is la_ve
    assert ("Juanita" in r.text) is la_ve


async def test_va_primera_suma_a_todas_las_personas_y_no_ocupa_lugar_entre_las_tres():
    conn = _conn_con_pendientes()
    profesional = conn.profesional("Beto", (9, 18))
    conn.turno(profesional, hora(16), hora(17), recordatorios=1)
    conn.en_espera()
    conn.por_aprobar = {"turnos_nuevos": 1, "cambios": 0, "vence_at": hora(20)}

    cuerpo = await _ver(conn, resuelve_turnos=True)

    assert _tipos(cuerpo) == ["sin_atencion", "aprobar", "hueco", "confirmar"]
    tarea = _tarea(cuerpo, "sin_atencion")
    assert (tarea["cantidad"], tarea["primero_at"]) == (3, hora(15))
    assert [p["name"] for p in tarea["profesionales"]] == ["Juanita", "Caro"]


async def test_sin_turnos_pendientes_no_hay_tarea():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 18))

    assert _tipos(await _ver(conn, resuelve_turnos=True)) == []


async def test_no_se_recuerda_a_quien_no_tiene_quien_lo_atienda_ni_pidio_otro_horario():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(12), hora(13), nombre="Sin quién", recordatorios=1, atiende=False)
    pidio = conn.turno(ana, hora(13), hora(14), nombre="Pidió cambio", recordatorios=1)
    pidio["propuesto_inicio"], pidio["propuesto_fin"] = hora(16), hora(17)
    conn.turno(ana, hora(14), hora(15), nombre="Falta", recordatorios=1)

    tarea = _tarea(await _ver(conn), "confirmar")

    assert [d["customer_name"] for d in tarea["destinatarios"]] == ["Falta"]
