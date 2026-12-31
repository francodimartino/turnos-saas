"""Reactivar a alguien del equipo: vuelve como invitación pendiente y se le avisa como en una invitación nueva. Sin red
ni base (que la pertenencia quede pendiente lo hace la base: pgTAP e integración)."""

import uuid

from platform_auth import ErrorInvitacion

from dashboard_backend import staff
from dashboard_backend.tests.soporte import ORIGEN, http, token
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, CorreoSimulado, app_staff

TENANT, YO, CUENTA = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
EMAIL = "ana@ejemplo.invalid"
NEGOCIO = "Peluquería Sol"
CONFIRMADA = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)


def _h(*, owner=True):
    aal = "aal2" if owner else "aal1"
    cookie = token(user_id=YO, tenant_id=TENANT, is_owner=owner, aal=aal, totp_hace=0)
    return {"Cookie": "__Host-dash_acceso=" + cookie, "Origin": ORIGEN}


def _escenario(*, error=None, owner=True, activo=False, cliente=True):
    admin = AuthAdminSimulado(CUENTA, error=error)
    admin.emails_de_cuentas[CUENTA] = EMAIL
    correo = CorreoSimulado()
    app, conn = app_staff(cliente_admin=admin if cliente else None, cliente_email=correo)
    conn.estado_staff = {"is_owner": owner, "is_active": True, "tiene": True}
    conn.nombre_negocio = NEGOCIO
    destino = conn.agregar(is_active=activo)
    conn.staff[destino].update(auth_user_id=CUENTA, display_name="Ana de acá")
    return app, conn, admin, correo, destino


async def _reactivar(app, destino, **kw):
    return await http(app).post(f"/staff/{destino}/reactivar", headers=_h(**kw))


async def test_con_la_cuenta_sin_confirmar_reenvia_la_invitacion_de_auth():
    app, conn, admin, correo, destino = _escenario()
    r = await _reactivar(app, destino)
    assert r.status_code == 200, r.text
    assert (admin.emails, admin.nombres) == ([EMAIL], ["Ana de acá"])
    assert correo.enviados == []
    assert EMAIL not in r.text


async def test_con_la_cuenta_confirmada_manda_el_enlace_para_aceptar():
    app, conn, admin, correo, destino = _escenario(error=CONFIRMADA, owner=False)
    r = await _reactivar(app, destino, owner=False)
    assert r.status_code == 200, r.text
    [mail] = correo.enviados
    assert mail["destino"] == EMAIL and NEGOCIO in mail["asunto"]
    assert f"{ORIGEN}/invitaciones/{destino}" in mail["texto"]


async def test_quien_ya_estaba_activo_no_recibe_nada_ni_gasta_cupo(monkeypatch):
    monkeypatch.setattr(staff, "INVITACIONES_POR_ACTOR_Y_HORA", 1)
    app, conn, admin, correo, destino = _escenario(activo=True)
    app.state.limites_invitacion = staff.LimitesInvitacion()
    for _ in range(3):
        assert (await _reactivar(app, destino)).status_code == 200
    assert admin.emails == [] and correo.enviados == []


async def test_reactivar_consume_los_topes_de_invitaciones(monkeypatch):
    monkeypatch.setattr(staff, "INVITACIONES_POR_ACTOR_Y_HORA", 1)
    app, conn, admin, correo, destino = _escenario()
    app.state.limites_invitacion = staff.LimitesInvitacion()
    otro = conn.agregar(is_active=False, permisos=("view_bookings",))
    assert (await _reactivar(app, destino)).status_code == 200
    r = await _reactivar(app, otro)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiadas_invitaciones"
    assert int(r.headers["Retry-After"]) >= 1
    assert conn.staff[otro]["is_active"] is False and len(admin.emails) == 1


async def test_sin_email_de_la_cuenta_o_sin_auth_admin_reactiva_igual_y_no_envia():
    app, conn, admin, correo, destino = _escenario()
    admin.emails_de_cuentas.clear()
    assert (await _reactivar(app, destino)).status_code == 200
    assert admin.emails == [] and correo.enviados == []

    app, conn, admin, correo, destino = _escenario(cliente=False)
    assert (await _reactivar(app, destino)).status_code == 200
    assert conn.staff[destino]["is_active"] is True and correo.enviados == []


async def test_un_fallo_de_la_api_no_cambia_la_respuesta():
    app, conn, admin, correo, destino = _escenario(error=ErrorInvitacion("caída", reintentable=True))
    r = await _reactivar(app, destino)
    assert r.status_code == 200, r.text
    assert admin.emails == [EMAIL] and correo.enviados == []
