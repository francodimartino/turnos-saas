"""Las acciones de escalada (hacer owner, cambiar permisos, desactivar a un owner, invitar, anonimizar un cliente) piden
un código TOTP reciente: un `aal2` de hace horas, como el de un panel que quedó abierto, no alcanza."""

import uuid

import pytest

from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, SupabaseSimulado, http, sesion_json, token
from dashboard_backend.tests.soporte_clientes import ConnClientes, app_clientes
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, ConnStaff, app_staff

TENANT = uuid.uuid4()
YO = uuid.uuid4()
HORAS = 3 * 3600
CLIENTE = uuid.uuid4()


def _headers(*, owner=True, aal="aal2", totp_hace=None):
    return {
        "Origin": ORIGEN,
        "Cookie": "__Host-dash_acceso="
        + token(user_id=YO, tenant_id=TENANT, is_owner=owner, aal=aal, totp_hace=totp_hace),
    }


def _staff(*, objetivo_owner=False):
    conn = ConnStaff()
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    objetivo = conn.agregar(is_owner=objetivo_owner, permisos=["view_bookings"])
    return conn, objetivo


def _pedido(accion, objetivo):
    return {
        "permisos": ("PUT", f"/staff/{objetivo}/permisos", {"permission_keys": ["view_bookings", "manage_customers"]}),
        "hacer_owner": ("PUT", f"/staff/{objetivo}/owner", {"is_owner": True}),
        "desactivar_owner": ("POST", f"/staff/{objetivo}/desactivar", None),
        "invitar": (
            "POST",
            "/staff/invitaciones",
            {"email": "a@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []},
        ),
    }[accion]


ACCIONES = ["permisos", "hacer_owner", "desactivar_owner", "invitar"]


@pytest.mark.parametrize("accion", ACCIONES)
@pytest.mark.parametrize("totp_hace", [None, HORAS])
async def test_sin_totp_reciente_la_escalada_responde_403_y_no_escribe_nada(accion, totp_hace):
    conn, objetivo = _staff(objetivo_owner=accion == "desactivar_owner")
    admin = AuthAdminSimulado()
    app, _ = app_staff(pool=_pool(conn), cliente_admin=admin)
    metodo, ruta, cuerpo = _pedido(accion, objetivo)
    r = await http(app).request(metodo, ruta, json=cuerpo, headers=_headers(totp_hace=totp_hace))
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert conn.sentencias_de_escritura() == []
    assert admin.emails == []


@pytest.mark.parametrize("accion", ACCIONES)
async def test_con_totp_reciente_la_escalada_se_ejecuta(accion):
    conn, objetivo = _staff(objetivo_owner=accion == "desactivar_owner")
    app, _ = app_staff(pool=_pool(conn), cliente_admin=AuthAdminSimulado())
    metodo, ruta, cuerpo = _pedido(accion, objetivo)
    r = await http(app).request(metodo, ruta, json=cuerpo, headers=_headers(totp_hace=10))
    assert r.status_code < 300, r.text


async def test_la_sesion_vieja_de_la_duena_en_una_pc_compartida_no_alcanza_para_hacerse_owner_ni_bajar_a_otro_owner():
    # El ataque real: la dueña dejó el panel abierto (aal2 de hace horas) y otra persona lo usa. Sin el código reciente,
    # el 403 es de reautenticación (no de permisos): la sesión SÍ es de un owner vivo, así que antes del cambio habría
    # tenido éxito.
    conn, objetivo = _staff(objetivo_owner=True)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    app, _ = app_staff(pool=_pool(conn))
    for metodo, ruta, cuerpo in (_pedido("hacer_owner", objetivo), _pedido("desactivar_owner", objetivo)):
        r = await http(app).request(metodo, ruta, json=cuerpo, headers=_headers(owner=True, totp_hace=HORAS))
        assert r.status_code == 403, r.text
        assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert conn.sentencias_de_escritura() == []
    assert conn.staff[objetivo]["is_active"] is True


async def test_el_empleado_con_manage_staff_no_se_hace_owner_ni_baja_a_la_duena():
    conn, objetivo = _staff(objetivo_owner=True)
    conn.estado_staff = {"is_owner": False, "is_active": True, "tiene": True}
    conn.permisos_staff = ["manage_staff"]
    app, _ = app_staff(pool=_pool(conn))
    for metodo, ruta, cuerpo in (_pedido("hacer_owner", YO), _pedido("desactivar_owner", objetivo)):
        r = await http(app).request(metodo, ruta, json=cuerpo, headers=_headers(owner=False, totp_hace=HORAS))
        assert r.status_code == 403, r.text
    assert conn.sentencias_de_escritura() == []


async def test_desactivar_o_reactivar_a_alguien_que_no_es_owner_no_pide_totp_reciente():
    conn, objetivo = _staff(objetivo_owner=False)
    app, _ = app_staff(pool=_pool(conn))
    r = await http(app).post(f"/staff/{objetivo}/desactivar", headers=_headers(totp_hace=HORAS))
    assert r.status_code == 200, r.text


async def test_anonimizar_sin_totp_reciente_responde_403_y_el_cliente_queda_intacto():
    conn = ConnClientes()
    conn.clientes[CLIENTE] = conn._fila(id=CLIENTE, tenant_id=TENANT, phone="+5491155500102", name="Cai")
    pool = PoolFalso()
    pool.conn = conn
    app, _, _ = app_clientes(pool=pool)
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", headers=_headers(totp_hace=HORAS))
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert pool.adquisiciones == 0
    assert conn.clientes[CLIENTE]["name"] == "Cai"


async def test_anonimizar_con_totp_reciente_se_ejecuta():
    conn = ConnClientes()
    conn.clientes[CLIENTE] = conn._fila(id=CLIENTE, tenant_id=TENANT, phone="+5491155500102", name="Cai")
    pool = PoolFalso()
    pool.conn = conn
    app, _, _ = app_clientes(pool=pool)
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", headers=_headers(totp_hace=5))
    assert r.status_code == 200, r.text


def _pool(conn):
    pool = PoolFalso()
    pool.conn = conn
    return pool


# --- Anonimizar sin segundo factor: contraseña actual -------------------------------------------------------------

CLAVE = "Aa1!" + "clave-de-prueba-larga"


def _staff_aal1_que_anonimiza(*, clave=CLAVE):
    conn = ConnClientes()
    conn.clientes[CLIENTE] = conn._fila(id=CLIENTE, tenant_id=TENANT, phone="+5491155500102", name="Cai")
    pool = PoolFalso()
    pool.conn = conn
    sb = SupabaseSimulado()
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(YO), "email": "ana@ejemplo.test"})
    sb.responder("POST", "/auth/v1/logout", 204)
    if clave == CLAVE:
        sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    else:
        sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    app, _, _ = app_clientes(pool=pool, supabase=sb)
    return app, conn, sb


def _cab_staff():
    return _headers(owner=False, aal="aal1", totp_hace=None)


async def test_el_staff_sin_segundo_factor_no_anonimiza_sin_su_contrasena():
    app, conn, sb = _staff_aal1_que_anonimiza()
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", headers=_cab_staff())
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert conn.clientes[CLIENTE]["name"] == "Cai"
    assert sb.llamadas == []


async def test_el_staff_sin_segundo_factor_anonimiza_con_su_contrasena_actual():
    app, conn, sb = _staff_aal1_que_anonimiza()
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", json={"contrasena_actual": CLAVE}, headers=_cab_staff())
    assert r.status_code == 200, r.text
    assert CLAVE not in r.text
    assert any(c.url.path == "/auth/v1/token" for c in sb.llamadas)


async def test_el_staff_sin_segundo_factor_con_contrasena_incorrecta_recibe_400_y_no_se_anonimiza():
    app, conn, _ = _staff_aal1_que_anonimiza(clave="otra")
    r = await http(app).post(
        f"/clientes/{CLIENTE}/anonimizar", json={"contrasena_actual": "incorrecta"}, headers=_cab_staff()
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"]["codigo"] == "contrasena_actual_incorrecta"
    assert conn.clientes[CLIENTE]["name"] == "Cai"


async def test_sin_el_permiso_de_anonimizar_la_contrasena_ni_se_consulta():
    app, conn, sb = _staff_aal1_que_anonimiza()
    conn.estado_staff["tiene"] = False
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", json={"contrasena_actual": CLAVE}, headers=_cab_staff())
    assert r.status_code == 403, r.text
    assert sb.llamadas == []
    assert conn.clientes[CLIENTE]["name"] == "Cai"


async def test_el_staff_aal1_con_factor_verificado_no_anonimiza_ni_con_la_contrasena_correcta():
    # Login sin completar el código (ex owner degradado a staff): la sesión es aal1 pero SÍ tiene segundo factor.
    app, conn, sb = _staff_aal1_que_anonimiza()
    sb.responder(
        "GET",
        "/auth/v1/user",
        200,
        {
            "id": str(YO),
            "email": "ana@ejemplo.test",
            "factors": [{"id": "factor-1", "factor_type": "totp", "status": "verified"}],
        },
    )
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", json={"contrasena_actual": CLAVE}, headers=_cab_staff())
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert conn.clientes[CLIENTE]["name"] == "Cai"
    assert not any(c.url.path == "/auth/v1/token" for c in sb.llamadas)


async def test_un_factor_sin_verificar_no_cuenta_como_segundo_factor():
    app, conn, sb = _staff_aal1_que_anonimiza()
    sb.responder(
        "GET",
        "/auth/v1/user",
        200,
        {
            "id": str(YO),
            "email": "ana@ejemplo.test",
            "factors": [{"id": "factor-1", "factor_type": "totp", "status": "unverified"}],
        },
    )
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", json={"contrasena_actual": CLAVE}, headers=_cab_staff())
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("falla", ["red", 500, 401])
async def test_si_falla_la_consulta_de_factores_se_rechaza_sin_anonimizar(falla):
    app, conn, sb = _staff_aal1_que_anonimiza()
    if falla == "red":
        sb.fallar_red("GET", "/auth/v1/user")
    else:
        sb.responder("GET", "/auth/v1/user", falla, {"error": "x"})
    r = await http(app).post(f"/clientes/{CLIENTE}/anonimizar", json={"contrasena_actual": CLAVE}, headers=_cab_staff())
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert conn.clientes[CLIENTE]["name"] == "Cai"
    assert not any(c.url.path == "/auth/v1/token" for c in sb.llamadas)
