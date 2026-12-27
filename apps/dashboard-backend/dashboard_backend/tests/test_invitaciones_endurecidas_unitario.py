"""Invitaciones del panel: contraseña inicial con la política del backend, topes por actor y por negocio, y una
respuesta que no revela si un email ya tiene cuenta. Supabase Auth y la Auth Admin API son simulados."""

import asyncio
import secrets
import uuid

import pytest
from platform_auth import ErrorInvitacion

from dashboard_backend import staff
from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, sesion_json, token
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, app_staff

ORIGEN_H = {"Origin": ORIGEN}
TENANT = uuid.uuid4()
YO = uuid.uuid4()
BUENA = "Aa1!" + secrets.token_urlsafe(12)


# --- aceptar la invitación: la contraseña pasa por la política antes de gastar el enlace --------------------------


@pytest.mark.parametrize(
    "password",
    [
        "corta1A!",
        "todo-en-minusculas-123!",
        "SIN-MINUSCULAS-123!",
        "SinNumeros-ni-nada!",
        "SinSimbolos1234Abc",
        "á" * 40,
    ],
)
async def test_aceptar_con_una_contrasena_que_no_cumple_la_politica_es_422_y_no_gasta_la_invitacion(password):
    app, sb, _ = app_de_prueba()
    r = await http(app).post(
        "/auth/invitacion/aceptar", json={"token_hash": "enlace", "password": password}, headers=ORIGEN_H
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert sb.llamadas == []  # ni siquiera se llamó a /verify: el enlace sigue sirviendo
    assert "set-cookie" not in r.headers
    assert password not in r.text


async def test_aceptar_con_contrasena_valida_sigue_funcionando():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO)})
    r = await http(app).post(
        "/auth/invitacion/aceptar", json={"token_hash": "enlace", "password": BUENA}, headers=ORIGEN_H
    )
    assert r.status_code == 200, r.text


async def test_aceptar_si_supabase_rechaza_la_contrasena_es_error_de_dominio_sin_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    r = await http(app).post(
        "/auth/invitacion/aceptar", json={"token_hash": "enlace", "password": BUENA}, headers=ORIGEN_H
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert "set-cookie" not in r.headers


# --- invitar: topes y respuesta neutra ----------------------------------------------------------------------------


def _h(*, user=YO):
    return {
        "Cookie": "dash_acceso=" + token(user_id=user, tenant_id=TENANT, is_owner=True, aal="aal2"),
        "Origin": ORIGEN,
    }


def _cuerpo(i=0):
    return {"email": f"nuevo{i}@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []}


def _como_owner(conn):
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}


async def test_un_email_que_ya_tiene_cuenta_responde_igual_que_uno_en_otro_negocio():
    """GoTrue rechaza (no reintentable) tanto una cuenta confirmada como otra condición: se ve el mismo 409 neutro
    que cuando la invitación choca con otro negocio."""
    rechazada = AuthAdminSimulado(error=ErrorInvitacion("email_exists", reintentable=False))
    app, conn = app_staff(cliente_admin=rechazada)
    _como_owner(conn)
    r1 = await http(app).post("/staff/invitaciones", json=_cuerpo(), headers=_h())

    app2, conn2 = app_staff(cliente_admin=AuthAdminSimulado())
    _como_owner(conn2)
    conn2.alta_ajena = True  # el alta choca con la cuenta de otro negocio (`on conflict` sin fila propia)
    r2 = await http(app2).post("/staff/invitaciones", json=_cuerpo(), headers=_h())

    assert r1.status_code == r2.status_code == 409
    assert r1.json() == r2.json()
    assert r1.json()["detail"]["codigo"] == "staff_ya_existe"
    assert "ejemplo.invalid" not in r1.text


async def test_un_fallo_reintentable_sigue_siendo_503():
    app, conn = app_staff(cliente_admin=AuthAdminSimulado(error=ErrorInvitacion("red", reintentable=True)))
    _como_owner(conn)
    r = await http(app).post("/staff/invitaciones", json=_cuerpo(), headers=_h())
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "invitacion_no_enviada"


async def test_el_tope_por_actor_corta_las_invitaciones_seguidas_sin_llamar_a_la_api():
    admin = AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin)
    _como_owner(conn)
    estados = []
    for i in range(staff.INVITACIONES_POR_ACTOR_Y_HORA + 3):
        r = await http(app).post("/staff/invitaciones", json=_cuerpo(i), headers=_h())
        estados.append(r.status_code)
    assert estados[: staff.INVITACIONES_POR_ACTOR_Y_HORA] == [201] * staff.INVITACIONES_POR_ACTOR_Y_HORA
    assert estados[staff.INVITACIONES_POR_ACTOR_Y_HORA :] == [429] * 3
    assert len(admin.emails) == staff.INVITACIONES_POR_ACTOR_Y_HORA
    assert r.json()["detail"]["codigo"] == "demasiadas_invitaciones"
    assert int(r.headers["retry-after"]) >= 1


async def test_el_tope_por_negocio_vale_aunque_cambie_quien_invita():
    admin = AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin)
    _como_owner(conn)
    limite = staff.INVITACIONES_POR_NEGOCIO_Y_HORA
    estados = []
    for i in range(limite + 2):
        quien = uuid.uuid4()  # cada pedido, otro owner del mismo negocio: el tope por actor no se agota
        r = await http(app).post("/staff/invitaciones", json=_cuerpo(i), headers=_h(user=quien))
        estados.append(r.status_code)
    assert estados == [201] * limite + [429] * 2
    assert len(admin.emails) == limite


async def test_un_negocio_no_gasta_el_cupo_de_otro():
    app, conn = app_staff(cliente_admin=AuthAdminSimulado())
    _como_owner(conn)
    for i in range(staff.INVITACIONES_POR_ACTOR_Y_HORA):
        assert (await http(app).post("/staff/invitaciones", json=_cuerpo(i), headers=_h())).status_code == 201
    otro_actor = uuid.uuid4()
    r = await http(app).post("/staff/invitaciones", json=_cuerpo(99), headers=_h(user=otro_actor))
    assert r.status_code == 201


async def test_un_pedido_invalido_tambien_cuenta_pero_nunca_es_500():
    app, conn = app_staff(cliente_admin=AuthAdminSimulado())
    _como_owner(conn)
    for _ in range(staff.INVITACIONES_POR_ACTOR_Y_HORA + 2):
        r = await http(app).post(
            "/staff/invitaciones", json={"email": "sin-arroba", "nombre": "Ana", "permission_keys": []}, headers=_h()
        )
        assert r.status_code in (422, 429)


async def test_pedidos_en_paralelo_no_superan_el_tope():
    admin = AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin)
    _como_owner(conn)
    cliente = http(app)
    respuestas = await asyncio.gather(
        *(cliente.post("/staff/invitaciones", json=_cuerpo(i), headers=_h()) for i in range(40))
    )
    exitosas = [r for r in respuestas if r.status_code == 201]
    assert len(exitosas) == staff.INVITACIONES_POR_ACTOR_Y_HORA == len(admin.emails)
    assert all(r.status_code in (201, 429) for r in respuestas)
