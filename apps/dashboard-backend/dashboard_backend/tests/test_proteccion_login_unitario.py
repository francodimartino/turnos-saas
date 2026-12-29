"""Rate limit por IP/email y Turnstile en /auth/*: se rechaza antes de llegar a Supabase Auth."""

import dataclasses
import logging
import uuid

import httpx
import pytest
from turnos_proteccion_login import ConfigIp, LimitesLogin, VerificadorTurnstile

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, config_prueba, http, sesion_json, token

ORIGEN_H = {"Origin": ORIGEN}
TENANT = uuid.uuid4()
EMAIL = "ana@ejemplo.test"
CLAVE = "clave-larga-123"


def _config(por_ip=100, por_email=100, **extra):
    return config_prueba(login_limites=LimitesLogin(por_ip=por_ip, por_email=por_email, ventana_seg=900), **extra)


def _login(cliente, email=EMAIL, password=None, headers=None, **extra):
    return cliente.post(
        "/auth/login",
        json={"email": email, "password": password or CLAVE, **extra},
        headers={**ORIGEN_H, **(headers or {})},
    )


def _ok(sb):
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(tenant_id=TENANT)))


def _mal(sb):
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})


def _turnstile(exito=True, estado=200):
    llamadas = []

    def atender(request: httpx.Request) -> httpx.Response:
        llamadas.append(request)
        return httpx.Response(estado, json={"success": exito, "action": "login"})

    return VerificadorTurnstile("secreto-de-prueba", transport=httpx.MockTransport(atender)), llamadas


# ------------------------------------------------------------ límite por IP


async def test_login_supera_el_limite_por_ip_con_429_y_retry_after():
    app, sb, _ = app_de_prueba(config=_config(por_ip=2))
    _ok(sb)
    c = http(app)
    assert (await _login(c)).status_code == 200
    assert (await _login(c)).status_code == 200
    llamadas = len(sb.llamadas)
    r = await _login(c)
    assert r.status_code == 429
    assert r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert int(r.headers["retry-after"]) >= 1
    assert len(sb.llamadas) == llamadas  # no llegó a Supabase


async def test_el_limite_por_ip_aplica_a_mfa_e_invitacion():
    cuerpos = {
        "/auth/mfa/verificar": {"factor_id": str(uuid.uuid4()), "codigo": "123456"},
        "/auth/invitacion/aceptar": {"token_hash": "abc", "password": "Clave-larga-123"},
    }
    for ruta, cuerpo in cuerpos.items():
        app, _, _ = app_de_prueba(config=_config(por_ip=1))
        c = http(app)
        await c.post(ruta, json=cuerpo, headers=ORIGEN_H)  # 1.er intento: cuenta, sea cual sea su resultado
        r = await c.post(ruta, json=cuerpo, headers=ORIGEN_H)
        assert r.status_code == 429, ruta
        assert r.json()["detail"]["codigo"] == "demasiados_intentos"
        assert "retry-after" in r.headers


async def test_ip_distinta_no_comparte_contador():
    app, sb, _ = app_de_prueba(config=_config(por_ip=1, config_ip=ConfigIp(header="CF-Connecting-IP")))
    _ok(sb)
    c = http(app)
    assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.1"})).status_code == 200
    assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.1"})).status_code == 429
    assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.2"})).status_code == 200


async def test_header_de_ip_falsificado_se_ignora_sin_header_configurado(monkeypatch):
    monkeypatch.setenv("LOGIN_IP_HEADER", "CF-Connecting-IP")  # el entorno posterior a la Config no cuenta
    app, sb, _ = app_de_prueba(config=_config(por_ip=1))
    _ok(sb)
    c = http(app)
    assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.1"})).status_code == 200
    assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.2"})).status_code == 429


# ----------------------------------------------------------- límite por email


async def test_login_bloquea_el_email_tras_n_fallos_aunque_la_clave_sea_correcta_despues():
    app, sb, _ = app_de_prueba(config=_config(por_email=2))
    _mal(sb)
    c = http(app)
    assert (await _login(c)).status_code == 401
    assert (await _login(c)).status_code == 401
    _ok(sb)
    llamadas = len(sb.llamadas)
    r = await _login(c)
    assert r.status_code == 429
    assert r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert int(r.headers["retry-after"]) >= 1
    assert len(sb.llamadas) == llamadas
    # otro email no se afecta
    assert (await _login(c, email="otra@ejemplo.test")).status_code == 200


async def test_los_logins_correctos_no_cuentan_contra_el_email():
    app, sb, _ = app_de_prueba(config=_config(por_email=2))
    _ok(sb)
    c = http(app)
    for _ in range(6):
        assert (await _login(c)).status_code == 200


async def test_fallos_bajo_el_limite_no_bloquean_un_login_correcto_desde_otra_ip():
    app, sb, _ = app_de_prueba(config=_config(por_email=3, config_ip=ConfigIp(header="CF-Connecting-IP")))
    _mal(sb)
    c = http(app)
    for _ in range(2):
        assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.9"})).status_code == 401
    _ok(sb)
    assert (await _login(c, headers={"CF-Connecting-IP": "203.0.113.10"})).status_code == 200


# ---------------------------------------------------------------- Turnstile


@pytest.mark.parametrize("extra", [{}, {"turnstile_token": ""}])
async def test_con_turnstile_activo_sin_token_es_400_y_no_llega_a_supabase(extra):
    verificador, llamadas = _turnstile()
    app, sb, _ = app_de_prueba(config=_config(), verificador_turnstile=verificador)
    _ok(sb)
    r = await _login(http(app), **extra)
    assert r.status_code == 400
    assert r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert sb.llamadas == [] and llamadas == []


async def test_con_turnstile_activo_token_invalido_en_login_e_invitacion():
    verificador, _ = _turnstile(exito=False)
    app, sb, _ = app_de_prueba(config=_config(), verificador_turnstile=verificador)
    c = http(app)
    r = await _login(c, turnstile_token="malo")
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    r = await c.post(
        "/auth/invitacion/aceptar",
        json={"token_hash": "abc", "password": "Clave-larga-123", "turnstile_token": "malo"},
        headers=ORIGEN_H,
    )
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert sb.llamadas == []


async def test_con_turnstile_activo_token_valido_pasa_y_no_se_envia_a_supabase():
    verificador, llamadas = _turnstile()
    app, sb, _ = app_de_prueba(config=_config(), verificador_turnstile=verificador)
    _ok(sb)
    r = await _login(http(app), turnstile_token="bueno")
    assert r.status_code == 200
    assert len(llamadas) == 1
    assert set(sb.cuerpo()) == {"email", "password"}


async def test_turnstile_caido_falla_cerrado_con_503():
    verificador, _ = _turnstile(estado=500)
    app, sb, _ = app_de_prueba(config=_config(), verificador_turnstile=verificador)
    _ok(sb)
    r = await _login(http(app), turnstile_token="x")
    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    assert sb.llamadas == []


async def test_turnstile_rechazado_no_cuenta_contra_el_email():
    verificador, _ = _turnstile(exito=False)
    app, sb, _ = app_de_prueba(config=_config(por_email=1), verificador_turnstile=verificador)
    _ok(sb)
    c = http(app)
    for _ in range(3):
        assert (await _login(c, turnstile_token="malo")).status_code == 400


async def test_sin_secreto_el_campo_es_opcional_y_login_funciona_como_antes():
    app, sb, _ = app_de_prueba(config=_config())
    _ok(sb)
    c = http(app)
    assert (await _login(c)).status_code == 200
    assert (await _login(c, turnstile_token="lo-que-sea")).status_code == 200


async def test_la_config_con_secreto_activa_turnstile_por_defecto():
    cfg = dataclasses.replace(_config(), turnstile_secret="s")
    app, sb, _ = app_de_prueba(config=cfg)
    _ok(sb)
    r = await _login(http(app))
    assert r.status_code == 400 and sb.llamadas == []


# -------------------------------------------------------------------- logs


async def test_los_rechazos_no_loguean_email_ip_ni_token(caplog):
    verificador, _ = _turnstile()
    app, sb, _ = app_de_prueba(
        config=_config(por_ip=1, por_email=1, config_ip=ConfigIp(header="CF-Connecting-IP")),
        verificador_turnstile=verificador,
    )
    _mal(sb)
    c = http(app)
    h = {"CF-Connecting-IP": "203.0.113.77"}
    with caplog.at_level(logging.DEBUG):
        await _login(c, headers=h, turnstile_token="token-secreto-xyz")
        await _login(c, headers=h, turnstile_token="token-secreto-xyz")
        await _login(c, headers={"CF-Connecting-IP": "203.0.113.78"}, turnstile_token="token-secreto-xyz")
    texto = caplog.text + " ".join(str(r.__dict__) for r in caplog.records)
    for secreto in (EMAIL, "203.0.113.77", "203.0.113.78", "token-secreto-xyz", "clave-larga-123"):
        assert secreto not in texto


# ------------------------------------------------------------ topes por cuenta


def _ip_mixta(i: int) -> str:
    """Redes distintas: IPv4, direcciones de un mismo /64 de IPv6 y /64 distintos."""
    return (f"198.51.100.{i + 1}", f"2001:db8:1:2::{i + 1:x}", f"2001:db8:{i + 1:x}::1")[i % 3]


async def test_fallos_de_otra_ip_no_dejan_afuera_al_dueno_y_el_tope_por_ip_y_email_sigue():
    app, sb, _ = app_de_prueba(config=_config(por_email=3, config_ip=ConfigIp(header="CF-Connecting-IP")))
    _mal(sb)
    c = http(app)
    atacante = {"CF-Connecting-IP": "198.51.100.9"}
    for _ in range(3):
        assert (await _login(c, headers=atacante)).status_code == 401
    assert (await _login(c, headers=atacante)).status_code == 429
    _ok(sb)
    dueno = await _login(c, headers={"CF-Connecting-IP": "203.0.113.7"})
    assert dueno.status_code == 200


async def test_cien_codigos_contra_el_mismo_factor_desde_ips_v6_de_un_64_se_frenan_por_cuenta():
    cfg = _config(por_ip=20, por_email=5, config_ip=ConfigIp(header="CF-Connecting-IP"))
    app, sb, _ = app_de_prueba(config=cfg)
    factor = str(uuid.uuid4())
    sb.responder("POST", f"/auth/v1/factors/{factor}/challenge", 200, {"id": str(uuid.uuid4())})
    sb.responder("POST", f"/auth/v1/factors/{factor}/verify", 400, {"error": "invalid code"})
    sb.responder("POST", "/auth/v1/logout", 204)
    acceso = token(tenant_id=TENANT, aal="aal1")
    c = http(app)
    estados = []
    for i in range(100):
        r = await c.post(
            "/auth/mfa/verificar",
            json={"factor_id": factor, "codigo": "123456"},
            headers={**ORIGEN_H, "Authorization": f"Bearer {acceso}", "CF-Connecting-IP": _ip_mixta(i)},
        )
        estados.append(r.status_code)
    assert len([x for x in sb.llamadas if x.url.path.endswith("/verify")]) == 5
    assert estados[:5] == [401] * 5
    assert estados[5:] == [429] * 95


async def test_con_turnstile_un_token_de_otra_action_se_rechaza_en_login_e_invitacion():
    verificador, _ = _turnstile()  # la respuesta de Cloudflare trae action "login"
    app, sb, _ = app_de_prueba(config=_config(), verificador_turnstile=verificador)
    _ok(sb)
    c = http(app)
    assert (await _login(c, turnstile_token="bueno")).status_code == 200
    r = await c.post(
        "/auth/invitacion/aceptar",
        json={"token_hash": "abc", "password": CLAVE, "turnstile_token": "bueno"},
        headers=ORIGEN_H,
    )
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"


# --- El verificador por defecto, armado desde una Config de producción -----------------------------------------


def _config_de_produccion():
    """La Config que arma `desde_entorno` en producción; solo se apagan las defensas de Cloudflare."""
    from turnos_seguridad_http import ConfigOrigen

    from dashboard_backend.config import Config
    from dashboard_backend.tests.test_config_unitario import ENTORNO_PRODUCCION

    config = Config.desde_entorno({**ENTORNO_PRODUCCION, "TURNSTILE_SECRET_KEY": "0x-secreta"})
    return dataclasses.replace(config, origen=ConfigOrigen(), config_ip=ConfigIp())


def _siteverify_simulado(monkeypatch, respuesta: dict) -> list[str]:
    vistos: list[str] = []

    def atender(request: httpx.Request) -> httpx.Response:
        vistos.append(request.read().decode())
        return httpx.Response(200, json=respuesta)

    monkeypatch.setattr(
        "turnos_proteccion_login.turnstile.transporte_seguro_para", lambda _url: httpx.MockTransport(atender)
    )
    return vistos


@pytest.mark.parametrize(
    ("ruta", "action_ok"), [("/auth/login", "login"), ("/auth/invitacion/aceptar", "aceptar_invitacion")]
)
@pytest.mark.parametrize(
    ("hostname", "action_es_la_del_formulario", "estado_esperado_ok"),
    [("panel.ejemplo.test", True, True), ("otro.ejemplo.test", True, False), ("panel.ejemplo.test", False, False)],
)
async def test_el_verificador_por_defecto_valida_hostname_y_action_con_la_config_de_produccion(
    monkeypatch, ruta, action_ok, hostname, action_es_la_del_formulario, estado_esperado_ok
):
    config = _config_de_produccion()
    assert config.turnstile_hostname == "panel.ejemplo.test"
    action = action_ok if action_es_la_del_formulario else "otra_action"
    vistos = _siteverify_simulado(monkeypatch, {"success": True, "hostname": hostname, "action": action})
    app, sb, _ = app_de_prueba(config=config)  # sin inyectar verificador: el que arma `servicios_auth`
    _ok(sb)
    cuerpo = {"email": EMAIL, "password": CLAVE} if ruta == "/auth/login" else {"token_hash": "abc", "password": CLAVE}
    r = await http(app).post(
        ruta, json={**cuerpo, "turnstile_token": "tok"}, headers={"Origin": config.dashboard_origin}
    )
    assert len(vistos) == 1
    if estado_esperado_ok:
        assert r.status_code != 400 or r.json()["detail"]["codigo"] != "turnstile_invalido"
    else:
        assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
