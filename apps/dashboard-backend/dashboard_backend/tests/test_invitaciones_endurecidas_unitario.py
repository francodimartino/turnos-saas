"""Invitaciones del panel: contraseña inicial con la política del backend y topes por actor y por negocio. Supabase Auth
y la Auth Admin API son simulados. El alta de una cuenta que ya existe está en
`test_invitaciones_cuenta_existente_unitario`."""

import asyncio
import secrets
import uuid

import pytest
from platform_auth import ErrorInvitacion

from dashboard_backend import staff
from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, sesion_json, token
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, CorreoSimulado, app_staff, auth_admin_http

ORIGEN_H = {"Origin": ORIGEN}
TENANT = uuid.uuid4()
YO = uuid.uuid4()


def _datos(enlace: str, contrasena: str) -> dict[str, str]:
    """El cuerpo de `POST /auth/invitacion/aceptar`."""
    return dict(zip(("token_hash", "password"), (enlace, contrasena), strict=True))


BUENA = "Aa1!" + secrets.token_urlsafe(12)


# --- aceptar la invitación: la contraseña pasa por la política antes de gastar el enlace --------------------------


@pytest.mark.parametrize(
    "password",
    [
        "corta1A!",
        "123456789012",
        "passwordpassword",
        "qwertyuiopasdfghjkl",
        "Password-Password-1",
        "á" * 40,
    ],
)
async def test_aceptar_con_una_contrasena_que_no_cumple_la_politica_es_422_y_no_gasta_la_invitacion(password):
    app, sb, _ = app_de_prueba()
    r = await http(app).post("/auth/invitacion/aceptar", json=_datos("enlace", password), headers=ORIGEN_H)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert sb.llamadas == []  # ni siquiera se llamó a /verify: el enlace sigue sirviendo
    assert "set-cookie" not in r.headers
    assert password not in r.text


async def test_aceptar_con_contrasena_valida_sigue_funcionando():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO)})
    r = await http(app).post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 200, r.text


async def test_si_supabase_rechaza_la_contrasena_la_sesion_canjeada_queda_para_reintentar():
    """El enlace se gasta al canjearlo: si definir la contraseña falla, la persona reintenta sin otro enlace."""
    app, sb, _ = app_de_prueba()
    cliente = http(app)
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    galletas = r.headers.get_list("set-cookie")
    assert len(galletas) == 1 and galletas[0].startswith("__Host-dash_invitacion=") and "HttpOnly" in galletas[0]
    assert "Path=/;" in galletas[0] and "Secure" in galletas[0] and "domain" not in galletas[0].lower()
    assert "__Host-dash_acceso" not in r.headers["set-cookie"]

    # Segundo intento: otra contraseña, con la cookie; no se vuelve a canjear el enlace.
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO)})
    verificaciones = len([x for x in sb.llamadas if x.url.path.endswith("/verify")])
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA + "x"), headers=ORIGEN_H)
    assert r.status_code == 200, r.text
    assert len([x for x in sb.llamadas if x.url.path.endswith("/verify")]) == verificaciones
    nombres = [g.split("=", 1)[0] for g in r.headers.get_list("set-cookie")]
    assert "__Host-dash_acceso" in nombres and "__Host-dash_refresco" in nombres


@pytest.mark.parametrize("estado", [500, 503])
async def test_si_supabase_cae_al_definir_la_contrasena_tambien_se_puede_reintentar(estado):
    app, sb, _ = app_de_prueba()
    cliente = http(app)
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", estado, {})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    assert r.headers["set-cookie"].startswith("__Host-dash_invitacion=")
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO)})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 200


async def test_un_429_de_supabase_al_definir_la_contrasena_conserva_la_sesion_canjeada_y_el_reintento_funciona():
    """Un tope transitorio de Supabase no puede gastar la invitación: ni en el primer intento ni en el reintento."""
    app, sb, _ = app_de_prueba()
    cliente = http(app)
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 429, {})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert r.headers["set-cookie"].startswith("__Host-dash_invitacion=") and "Max-Age=0" not in r.headers["set-cookie"]
    verificaciones = len([x for x in sb.llamadas if x.url.path.endswith("/verify")])
    assert verificaciones == 1

    # El reintento con la cookie vuelve a recibir 429: la cookie se conserva y no se llama a /verify.
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 429
    assert r.headers["set-cookie"].startswith("__Host-dash_invitacion=") and "Max-Age=0" not in r.headers["set-cookie"]
    assert len([x for x in sb.llamadas if x.url.path.endswith("/verify")]) == verificaciones

    # Pasado el tope, el siguiente intento entra sin volver a canjear el enlace.
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO)})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace", BUENA), headers=ORIGEN_H)
    assert r.status_code == 200, r.text
    assert len([x for x in sb.llamadas if x.url.path.endswith("/verify")]) == verificaciones


@pytest.mark.parametrize("galleta", ["", "basura", "a.b", "eyJhIjoieCJ9." + "0" * 64, "x" * 3000])
async def test_una_cookie_de_invitacion_falsificada_no_sirve_y_sigue_el_canje_normal(galleta):
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO)})
    r = await http(app).post(
        "/auth/invitacion/aceptar",
        json=_datos("enlace", BUENA),
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_invitacion={galleta}"},
    )
    assert r.status_code == 200
    assert any(x.url.path.endswith("/verify") for x in sb.llamadas)


async def test_si_la_sesion_guardada_ya_no_vale_se_borra_la_cookie():
    app, sb, _ = app_de_prueba()
    cliente = http(app)
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=YO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    await cliente.post("/auth/invitacion/aceptar", json=_datos("e", BUENA), headers=ORIGEN_H)
    sb.responder("PUT", "/auth/v1/user", 401, {})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("e", BUENA), headers=ORIGEN_H)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "invitacion_invalida"
    assert '__Host-dash_invitacion=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]


# --- invitar: topes y errores ------------------------------------------------------------------------------------


def _h(*, user=YO):
    return {
        "Cookie": "__Host-dash_acceso=" + token(user_id=user, tenant_id=TENANT, is_owner=True, aal="aal2", totp_hace=0),
        "Origin": ORIGEN,
    }


def _cuerpo(i=0):
    return {"email": f"nuevo{i}@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []}


def _como_owner(conn):
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}


def _cuenta_existente():
    return ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)


async def _invitar_a(admin, *, conn_ajustes=None, correo=None):
    app, conn = app_staff(cliente_admin=admin, cliente_email=correo)
    _como_owner(conn)
    if conn_ajustes:
        conn_ajustes(conn)
    return await http(app).post("/staff/invitaciones", json=_cuerpo(), headers=_h())


def _forma(r):
    """Todo lo que ve el dueño de la respuesta salvo el id (que no es de nadie en las que no crean nada)."""
    cuerpo = r.json()
    uuid.UUID(cuerpo["tenant_user_id"])
    return r.status_code, sorted(cuerpo), cuerpo["creado"], r.headers["content-type"]


@pytest.mark.parametrize("estado", [401, 403, 422])
async def test_los_demas_rechazos_definitivos_siguen_siendo_error_de_infraestructura(estado):
    """Una service key mal puesta o un email que Supabase no acepta no se disfrazan de invitación exitosa."""
    app, conn = app_staff(cliente_admin=auth_admin_http(uuid.uuid4(), estado=estado), cliente_email=CorreoSimulado())
    _como_owner(conn)
    r = await http(app).post("/staff/invitaciones", json=_cuerpo(), headers=_h())
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "invitacion_rechazada"
    assert r.json()["detail"]["reintentable"] is False


async def test_un_staff_sin_privilegios_no_gasta_el_cupo_del_negocio():
    admin = AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin)
    conn.estado_staff = {"is_owner": False, "is_active": True, "tiene": True}
    sin_privilegios = {
        "Cookie": "__Host-dash_acceso=" + token(user_id=uuid.uuid4(), tenant_id=TENANT, is_owner=False, aal="aal1"),
        "Origin": ORIGEN,
    }
    for i in range(staff.INVITACIONES_POR_NEGOCIO_Y_HORA + 5):
        r = await http(app).post("/staff/invitaciones", json=_cuerpo(i), headers=sin_privilegios)
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "no_es_owner"
    assert admin.emails == []
    _como_owner(conn)
    r = await http(app).post("/staff/invitaciones", json=_cuerpo(99), headers=_h())
    assert r.status_code == 201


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


async def test_un_cuerpo_que_la_validacion_de_forma_rechaza_no_consume_cupo():
    admin = AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin)
    _como_owner(conn)
    for _ in range(staff.INVITACIONES_POR_ACTOR_Y_HORA + 5):
        r = await http(app).post("/staff/invitaciones", json={"email": "a" * 300}, headers=_h())
        assert r.status_code == 422
    r = await http(app).post("/staff/invitaciones", json=_cuerpo(), headers=_h())
    assert r.status_code == 201


# --- la cookie de la invitación pendiente está atada a su enlace --------------------------------------------------


async def test_la_cookie_de_una_invitacion_no_vale_para_el_enlace_de_otra_persona():
    """A falla y deja su sesión guardada; B abre su enlace en el mismo navegador: la contraseña de B va a la cuenta de
    B, nunca a la de A."""
    app, sb, _ = app_de_prueba()
    cliente = http(app)
    cuenta_a, cuenta_b = uuid.uuid4(), uuid.uuid4()
    acceso_a = token(user_id=cuenta_a, tenant_id=TENANT)
    acceso_b = token(user_id=cuenta_b, tenant_id=TENANT)
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=acceso_a))
    sb.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace-de-a", BUENA), headers=ORIGEN_H)
    assert r.headers["set-cookie"].startswith("__Host-dash_invitacion=")

    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=acceso_b))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(cuenta_b)})
    contrasena_de_b = BUENA + "b"
    r = await cliente.post("/auth/invitacion/aceptar", json=_datos("enlace-de-b", contrasena_de_b), headers=ORIGEN_H)
    assert r.status_code == 200, r.text
    puts = [x for x in sb.llamadas if x.method == "PUT"]
    assert puts[-1].headers["authorization"] == f"Bearer {acceso_b}"
    assert acceso_a not in puts[-1].headers["authorization"]
    verificaciones = [x for x in sb.llamadas if x.url.path.endswith("/verify")]
    assert len(verificaciones) == 2  # el enlace de B sí se canjeó: la cookie de A se ignoró


# --- el tope diario, con el reloj inyectado -------------------------------------------------------------------------


class _Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


async def test_el_tope_diario_por_negocio_corta_aunque_cada_hora_tenga_lugar():
    reloj = _Reloj()
    admin = AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin)
    _como_owner(conn)
    app.state.limites_invitacion = staff.LimitesInvitacion(reloj=reloj)
    estados = []
    for i in range(staff.INVITACIONES_POR_NEGOCIO_Y_DIA + 1):
        if i and i % staff.INVITACIONES_POR_NEGOCIO_Y_HORA == 0:
            reloj.t += staff.VENTANA_HORA_SEG + 1  # la ventana de la hora se vació; la del día no
        r = await http(app).post("/staff/invitaciones", json=_cuerpo(i), headers=_h(user=uuid.uuid4()))
        estados.append(r.status_code)
    assert estados == [201] * staff.INVITACIONES_POR_NEGOCIO_Y_DIA + [429]
    assert len(admin.emails) == staff.INVITACIONES_POR_NEGOCIO_Y_DIA
    assert int(r.headers["retry-after"]) > staff.VENTANA_HORA_SEG  # espera lo que falta del día, no de la hora

    reloj.t += staff.VENTANA_DIA_SEG
    r = await http(app).post("/staff/invitaciones", json=_cuerpo(500), headers=_h(user=uuid.uuid4()))
    assert r.status_code == 201
