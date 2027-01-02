"""Ingreso, sesión y auditoría de una cuenta que pertenece a varios negocios."""

import json
import secrets
import uuid

import pytest
from turnos_observabilidad.testing import capturar_eventos

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, sesion_json, token

USUARIO, NEGOCIO_A, NEGOCIO_B, AJENO = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
INVITACION = uuid.uuid4()
FACTOR = str(uuid.uuid4())
EMAIL = "ana@ejemplo.test"
CLAVE_USUARIO = "Aa1!" + secrets.token_urlsafe(12)
ORIGEN_H = {"Origin": ORIGEN}


def _app(negocios=(NEGOCIO_A, NEGOCIO_B)):
    app, sb, pool = app_de_prueba()
    pool.conn.negocios = list(negocios)
    return app, sb, pool


def _acceso(**claims):
    return token(**{"user_id": USUARIO, "tiene_negocio": True, **claims})


def _bearer(acceso, negocio=None):
    cabeceras = {**ORIGEN_H, "Authorization": f"Bearer {acceso}"}
    if negocio:
        cabeceras["X-Negocio-Id"] = str(negocio)
    return cabeceras


def _cookie(acceso, negocio=None):
    cabeceras = {**ORIGEN_H, "Cookie": f"__Host-dash_acceso={acceso}"}
    if negocio:
        cabeceras["X-Negocio-Id"] = str(negocio)
    return cabeceras


def _negocios_auditados(pool):
    """El negocio del contexto en el momento de cada fila de audit_log."""
    contexto, filas = None, []
    for sql, args in pool.conn.ejecutado:
        if "set_config('app.current_tenant_id'" in sql:
            contexto = str(args[0])
        elif "write_audit_log" in sql:
            filas.append((contexto, args[0]))
    return filas


async def _pedir(app, metodo, ruta, **kwargs):
    async with http(app, completar_negocio=False) as c:
        return await c.request(metodo, ruta, **kwargs)


async def _login(app, sb, acceso, *, cabeceras=None, factores=(), **cuerpo):
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=acceso, factores=factores))
    return await _pedir(
        app,
        "POST",
        "/auth/login",
        json={"email": EMAIL, "password": CLAVE_USUARIO, **cuerpo},
        headers={**ORIGEN_H, **(cabeceras or {})},
    )


# --- login --------------------------------------------------------------------------------------------------------


async def test_con_varios_negocios_el_login_entra_sin_elegir_y_no_escribe_en_ningun_audit_log():
    app, sb, pool = _app()
    with capturar_eventos() as eventos:
        r = await _login(app, sb, _acceso())
    assert r.status_code == 200 and r.json()["siguiente_paso"] == "listo"
    assert _negocios_auditados(pool) == []
    [evento] = eventos.de("login_ok")
    assert evento["tenant_id"] is None
    assert EMAIL not in json.dumps(evento)


async def test_con_negocio_elegido_el_login_se_audita_solo_en_ese():
    app, sb, pool = _app()
    r = await _login(app, sb, _acceso(), cabeceras={"X-Negocio-Id": str(NEGOCIO_B)})
    assert r.status_code == 200
    assert _negocios_auditados(pool) == [(str(NEGOCIO_B), "auth_login_succeeded")]


@pytest.mark.parametrize("cabecera", [str(AJENO), "no-es-un-uuid"])
async def test_un_negocio_que_no_es_de_la_cuenta_no_recibe_auditoria(cabecera):
    app, sb, pool = _app()
    r = await _login(app, sb, _acceso(), cabeceras={"X-Negocio-Id": cabecera})
    assert r.status_code == 200
    assert _negocios_auditados(pool) == []


async def test_sin_negocio_ni_invitacion_el_login_es_403_sin_cookies():
    app, sb, _ = _app(negocios=())
    r = await _login(app, sb, _acceso(tiene_negocio=False))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "sin_acceso_dashboard"
    assert r.headers.get_list("set-cookie") == []


async def test_con_una_invitacion_que_no_es_suya_el_login_es_403_sin_cookies():
    app, sb, pool = _app(negocios=())
    r = await _login(app, sb, _acceso(tiene_negocio=False), tenant_user_id=str(uuid.uuid4()))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "sin_acceso_dashboard"
    assert r.headers.get_list("set-cookie") == []
    assert _negocios_auditados(pool) == []


async def test_con_la_invitacion_pendiente_entra_y_tras_aceptarla_llega_al_panel():
    app, sb, pool = _app(negocios=())
    pool.conn.invitaciones_pendientes = {INVITACION}
    r = await _login(app, sb, _acceso(tiene_negocio=False), tenant_user_id=str(INVITACION))
    assert r.status_code == 200 and r.json()["siguiente_paso"] == "listo"
    assert "__Host-dash_acceso" in "".join(r.headers.get_list("set-cookie"))
    assert _negocios_auditados(pool) == []  # todavía no entró a ningún negocio

    # Aceptada la invitación, el token renovado ya dice que tiene negocio.
    pool.conn.invitaciones_pendientes = set()
    pool.conn.negocios = [NEGOCIO_A]
    r = await _pedir(app, "GET", "/auth/sesion", headers=_bearer(_acceso()))
    assert r.status_code == 200 and r.json()["tenant_id"] == str(NEGOCIO_A)


async def test_la_comprobacion_de_la_invitacion_no_la_acepta():
    """Entrar con una invitación pendiente solo la lee: aceptar es un paso aparte de la persona."""
    app, sb, pool = _app(negocios=())
    pool.conn.invitaciones_pendientes = {INVITACION}
    await _login(app, sb, _acceso(tiene_negocio=False), tenant_user_id=str(INVITACION))
    assert not [s for s in pool.conn.sentencias() if "aceptar_pertenencia" in s]


async def test_con_invitacion_pendiente_y_factor_verifica_el_segundo_factor():
    app, sb, pool = _app(negocios=())
    pool.conn.invitaciones_pendientes = {INVITACION}
    aal1 = _acceso(tiene_negocio=False, has_mfa=True)
    r = await _login(
        app,
        sb,
        aal1,
        factores=[{"id": FACTOR, "factor_type": "totp", "status": "verified"}],
        tenant_user_id=str(INVITACION),
    )
    assert r.json()["siguiente_paso"] == "verificar_mfa"
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    aal2 = _acceso(tiene_negocio=False, has_mfa=True, aal="aal2")
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=aal2))
    r = await _pedir(
        app, "POST", "/auth/mfa/verificar", json={"factor_id": FACTOR, "codigo": "123456"}, headers=_cookie(aal1)
    )
    assert r.status_code == 200
    assert _negocios_auditados(pool) == []


async def test_sin_negocio_ni_factor_el_segundo_factor_es_401():
    app, _, _ = _app(negocios=())
    r = await _pedir(app, "POST", "/auth/mfa/enrolar", headers=_cookie(_acceso(tiene_negocio=False)))
    assert r.status_code == 401


async def test_la_cuenta_sin_negocio_puede_saber_quien_es_y_un_anonimo_no():
    app, *_ = _app()
    r = await _pedir(app, "GET", "/auth/cuenta", headers=_bearer(_acceso(tiene_negocio=False)))
    assert (r.status_code, r.json()) == (200, {"user_id": str(USUARIO)})
    assert (await _pedir(app, "GET", "/auth/cuenta", headers=ORIGEN_H)).status_code == 401


# --- /auth/sesion y /auth/mfa/* sin elegir negocio ----------------------------------------------------------------


async def test_sesion_sin_header_y_con_varios_negocios_devuelve_la_identidad_sin_negocio():
    app, _, _ = _app()
    r = await _pedir(app, "GET", "/auth/sesion", headers=_bearer(_acceso()))
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["user_id"] == str(USUARIO)
    assert cuerpo["tenant_id"] is None and cuerpo["is_owner"] is None and cuerpo["permisos"] == []


async def test_mfa_enrolar_y_verificar_funcionan_sin_elegir_negocio():
    app, sb, pool = _app()
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(USUARIO), "factors": []})
    sb.responder(
        "POST",
        "/auth/v1/factors",
        200,
        {"id": FACTOR, "type": "totp", "totp": {"qr_code": "<svg/>", "secret": "S", "uri": "otpauth://x"}},
    )
    aal1 = _acceso(is_owner=True)
    r = await _pedir(app, "POST", "/auth/mfa/enrolar", headers=_cookie(aal1))
    assert r.status_code == 200
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=_acceso(aal="aal2")))
    with capturar_eventos() as eventos:
        r = await _pedir(
            app, "POST", "/auth/mfa/verificar", json={"factor_id": FACTOR, "codigo": "123456"}, headers=_cookie(aal1)
        )
    assert r.status_code == 200
    assert _negocios_auditados(pool) == []
    assert [e["tenant_id"] for e in eventos.de("login_ok")] == [None]


# --- refresco y logout --------------------------------------------------------------------------------------------


async def _refrescar_y_salir(app, sb, negocio=None):
    acceso = _acceso()
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=acceso, refresh="refresco-nuevo"))
    cabeceras = {**ORIGEN_H, "Cookie": "__Host-dash_refresco=refresco-viejo"}
    if negocio:
        cabeceras["X-Negocio-Id"] = str(negocio)
    r = await _pedir(app, "POST", "/auth/refrescar", headers=cabeceras)
    assert r.status_code == 200
    sb.responder("POST", "/auth/v1/logout", 204)
    r = await _pedir(app, "POST", "/auth/logout", headers=_cookie(acceso, negocio))
    assert r.status_code == 204


async def test_refresco_y_logout_sin_negocio_dejan_solo_eventos_de_seguridad():
    app, sb, pool = _app()
    with capturar_eventos() as eventos:
        await _refrescar_y_salir(app, sb)
    assert _negocios_auditados(pool) == []
    for tipo in ("sesion_refrescada", "sesion_cerrada"):
        [evento] = eventos.de(tipo)
        assert evento["tenant_id"] is None and evento["actor_id"]
        assert EMAIL not in json.dumps(evento) and "127.0.0.1" not in json.dumps(evento)


async def test_refresco_y_logout_con_negocio_elegido_se_auditan_solo_en_ese():
    app, sb, pool = _app()
    await _refrescar_y_salir(app, sb, NEGOCIO_B)
    assert _negocios_auditados(pool) == [
        (str(NEGOCIO_B), "auth_session_refreshed"),
        (str(NEGOCIO_B), "auth_logged_out"),
    ]


async def test_operar_en_b_no_deja_ninguna_fila_en_el_audit_log_de_a():
    app, sb, pool = _app()
    acceso = _acceso()
    await _login(app, sb, acceso)
    r = await _pedir(app, "POST", f"/auth/negocios/{NEGOCIO_B}/entrar", headers=_bearer(acceso))
    assert r.status_code == 200
    await _login(app, sb, acceso, cabeceras={"X-Negocio-Id": str(NEGOCIO_B)})
    await _refrescar_y_salir(app, sb, NEGOCIO_B)
    assert {negocio for negocio, _ in _negocios_auditados(pool)} == {str(NEGOCIO_B)}


# --- lista de negocios y entrada ----------------------------------------------------------------------------------


async def test_la_lista_trae_los_negocios_de_la_cuenta_sin_header():
    app, _, pool = _app()
    r = await _pedir(app, "GET", "/auth/negocios", headers=_bearer(_acceso(), AJENO))
    assert r.status_code == 200
    assert r.json() == {
        "negocios": [
            {"id": str(n), "nombre": pool.conn.nombre_negocio, "is_owner": False} for n in (NEGOCIO_A, NEGOCIO_B)
        ]
    }


async def test_la_lista_exige_el_segundo_factor_a_quien_lo_debe():
    app, _, _ = _app()
    r = await _pedir(app, "GET", "/auth/negocios", headers=_bearer(_acceso(is_owner=True)))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida"


async def test_entrar_valida_en_vivo_audita_en_ese_negocio_y_devuelve_el_contexto():
    app, _, pool = _app()
    pool.conn.permisos_staff = ["view_bookings"]
    r = await _pedir(app, "POST", f"/auth/negocios/{NEGOCIO_B}/entrar", headers=_bearer(_acceso(), NEGOCIO_A))
    assert r.status_code == 200
    assert r.json() == {"tenant_id": str(NEGOCIO_B), "is_owner": False, "permisos": ["view_bookings"]}
    assert _negocios_auditados(pool) == [(str(NEGOCIO_B), "auth_negocio_seleccionado")]


async def test_entrar_a_un_negocio_ajeno_es_403_y_no_audita():
    app, _, pool = _app()
    pool.conn.estado_tenant = None
    r = await _pedir(app, "POST", f"/auth/negocios/{AJENO}/entrar", headers=_bearer(_acceso()))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "negocio_no_disponible"
    assert _negocios_auditados(pool) == []


async def test_aal1_de_quien_debe_tener_aal2_no_entra_y_con_aal2_entra_a_todos():
    app, _, pool = _app()
    ruta = f"/auth/negocios/{NEGOCIO_A}/entrar"
    r = await _pedir(app, "POST", ruta, headers=_bearer(_acceso(is_owner=True)))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida"
    assert r.headers.get_list("set-cookie") == []  # no cierra la sesión
    assert _negocios_auditados(pool) == []
    aal2 = _acceso(is_owner=True, aal="aal2")
    for negocio in (NEGOCIO_A, NEGOCIO_B):
        r = await _pedir(app, "POST", f"/auth/negocios/{negocio}/entrar", headers=_bearer(aal2))
        assert r.status_code == 200


async def test_el_owner_en_vivo_tambien_exige_aal2_al_entrar():
    app, _, pool = _app()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    r = await _pedir(app, "POST", f"/auth/negocios/{NEGOCIO_A}/entrar", headers=_bearer(_acceso()))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida"


# --- las invitaciones pendientes, sin el enlace del email ----------------------------------------------------------


async def test_con_invitaciones_pendientes_entra_aunque_no_traiga_ningun_enlace():
    app, sb, pool = _app(negocios=())
    pool.conn.invitaciones_pendientes = {INVITACION}
    r = await _login(app, sb, _acceso(tiene_negocio=False))
    assert r.status_code == 200 and "__Host-dash_acceso" in "".join(r.headers.get_list("set-cookie"))

    r = await _pedir(app, "GET", "/auth/invitaciones", headers=_cookie(_acceso(tiene_negocio=False)))
    assert r.status_code == 200
    assert r.json() == {"invitaciones": [{"id": str(INVITACION), "nombre": pool.conn.nombre_negocio}]}
    r = await _pedir(app, "POST", f"/auth/invitaciones/{INVITACION}/aceptar", headers=_cookie(_acceso()))
    assert r.status_code == 200


async def test_las_invitaciones_pendientes_piden_sesion():
    app, _, _ = _app()
    r = await _pedir(app, "GET", "/auth/invitaciones", headers=ORIGEN_H)
    assert r.status_code == 401


@pytest.mark.parametrize(("pendientes", "estado"), [({INVITACION}, 200), (set(), 403)])
async def test_elegir_contrasena_con_el_enlace_deja_entrar_si_quedan_invitaciones_por_aceptar(pendientes, estado):
    # La cuenta con invitaciones de varios negocios confirma sin que se acepte ninguna.
    app, sb, pool = _app(negocios=())
    pool.conn.invitaciones_pendientes = pendientes
    acceso = _acceso(tiene_negocio=False)
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=acceso))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(USUARIO)})
    r = await _pedir(
        app, "POST", "/auth/invitacion/aceptar", json={"token_hash": "x", "password": CLAVE_USUARIO}, headers=ORIGEN_H
    )
    assert r.status_code == estado, r.text


async def test_las_invitaciones_son_de_la_cuenta_del_token_aunque_el_pedido_diga_otra():
    app, _, pool = _app()
    ruta = f"/auth/invitaciones?user_id={AJENO}&auth_user_id={AJENO}"
    r = await _pedir(app, "GET", ruta, headers={**_bearer(_acceso()), "X-User-Id": str(AJENO)})
    assert r.status_code == 200
    actores = [a for s, a in pool.conn.ejecutado if "app.current_actor_id" in s]
    assert actores and all(str(USUARIO) in map(str, a) and str(AJENO) not in map(str, a) for a in actores)


async def test_si_la_base_falla_despues_de_gastar_el_enlace_igual_entra(monkeypatch):
    async def _sin_base(*_):
        raise OSError("sin base")

    monkeypatch.setattr("dashboard_backend.rutas_auth.tiene_invitacion", _sin_base)
    app, sb, _ = _app(negocios=())
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=_acceso(tiene_negocio=False)))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(USUARIO)})
    r = await _pedir(
        app, "POST", "/auth/invitacion/aceptar", json={"token_hash": "x", "password": CLAVE_USUARIO}, headers=ORIGEN_H
    )
    assert r.status_code == 200, r.text
    assert "__Host-dash_acceso" in "".join(r.headers.get_list("set-cookie"))
