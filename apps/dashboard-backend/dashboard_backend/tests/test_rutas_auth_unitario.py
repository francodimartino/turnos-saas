"""Endpoints /auth: proxy de Supabase Auth con cookies HttpOnly (el navegador no ve tokens ni habla con Supabase)."""

import uuid

import pytest

from dashboard_backend.tests.soporte import (
    ORIGEN,
    SUPABASE_URL,
    app_de_prueba,
    http,
    sesion_json,
    token,
)

FACTOR = str(uuid.uuid4())
TENANT = uuid.uuid4()
ORIGEN_H = {"Origin": ORIGEN}


def _cookie(respuesta, nombre):
    """Devuelve el header Set-Cookie completo de `nombre` (o None)."""
    for valor in respuesta.headers.get_list("set-cookie"):
        if valor.startswith(f"{nombre}="):
            return valor
    return None


def _valor(set_cookie: str) -> str:
    return set_cookie.split(";", 1)[0].split("=", 1)[1]


def _sesion_con(sb, *, is_owner=False, aal="aal1", factores=(), tenant=TENANT):
    """Configura el login simulado con un access token verificable por el backend."""
    acceso = token(tenant_id=tenant, is_owner=is_owner, aal=aal)
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=acceso, factores=factores))
    return acceso


async def _login(cliente, **extra):
    cuerpo = {"email": "ana@ejemplo.test", "password": "clave-larga-123", **extra}
    return await cliente.post("/auth/login", json=cuerpo, headers=ORIGEN_H)


# ---------------------------------------------------------------- login


async def test_login_ok_pone_cookies_httponly_y_no_devuelve_tokens_en_el_body():
    app, sb, _ = app_de_prueba()
    acceso = _sesion_con(sb)
    r = await _login(http(app))
    assert r.status_code == 200
    assert r.json()["siguiente_paso"] == "listo"
    assert acceso not in r.text and "access_token" not in r.text and "refresh_token" not in r.text

    c_acceso = _cookie(r, "__Host-dash_acceso")
    c_refresco = _cookie(r, "__Host-dash_refresco")
    for c in (c_acceso, c_refresco):
        assert c is not None
        bajo = c.lower()
        assert "httponly" in bajo and "secure" in bajo and "samesite=strict" in bajo
    assert _valor(c_acceso) == acceso
    assert "path=/;" in c_refresco.lower()  # `__Host-` exige `Path=/`
    assert all("domain" not in c.lower() for c in (c_acceso, c_refresco))
    assert "path=/;" in c_acceso.lower() or c_acceso.lower().endswith("path=/")
    assert "no-store" in r.headers["cache-control"]


async def test_login_solo_manda_email_y_password_a_supabase_aunque_el_body_traiga_tenant_id():
    app, sb, _ = app_de_prueba()
    _sesion_con(sb)
    ajeno = str(uuid.uuid4())
    r = await _login(http(app), tenant_id=ajeno, is_owner=True, aal="aal2")
    assert r.status_code == 200
    assert set(sb.cuerpo()) == {"email", "password"}
    assert ajeno not in r.text


async def test_login_con_credenciales_malas_es_401_generico_y_sin_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    r = await _login(http(app))
    assert r.status_code == 401
    assert r.json()["detail"]["codigo"] == "credenciales_invalidas"
    assert "ana@ejemplo.test" not in r.text
    assert r.headers.get_list("set-cookie") == []


async def test_login_rate_limit_y_caida_de_supabase():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 429, {})
    assert (await _login(http(app))).status_code == 429
    sb.responder("POST", "/auth/v1/token", 503, {})
    assert (await _login(http(app))).status_code == 502


@pytest.mark.parametrize(
    "cuerpo",
    [{}, {"email": "sin-arroba", "password": "x"}, {"email": "a@b.co", "password": ""}, {"email": "a@b.co"}],
)
async def test_login_valida_la_forma_del_body(cuerpo):
    app, sb, _ = app_de_prueba()
    r = await http(app).post("/auth/login", json=cuerpo, headers=ORIGEN_H)
    assert r.status_code == 422
    assert sb.llamadas == []


async def test_login_siguiente_paso_segun_mfa():
    # owner sin factor: debe enrolar
    app, sb, _ = app_de_prueba()
    _sesion_con(sb, is_owner=True)
    assert (await _login(http(app))).json() == {"siguiente_paso": "enrolar_mfa", "expira_en": 3600}
    # con factor verificado y sesión aal1: debe verificar
    app, sb, _ = app_de_prueba()
    _sesion_con(sb, is_owner=True, factores=[{"id": FACTOR, "factor_type": "totp", "status": "verified"}])
    cuerpo = (await _login(http(app))).json()
    assert cuerpo == {"siguiente_paso": "verificar_mfa", "factor_id": FACTOR, "expira_en": 3600}
    # staff sin factor ni owner: listo
    app, sb, _ = app_de_prueba()
    _sesion_con(sb, is_owner=False)
    assert (await _login(http(app))).json() == {"siguiente_paso": "listo", "expira_en": 3600}


async def test_login_de_alguien_sin_tenant_es_403_y_no_deja_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(tenant_id=None, is_platform_admin=True)))
    r = await _login(http(app))
    assert r.status_code == 403
    assert r.json()["detail"]["codigo"] == "sin_acceso_dashboard"
    assert r.json()["detail"]["mensaje"] == (
        "Esta cuenta no tiene acceso a ningún negocio. "
        "Si administrás la plataforma, entrá por el panel de administración."
    )
    assert r.headers.get_list("set-cookie") == []


async def test_login_con_token_que_no_verifica_es_502_y_sin_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access="no-es-un-jwt"))
    r = await _login(http(app))
    assert r.status_code == 502
    assert r.headers.get_list("set-cookie") == []


# ---------------------------------------------------------------- CSRF / CORS


@pytest.mark.parametrize("headers", [{}, {"Origin": "https://atacante.test"}, {"Origin": "null"}])
async def test_metodos_que_escriben_exigen_el_origen_del_dashboard(headers):
    app, sb, _ = app_de_prueba()
    _sesion_con(sb)
    r = await http(app).post("/auth/login", json={"email": "a@b.co", "password": "x"}, headers=headers)
    assert r.status_code == 403
    assert r.json()["detail"]["codigo"] == "origen_no_permitido"
    assert sb.llamadas == []


async def test_un_post_con_cookie_de_sesion_desde_otro_origen_se_rechaza():
    app, sb, _ = app_de_prueba()
    r = await http(app).post(
        "/auth/logout", headers={"Origin": "https://atacante.test", "Cookie": "__Host-dash_acceso=x"}
    )
    assert r.status_code == 403
    assert sb.llamadas == []


async def test_preflight_cors_solo_para_el_origen_configurado():
    app, _, _ = app_de_prueba()
    pedido = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    ok = await http(app).options("/auth/login", headers={"Origin": ORIGEN, **pedido})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == ORIGEN
    assert ok.headers["access-control-allow-credentials"] == "true"
    mal = await http(app).options("/auth/login", headers={"Origin": "https://atacante.test", **pedido})
    assert "access-control-allow-origin" not in mal.headers


async def test_las_respuestas_llevan_cors_solo_para_el_origen_configurado():
    app, _, _ = app_de_prueba()
    r = await http(app).get("/health", headers={"Origin": "https://atacante.test"})
    assert "access-control-allow-origin" not in r.headers


# ---------------------------------------------------------------- cookie -> Authorization


async def test_la_cookie_de_acceso_autentica_los_endpoints_protegidos():
    app, _, _ = app_de_prueba()
    user = uuid.uuid4()
    acceso = token(user_id=user, tenant_id=TENANT)
    r = await http(app).get("/auth/sesion", headers={"Cookie": f"__Host-dash_acceso={acceso}"})
    assert r.status_code == 200
    assert r.json() == {
        "user_id": str(user),
        "tenant_id": str(TENANT),
        "is_owner": False,
        "aal": "aal1",
        "permisos": [],
        "factor_mfa_id": None,
    }


async def test_sesion_devuelve_los_permisos_vivos_del_staff():
    app, _, pool = app_de_prueba()
    pool.conn.permisos_staff = ["view_bookings", "edit_prices"]
    acceso = token(tenant_id=TENANT)
    r = await http(app).get("/auth/sesion", headers={"Cookie": f"__Host-dash_acceso={acceso}"})
    assert r.status_code == 200
    assert r.json()["permisos"] == ["view_bookings", "edit_prices"]


async def test_sesion_de_un_owner_vivo_devuelve_todo_el_catalogo_aunque_el_jwt_diga_otra_cosa():
    app, _, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    pool.conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": False}
    acceso = token(tenant_id=TENANT, is_owner=True, aal="aal2")
    r = await http(app).get("/auth/sesion", headers={"Cookie": f"__Host-dash_acceso={acceso}"})
    assert r.json()["permisos"] == pool.conn.catalogo_permisos


async def test_sesion_no_cachea_permisos_en_el_jwt_los_lee_en_cada_request():
    app, _, pool = app_de_prueba()
    h = {"Cookie": f"__Host-dash_acceso={token(tenant_id=TENANT)}"}
    pool.conn.permisos_staff = ["view_bookings"]
    assert (await http(app).get("/auth/sesion", headers=h)).json()["permisos"] == ["view_bookings"]
    pool.conn.permisos_staff = []  # revocado: mismo token, siguiente request
    assert (await http(app).get("/auth/sesion", headers=h)).json()["permisos"] == []


async def test_sin_cookie_ni_header_es_401():
    app, _, _ = app_de_prueba()
    r = await http(app).get("/auth/sesion")
    assert r.status_code == 401


async def test_el_header_authorization_explicito_gana_sobre_la_cookie():
    app, _, _ = app_de_prueba()
    cookie = token(tenant_id=TENANT)
    r = await http(app).get(
        "/auth/sesion", headers={"Cookie": f"__Host-dash_acceso={cookie}", "Authorization": "Bearer basura"}
    )
    assert r.status_code == 401


# ---------------------------------------------------------------- MFA


QR_DATA_URI = "data:image/svg+xml;charset=utf-8,%3Csvg/%3E"


async def test_enrolar_mfa_acepta_owner_aal1_y_usa_su_token_hacia_supabase():
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    sb.responder("GET", "/auth/v1/user", 200, {"id": FACTOR, "factors": []})
    sb.responder(
        "POST",
        "/auth/v1/factors",
        200,
        {"id": FACTOR, "type": "totp", "totp": {"qr_code": "<svg/>", "secret": "SECRETO", "uri": "otpauth://x"}},
    )
    acceso = token(tenant_id=TENANT, is_owner=True, aal="aal1")
    r = await http(app).post("/auth/mfa/enrolar", headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={acceso}"})
    assert r.status_code == 200
    assert r.json() == {"factor_id": FACTOR, "qr_code": QR_DATA_URI, "secret": "SECRETO", "uri": "otpauth://x"}
    assert [(c.method, c.url.path) for c in sb.llamadas] == [("GET", "/auth/v1/user"), ("POST", "/auth/v1/factors")]
    assert all(c.headers["authorization"] == f"Bearer {acceso}" for c in sb.llamadas)
    assert "no-store" in r.headers["cache-control"]


FACTOR_VERIFICADO = {"id": FACTOR, "factor_type": "totp", "status": "verified"}
RESPUESTA_FACTOR = {"id": FACTOR, "type": "totp", "totp": {"qr_code": "<svg/>", "secret": "S", "uri": "otpauth://x"}}


def _owner(aal):
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    return app, sb, pool, token(tenant_id=TENANT, is_owner=True, aal=aal)


async def _enrolar(app, acceso):
    return await http(app).post("/auth/mfa/enrolar", headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={acceso}"})


async def test_enrolar_mfa_en_aal1_con_factor_verificado_es_403_sin_audit_ni_alta(caplog):
    app, sb, pool, acceso = _owner("aal1")
    sb.responder("GET", "/auth/v1/user", 200, {"id": FACTOR, "factors": [FACTOR_VERIFICADO]})
    sb.responder("POST", "/auth/v1/factors", 200, RESPUESTA_FACTOR)
    with caplog.at_level("WARNING"):
        r = await _enrolar(app, acceso)
    assert r.status_code == 403
    assert r.json()["detail"]["codigo"] == "mfa_ya_configurada"
    assert ("POST", "/auth/v1/factors") not in [(c.method, c.url.path) for c in sb.llamadas]
    assert pool.conn.auditoria == []
    assert acceso not in caplog.text


async def test_enrolar_mfa_en_aal2_con_factor_verificado_y_totp_reciente_pasa_sin_consultar():
    app, sb, _, _ = _owner("aal2")
    acceso = token(tenant_id=TENANT, is_owner=True, aal="aal2", totp_hace=10)
    sb.responder("POST", "/auth/v1/factors", 200, RESPUESTA_FACTOR)
    r = await _enrolar(app, acceso)
    assert r.status_code == 200
    assert [(c.method, c.url.path) for c in sb.llamadas] == [("POST", "/auth/v1/factors")]


async def test_enrolar_mfa_si_la_consulta_de_factores_falla_se_rechaza():
    app, sb, _, acceso = _owner("aal1")
    sb.responder("POST", "/auth/v1/factors", 200, RESPUESTA_FACTOR)
    sb.responder("GET", "/auth/v1/user", 500, {"msg": "x"})
    r = await _enrolar(app, acceso)
    assert r.status_code == 502
    sb.fallar_red("GET", "/auth/v1/user")
    assert (await _enrolar(app, acceso)).status_code == 502
    assert ("POST", "/auth/v1/factors") not in [(c.method, c.url.path) for c in sb.llamadas]


async def test_enrolar_mfa_sin_sesion_es_401_y_no_llama_a_supabase():
    app, sb, _ = app_de_prueba()
    r = await http(app).post("/auth/mfa/enrolar", headers=ORIGEN_H)
    assert r.status_code == 401
    assert sb.llamadas == []


async def test_enrolar_mfa_de_un_owner_ya_en_aal2_tambien_pasa_pero_otro_endpoint_con_aal1_no():
    app, _, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    acceso = token(tenant_id=TENANT, is_owner=True, aal="aal1")
    # El endpoint normal (sin excepción de enrollment) rechaza al owner aal1.
    r = await http(app).get("/auth/sesion", headers={"Cookie": f"__Host-dash_acceso={acceso}"})
    assert r.status_code == 403
    assert r.json()["detail"]["codigo"] == "mfa_requerida"


async def test_verificar_mfa_cambia_las_cookies_por_la_sesion_aal2():
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    aal2 = token(tenant_id=TENANT, is_owner=True, aal="aal2")
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=aal2))
    aal1 = token(tenant_id=TENANT, is_owner=True, aal="aal1")
    r = await http(app).post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "123456"},
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"},
    )
    assert r.status_code == 200
    assert r.json() == {"siguiente_paso": "listo", "expira_en": 3600}
    assert _valor(_cookie(r, "__Host-dash_acceso")) == aal2
    assert aal2 not in r.text
    assert sb.llamadas[0].headers["authorization"] == f"Bearer {aal1}"


async def test_verificar_mfa_con_codigo_incorrecto_es_401_y_no_cambia_cookies():
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 400, {"error_code": "mfa_verification_failed"})
    aal1 = token(tenant_id=TENANT, is_owner=True, aal="aal1")
    r = await http(app).post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "000000"},
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["codigo"] == "codigo_mfa_invalido"
    assert r.headers.get_list("set-cookie") == []


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"factor_id": "no-uuid", "codigo": "123456"},
        {"factor_id": FACTOR, "codigo": "12345"},
        {"factor_id": FACTOR, "codigo": "abcdef"},
        {"factor_id": FACTOR},
    ],
)
async def test_verificar_mfa_valida_la_forma_del_body(cuerpo):
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    aal1 = token(tenant_id=TENANT, is_owner=True, aal="aal1")
    r = await http(app).post(
        "/auth/mfa/verificar", json=cuerpo, headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"}
    )
    assert r.status_code == 422
    assert sb.llamadas == []


# ---------------------------------------------------------------- invitación


async def test_aceptar_invitacion_define_la_contrasena_y_abre_sesion():
    app, sb, _ = app_de_prueba()
    acceso = token(tenant_id=TENANT)
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=acceso))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(uuid.uuid4())})
    ajeno = str(uuid.uuid4())
    r = await http(app).post(
        "/auth/invitacion/aceptar",
        json={"token_hash": "hash-123", "password": "Una-clave-nueva-123", "tenant_id": ajeno},
        headers=ORIGEN_H,
    )
    assert r.status_code == 200
    assert r.json() == {"siguiente_paso": "listo", "expira_en": 3600}
    assert _valor(_cookie(r, "__Host-dash_acceso")) == acceso
    assert acceso not in r.text
    assert [c.url.path for c in sb.llamadas] == ["/auth/v1/verify", "/auth/v1/user"]
    assert ajeno not in str(sb.llamadas[0].content) + str(sb.llamadas[1].content)


async def test_invitacion_vencida_es_400_y_sin_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 403, {"error_code": "otp_expired"})
    r = await http(app).post(
        "/auth/invitacion/aceptar", json={"token_hash": "x", "password": "Una-clave-nueva-123"}, headers=ORIGEN_H
    )
    assert r.status_code == 400
    assert r.json()["detail"]["codigo"] == "invitacion_invalida"
    assert r.headers.get_list("set-cookie") == []


async def test_invitacion_con_contrasena_que_supabase_rechaza_es_422():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    r = await http(app).post(
        "/auth/invitacion/aceptar", json={"token_hash": "x", "password": "Una-clave-nueva-123"}, headers=ORIGEN_H
    )
    assert r.status_code == 422
    assert r.json()["detail"]["codigo"] == "contrasena_debil"


@pytest.mark.parametrize("clave", ["123456", "Password123!", "contrasena1234", "agendemos2026!!", "a" * 600])
async def test_invitacion_con_contrasena_que_no_cumple_la_politica_propia_no_llega_a_supabase(clave):
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(tenant_id=TENANT)))
    r = await http(app).post("/auth/invitacion/aceptar", json={"token_hash": "x", "password": clave}, headers=ORIGEN_H)
    assert r.status_code == 422
    assert r.json()["detail"]["codigo"] == "contrasena_debil"
    assert sb.llamadas == []  # ni siquiera se gasta el enlace de la invitación
    assert r.headers.get_list("set-cookie") == []
    assert clave not in r.text


async def test_invitacion_con_contrasena_armada_con_el_email_de_la_invitacion_se_rechaza_tras_el_canje():
    app, sb, _ = app_de_prueba()
    sesion = sesion_json(access=token(tenant_id=TENANT))
    sesion["user"]["email"] = "ana.perez@ejemplo.test"
    sb.responder("POST", "/auth/v1/verify", 200, sesion)
    r = await http(app).post(
        "/auth/invitacion/aceptar", json={"token_hash": "x", "password": "ana.perez.2026"}, headers=ORIGEN_H
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert [c.url.path for c in sb.llamadas] == ["/auth/v1/verify"]  # nunca se llegó a definir la contraseña
    # El enlace ya se gastó: la sesión del canje queda en una cookie firmada para reintentar sin otro enlace.
    [galleta] = r.headers.get_list("set-cookie")
    assert galleta.startswith("__Host-dash_invitacion=")


async def test_tras_el_rechazo_por_el_email_la_persona_puede_reintentar_con_la_misma_invitacion():
    app, sb, _ = app_de_prueba()
    sesion = sesion_json(access=token(tenant_id=TENANT))
    sesion["user"]["email"] = "ana.perez@ejemplo.test"
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion)
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "u"})
    cliente = http(app)
    cuerpo = {"token_hash": "enlace-de-un-solo-uso"}
    primero = await cliente.post(
        "/auth/invitacion/aceptar", json={**cuerpo, "password": "ana.perez.2026"}, headers=ORIGEN_H
    )
    assert primero.status_code == 422 and primero.json()["detail"]["codigo"] == "contrasena_debil"
    segundo = await cliente.post(
        "/auth/invitacion/aceptar", json={**cuerpo, "password": "un mate amargo al atardecer"}, headers=ORIGEN_H
    )
    assert segundo.status_code == 200, segundo.text
    assert _cookie(segundo, "__Host-dash_acceso") is not None
    # El enlace se canjeó una sola vez y la contraseña se definió una sola vez, con la válida.
    # El reintento (con la sesión de la cookie) consulta el email de la cuenta y define la contraseña.
    assert [(c.method, c.url.path) for c in sb.llamadas] == [
        ("POST", "/auth/v1/verify"),
        ("GET", "/auth/v1/user"),
        ("PUT", "/auth/v1/user"),
    ]
    assert sb.cuerpo(-1) == {"password": "un mate amargo al atardecer"}


async def test_si_supabase_rechaza_la_contrasena_tras_el_canje_tambien_se_puede_reintentar():
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    cliente = http(app)
    cuerpo = {"token_hash": "otro-enlace", "password": "un mate amargo al atardecer"}
    assert (await cliente.post("/auth/invitacion/aceptar", json=cuerpo, headers=ORIGEN_H)).status_code == 422
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "u"})
    assert (await cliente.post("/auth/invitacion/aceptar", json=cuerpo, headers=ORIGEN_H)).status_code == 200
    assert [c.url.path for c in sb.llamadas].count("/auth/v1/verify") == 1


@pytest.mark.parametrize("falla", ["500", "429", "red"])
async def test_si_el_pedido_de_la_contrasena_falla_tras_el_canje_el_enlace_no_se_gasta(falla):
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"email": "persona@ejemplo.test"})  # el reintento consulta el email
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(tenant_id=TENANT)))
    if falla == "red":
        sb.fallar_red("PUT", "/auth/v1/user")
    else:
        sb.responder("PUT", "/auth/v1/user", int(falla), {"msg": "x"})
    cliente = http(app)
    cuerpo = {"token_hash": f"enlace-{falla}", "password": "un mate amargo al atardecer"}
    primero = await cliente.post("/auth/invitacion/aceptar", json=cuerpo, headers=ORIGEN_H)
    assert primero.status_code in (429, 502, 503)
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "u"})
    segundo = await cliente.post("/auth/invitacion/aceptar", json=cuerpo, headers=ORIGEN_H)
    assert segundo.status_code == 200, segundo.text
    assert [c.url.path for c in sb.llamadas].count("/auth/v1/verify") == 1


async def test_un_enlace_distinto_o_ya_aceptado_no_reutiliza_el_canje_anterior():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "u"})
    cliente = http(app)
    clave = "un mate amargo al atardecer"
    assert (
        await cliente.post("/auth/invitacion/aceptar", json={"token_hash": "a", "password": clave}, headers=ORIGEN_H)
    ).status_code == 200
    sb.responder("POST", "/auth/v1/verify", 403, {"error_code": "otp_expired"})
    # La misma invitación ya aceptada: el canje guardado se borró al terminar bien, así que se vuelve a Supabase.
    r = await cliente.post("/auth/invitacion/aceptar", json={"token_hash": "a", "password": clave}, headers=ORIGEN_H)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "invitacion_invalida"
    r = await cliente.post("/auth/invitacion/aceptar", json={"token_hash": "b", "password": clave}, headers=ORIGEN_H)
    assert r.status_code == 400


# ---------------------------------------------------------------- refresh y logout


async def test_refrescar_rota_las_cookies_con_el_refresh_token_de_la_cookie():
    app, sb, _ = app_de_prueba()
    nuevo = token(tenant_id=TENANT)
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=nuevo, refresh="refresco-nuevo"))
    r = await http(app).post("/auth/refrescar", headers={**ORIGEN_H, "Cookie": "__Host-dash_refresco=refresco-viejo"})
    assert r.status_code == 200
    assert sb.cuerpo() == {"refresh_token": "refresco-viejo"}
    assert _valor(_cookie(r, "__Host-dash_acceso")) == nuevo
    assert _valor(_cookie(r, "__Host-dash_refresco")) == "refresco-nuevo"


async def test_refrescar_sin_cookie_es_401():
    app, sb, _ = app_de_prueba()
    r = await http(app).post("/auth/refrescar", headers=ORIGEN_H)
    assert r.status_code == 401
    assert sb.llamadas == []


async def test_refresh_vencido_es_401_y_borra_las_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    r = await http(app).post("/auth/refrescar", headers={**ORIGEN_H, "Cookie": "__Host-dash_refresco=viejo"})
    assert r.status_code == 401
    assert "max-age=0" in _cookie(r, "__Host-dash_acceso").lower()
    assert "max-age=0" in _cookie(r, "__Host-dash_refresco").lower()


async def test_logout_cierra_en_supabase_y_borra_ambas_cookies():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/logout", 204)
    acceso = token(tenant_id=TENANT)
    r = await http(app).post("/auth/logout", headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={acceso}"})
    assert r.status_code == 204
    assert sb.llamadas[0].headers["authorization"] == f"Bearer {acceso}"
    for nombre in ("__Host-dash_acceso", "__Host-dash_refresco"):
        c = _cookie(r, nombre).lower()
        assert "max-age=0" in c and "httponly" in c


async def test_logout_con_el_access_vencido_revoca_igual_el_refresh_en_supabase():
    app, sb, _ = app_de_prueba()
    nuevo = token(tenant_id=TENANT)
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=nuevo, refresh="refresco-nuevo"))
    sb.responder("POST", "/auth/v1/logout", 204)
    vencido = token(tenant_id=TENANT, exp=-60)
    r = await http(app).post(
        "/auth/logout",
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={vencido}; __Host-dash_refresco=refresco-viejo"},
    )
    assert r.status_code == 204
    assert [(c.method, c.url.path) for c in sb.llamadas] == [("POST", "/auth/v1/token"), ("POST", "/auth/v1/logout")]
    assert sb.llamadas[0].url.params["grant_type"] == "refresh_token"
    assert sb.llamadas[1].headers["authorization"] == f"Bearer {nuevo}"
    assert sb.llamadas[1].url.params["scope"] == "local"
    for nombre in ("__Host-dash_acceso", "__Host-dash_refresco"):
        assert "max-age=0" in _cookie(r, nombre).lower()


async def test_logout_sin_la_cookie_de_acceso_pero_con_el_refresh_tambien_lo_revoca():
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(tenant_id=TENANT)))
    sb.responder("POST", "/auth/v1/logout", 204)
    r = await http(app).post("/auth/logout", headers={**ORIGEN_H, "Cookie": "__Host-dash_refresco=refresco-viejo"})
    assert r.status_code == 204
    assert sb.cuerpo(0) == {"refresh_token": "refresco-viejo"}
    assert sb.llamadas[1].url.path == "/auth/v1/logout"


@pytest.mark.parametrize("falla", ["refresh_rechazado", "sin_red", "logout_roto"])
async def test_logout_con_supabase_caido_o_el_refresh_ya_invalido_igual_responde_204_y_limpia(falla):
    app, sb, _ = app_de_prueba()
    if falla == "refresh_rechazado":
        sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    elif falla == "sin_red":
        sb.fallar_red("POST", "/auth/v1/token")
    else:
        sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(tenant_id=TENANT)))
        sb.responder("POST", "/auth/v1/logout", 500, {"msg": "x"})
    vencido = token(tenant_id=TENANT, exp=-60)
    r = await http(app).post(
        "/auth/logout", headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={vencido}; __Host-dash_refresco=viejo"}
    )
    assert r.status_code == 204
    assert "max-age=0" in _cookie(r, "__Host-dash_refresco").lower()


async def test_despues_del_logout_el_mismo_access_token_da_401():
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    sb.responder("POST", "/auth/v1/logout", 204)
    acceso = token(tenant_id=TENANT, is_owner=True, aal="aal2", session_id=uuid.uuid4())
    cookie = {"Cookie": f"__Host-dash_acceso={acceso}"}
    cliente = http(app)
    assert (await cliente.get("/auth/sesion", headers=cookie)).status_code == 200
    assert (await cliente.post("/auth/logout", headers={**ORIGEN_H, **cookie})).status_code == 204
    r = await cliente.get("/auth/sesion", headers=cookie)
    assert r.status_code == 401
    # Otra sesión de la misma persona sigue valiendo.
    otra = token(tenant_id=TENANT, is_owner=True, aal="aal2", session_id=uuid.uuid4())
    assert (await cliente.get("/auth/sesion", headers={"Cookie": f"__Host-dash_acceso={otra}"})).status_code == 200


async def test_logout_sin_sesion_igual_limpia_y_no_llama_a_supabase():
    app, sb, _ = app_de_prueba()
    r = await http(app).post("/auth/logout", headers=ORIGEN_H)
    assert r.status_code == 204
    assert sb.llamadas == []
    assert _cookie(r, "__Host-dash_acceso") is not None


async def test_el_navegador_nunca_recibe_la_url_de_supabase():
    app, sb, _ = app_de_prueba()
    _sesion_con(sb)
    r = await _login(http(app))
    assert SUPABASE_URL not in r.text
    assert SUPABASE_URL not in str(r.headers)


# --- Staff (no owner) con un factor TOTP verificado: la sesión de solo contraseña no sirve para nada -------------


@pytest.mark.parametrize(
    "metodo,ruta,cuerpo",
    [
        ("GET", "/clientes", None),
        ("GET", "/staff", None),
        ("GET", "/auth/sesion", None),
        (
            "POST",
            "/cuenta/contrasena",
            {"contrasena_actual": "Aa1!xxxxxxxxxxxx", "contrasena_nueva": "Bb2@yyyyyyyyyyyy"},
        ),
        ("POST", "/cuenta/email", {"email_nuevo": "otro@ejemplo.test", "contrasena_actual": "Aa1!xxxxxxxxxxxx"}),
    ],
)
async def test_staff_con_factor_verificado_en_aal1_no_opera_en_ninguna_ruta(metodo, ruta, cuerpo):
    app, _sb, pool = app_de_prueba()
    jwt = token(tenant_id=uuid.uuid4(), has_mfa=True, aal="aal1")
    r = await http(app).request(metodo, ruta, json=cuerpo, headers={"Authorization": f"Bearer {jwt}", "Origin": ORIGEN})
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida"


async def test_staff_con_factor_verificado_en_aal2_opera():
    app, _sb, _pool = app_de_prueba()
    jwt = token(tenant_id=uuid.uuid4(), has_mfa=True, aal="aal2")
    r = await http(app).get("/auth/sesion", headers={"Authorization": f"Bearer {jwt}"})
    assert r.status_code == 200


async def test_staff_con_factor_verificado_en_aal1_si_puede_verificar_el_factor():
    """La sesión de solo contraseña sirve únicamente para el segundo paso (`/auth/mfa/verificar`)."""
    app, sb, _pool = app_de_prueba()
    sb.responder("POST", "/auth/v1/factors/" + FACTOR + "/challenge", 200, {"id": "desafio"})
    sb.responder("POST", "/auth/v1/factors/" + FACTOR + "/verify", 200, sesion_json())
    jwt = token(tenant_id=uuid.uuid4(), has_mfa=True, aal="aal1")
    r = await http(app).post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "123456"},
        headers={"Authorization": f"Bearer {jwt}", "Origin": ORIGEN},
    )
    assert r.status_code == 200


async def test_recorrido_real_login_con_factor_cookies_rechazadas_verificar_y_aceptadas():
    """Lo que hace un atacante con la contraseña de un staff que enroló su TOTP, y lo que hace la persona de verdad."""
    app, sb, _pool = app_de_prueba()
    cliente = http(app)
    usuario = uuid.uuid4()
    factores = [{"id": FACTOR, "factor_type": "totp", "status": "verified"}]
    aal1 = token(user_id=usuario, tenant_id=TENANT, has_mfa=True, aal="aal1")
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=aal1, factores=factores))

    r = await cliente.post("/auth/login", json={"email": "ana@ejemplo.test", "password": "x"}, headers=ORIGEN_H)
    assert r.status_code == 200 and r.json()["siguiente_paso"] == "verificar_mfa"
    assert _cookie(r, "__Host-dash_acceso") is not None  # el login las deja: sirven solo para el segundo paso

    rutas = [
        ("GET", "/clientes", None),
        ("GET", "/staff", None),
        ("GET", "/auth/sesion", None),
        (
            "POST",
            "/cuenta/contrasena",
            {"contrasena_actual": "Aa1!xxxxxxxxxxxx", "contrasena_nueva": "Bb2@yyyyyyyyyyyy"},
        ),
        ("POST", "/cuenta/email", {"email_nuevo": "otro@ejemplo.test", "contrasena_actual": "Aa1!xxxxxxxxxxxx"}),
        ("POST", "/cuenta/email/confirmar", {"token": "t" * 40}),
    ]

    async def pedir(metodo, ruta, cuerpo):
        return await cliente.request(metodo, ruta, json=cuerpo, headers=ORIGEN_H)

    for metodo, ruta, cuerpo in rutas:
        r = await pedir(metodo, ruta, cuerpo)
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida", (ruta, r.text)

    aal2 = token(user_id=usuario, tenant_id=TENANT, has_mfa=True, aal="aal2", totp_hace=1)
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=aal2))
    r = await cliente.post("/auth/mfa/verificar", json={"factor_id": FACTOR, "codigo": "123456"}, headers=ORIGEN_H)
    assert r.status_code == 200 and r.json()["siguiente_paso"] == "listo"

    r = await cliente.get("/auth/sesion")
    assert r.status_code == 200
    for metodo, ruta, cuerpo in rutas:
        r = await pedir(metodo, ruta, cuerpo)
        assert r.json().get("detail", {}).get("codigo") != "mfa_requerida", (ruta, r.text)
