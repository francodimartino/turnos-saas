"""Una pertenencia sin aceptar (`aceptada_at` null) no tiene efectos: no puede ser owner, no recibe avisos ni cuenta
como destinataria, y el asunto de su invitación va saneado (ARCHITECTURE.md §2.9 y §2.12)."""

import uuid

import pytest

from dashboard_backend import avisos_negocio as a
from dashboard_backend import correos_cuenta, staff
from dashboard_backend.tests.soporte import ORIGEN, http, token
from dashboard_backend.tests.soporte_avisos import app_avisos
from dashboard_backend.tests.soporte_staff import CorreoSimulado, app_staff

TENANT = uuid.uuid4()
YO = uuid.uuid4()


def _h():
    jwt = token(user_id=YO, tenant_id=TENANT, is_owner=True, aal="aal2", totp_hace=0)
    return {"Cookie": "__Host-dash_acceso=" + jwt, "Origin": ORIGEN}


def _plano(sql: str) -> str:
    return " ".join(sql.split())


# --- owner ----------------------------------------------------------------------------------------------------


async def test_no_se_le_da_owner_a_una_pertenencia_sin_aceptar():
    app, conn = app_staff()
    destino = conn.agregar(pendiente=True)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    r = await http(app).put(f"/staff/{destino}/owner", json={"is_owner": True}, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "invitacion_pendiente", r.text
    assert conn.staff[destino]["is_owner"] is False
    assert conn.sentencias_de_escritura() == [] and conn.auditoria == []


def test_el_objetivo_de_un_cambio_dice_si_la_invitacion_esta_pendiente():
    assert "(aceptada_at is null) as invitacion_pendiente" in _plano(staff.SQL_OBJETIVO)


# --- avisos del negocio ---------------------------------------------------------------------------------------


def _escenario():
    app, conn = app_avisos()
    ids = {
        "owner": conn.agregar(TENANT, is_owner=True),
        "pendiente": conn.agregar(TENANT, permisos=("approve_bookings",), pendiente=True),
    }
    return app, conn, ids


async def test_la_pantalla_de_avisos_no_muestra_a_las_pendientes():
    app, conn, ids = _escenario()
    r = await http(app).get("/local/avisos", headers=_h())
    assert r.status_code == 200, r.text
    assert [f["id"] for f in r.json()["staff"]] == [str(ids["owner"])]
    assert "u.aceptada_at is not null" in _plano(a.SQL_LISTAR)


async def test_no_se_configuran_los_avisos_de_una_pendiente():
    app, conn, ids = _escenario()
    cambio = {"staff_id": str(ids["pendiente"]), "recibe_avisos": True, "canal_email": True}
    r = await http(app).put("/local/avisos", json={"cambios": [cambio]}, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "invitacion_pendiente", r.text
    assert conn.config == {} and conn.auditoria == []
    assert "(aceptada_at is null) as invitacion_pendiente" in _plano(a.SQL_BLOQUEAR_STAFF)


async def test_una_pendiente_no_sirve_como_unica_destinataria():
    app, conn, ids = _escenario()
    cambio = {"staff_id": str(ids["owner"]), "recibe_avisos": False, "canal_email": False}
    r = await http(app).put("/local/avisos", json={"cambios": [cambio]}, headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "sin_destinatario_de_avisos", r.text
    assert conn.config == {}


# --- asunto de la invitación ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("negocio", "esperado"),
    [
        ("Peluquería\r\nBcc: x@ejemplo.invalid", "Peluquería Bcc: x@ejemplo.invalid"),
        ("Sol\u202e\u200b  Norte\x00", "Sol Norte"),
        ("N" * 80, "N" * 59 + "…"),
        ("\u200b\u200b", "un negocio"),
        (None, "un negocio"),
    ],
)
async def test_el_nombre_del_negocio_va_saneado_en_la_invitacion(negocio, esperado):
    correo = CorreoSimulado()
    await correos_cuenta.enviar_invitacion_al_equipo(
        correo, "persona@ejemplo.invalid", negocio, "https://panel.ejemplo.test/invitaciones/1", uuid.uuid4()
    )
    (enviado,) = correo.enviados
    assert enviado["asunto"] == f"Te invitaron a sumarte al equipo de {esperado}"
    assert esperado in enviado["texto"]
