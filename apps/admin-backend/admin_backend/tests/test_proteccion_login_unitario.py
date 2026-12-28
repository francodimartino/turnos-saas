"""Rate limit por IP/email y Turnstile en /auth/* del admin-backend (piezas simuladas, sin red)."""

import secrets

import httpx
import pytest
from platform_auth import VerificadorJWT
from turnos_proteccion_login import ConfigIp, VerificadorTurnstile

from admin_backend.app import crear_app
from admin_backend.config import Config, ConfigInvalida
from admin_backend.tests.soporte import (
    ANON_KEY,
    AUD,
    ORIGEN,
    SECRETO,
    SUPABASE_URL,
    AuthAdminFalso,
    PoolFalso,
    SupabaseSimulado,
    config_prueba,
    http,
    sesion_json,
    token,
)

H = {"Origin": ORIGEN}
CRED = {"email": "a@b.co", "password": "x"}


def _app(config: Config, turnstile: VerificadorTurnstile | None = None):
    sb = SupabaseSimulado()
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal1")))
    app = crear_app(
        config,
        verificador=VerificadorJWT(algoritmos=["HS256"], audiencia=AUD, secreto=SECRETO),
        pool=PoolFalso(),
        pool_readonly=PoolFalso(),
        cliente_auth=sb.cliente(),
        cliente_auth_admin=AuthAdminFalso(),
        verificador_turnstile=turnstile,
        configurar_observabilidad=False,
    )
    return app, sb


async def test_login_supera_limite_por_ip_responde_429_con_retry_after():
    app, sb = _app(config_prueba(login_limite_ip=2, login_limite_email=100))
    async with http(app) as c:
        for i in range(2):  # emails distintos: solo la IP se acumula
            assert (await c.post("/auth/login", json={**CRED, "email": f"u{i}@b.co"}, headers=H)).status_code == 200
        r = await c.post("/auth/login", json={**CRED, "email": "u9@b.co"}, headers=H)
    assert r.status_code == 429
    assert r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert int(r.headers["retry-after"]) >= 1
    assert len(sb.llamadas) == 2  # el rechazado no llegó a Supabase


async def test_login_supera_limite_por_email_responde_429_y_otro_email_no_se_afecta():
    app, sb = _app(config_prueba(login_limite_ip=100, login_limite_email=2))
    sb.responder("POST", "/auth/v1/token", 400, {"error_code": "invalid_credentials"})  # solo los fallos cuentan
    async with http(app) as c:
        for _ in range(2):
            assert (await c.post("/auth/login", json=CRED, headers=H)).status_code == 401
        sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal1")))
        r = await c.post("/auth/login", json={**CRED, "email": "A@B.co"}, headers=H)  # mismo email normalizado
        otro = await c.post("/auth/login", json={**CRED, "email": "otro@b.co"}, headers=H)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert "a@b.co" not in r.text
    assert otro.status_code == 200


async def test_el_limite_por_ip_aplica_a_mfa_verificar():
    app, _ = _app(config_prueba(login_limite_ip=1, login_limite_email=100))
    body = {"factor_id": "11111111-1111-1111-1111-111111111111", "codigo": "123456"}
    async with http(app) as c:
        primero = await c.post("/auth/mfa/verificar", json=body, headers=H)  # cuenta como intento, sea cual sea
        assert primero.status_code != 429
        mfa = await c.post("/auth/mfa/verificar", json=body, headers=H)
        assert mfa.status_code == 429 and "retry-after" in mfa.headers


async def test_la_ip_se_toma_del_header_configurado():
    cfg = config_prueba(login_limite_ip=1, login_limite_email=100, config_ip=ConfigIp(header="CF-Connecting-IP"))
    app, _ = _app(cfg)
    async with http(app) as c:
        a = await c.post("/auth/login", json=CRED, headers={**H, "CF-Connecting-IP": "203.0.113.1"})
        b = await c.post("/auth/login", json=CRED, headers={**H, "CF-Connecting-IP": "203.0.113.2"})
        c2 = await c.post("/auth/login", json=CRED, headers={**H, "CF-Connecting-IP": "203.0.113.1"})
    assert (a.status_code, b.status_code, c2.status_code) == (200, 200, 429)


def _transporte(exito: bool):
    return httpx.MockTransport(lambda _req: httpx.Response(200, json={"success": exito, "action": "login"}))


async def test_con_turnstile_sin_token_o_invalido_da_400_y_no_llega_a_supabase():
    app, sb = _app(
        config_prueba(turnstile_secret_key="secreto-ts"),
        VerificadorTurnstile("secreto-ts", transport=_transporte(False)),
    )
    async with http(app) as c:
        sin = await c.post("/auth/login", json=CRED, headers=H)
        malo = await c.post("/auth/login", json={**CRED, "turnstile_token": "malo"}, headers=H)
    for r in (sin, malo):
        assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert sb.llamadas == []


async def test_con_turnstile_token_valido_loguea():
    app, sb = _app(
        config_prueba(turnstile_secret_key="secreto-ts"),
        VerificadorTurnstile("secreto-ts", transport=_transporte(True)),
    )
    async with http(app) as c:
        r = await c.post("/auth/login", json={**CRED, "turnstile_token": "bueno"}, headers=H)
    assert r.status_code == 200 and len(sb.llamadas) == 1


async def test_turnstile_caido_falla_cerrado_con_503_distinto():
    caido = VerificadorTurnstile("secreto-ts", transport=httpx.MockTransport(lambda _r: httpx.Response(502)))
    app, sb = _app(config_prueba(turnstile_secret_key="secreto-ts"), caido)
    async with http(app) as c:
        r = await c.post("/auth/login", json={**CRED, "turnstile_token": "t"}, headers=H)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    assert sb.llamadas == []


async def test_sin_secret_el_login_funciona_como_hoy():
    app, sb = _app(config_prueba())
    async with http(app) as c:
        r = await c.post("/auth/login", json=CRED, headers=H)
    assert r.status_code == 200 and len(sb.llamadas) == 1


async def test_turnstile_rechazado_no_consume_el_cupo_del_email():
    cfg = config_prueba(turnstile_secret_key="secreto-ts", login_limite_ip=100, login_limite_email=1)
    app, _ = _app(cfg, VerificadorTurnstile("secreto-ts", transport=_transporte(False)))
    async with http(app) as c:
        for _ in range(3):
            r = await c.post("/auth/login", json={**CRED, "turnstile_token": "x"}, headers=H)
            assert r.status_code == 400


async def test_los_logs_no_incluyen_email_ip_ni_token(caplog):
    app, _ = _app(config_prueba(login_limite_ip=100, login_limite_email=1))
    caplog.set_level("DEBUG")
    async with http(app) as c:
        await c.post("/auth/login", json={**CRED, "email": "secreto@dominio.co"}, headers=H)
        await c.post("/auth/login", json={**CRED, "email": "secreto@dominio.co"}, headers=H)
    assert "secreto@dominio.co" not in caplog.text
    assert "127.0.0.1" not in caplog.text


ENTORNO = {
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
    "ADMIN_DATABASE_URL": "postgresql://u:p@localhost/db?sslmode=require",
    "ADMIN_READONLY_DATABASE_URL": "postgresql://ro:p@localhost/db?sslmode=require",
    "SUPABASE_URL": SUPABASE_URL,
    "SUPABASE_ANON_KEY": ANON_KEY,
    "ADMIN_ORIGIN": ORIGEN,
}


def test_config_defectos_de_proteccion_de_login():
    c = Config.desde_entorno(ENTORNO)
    assert (c.login_limite_ip, c.login_limite_email, c.login_ventana_seg) == (20, 5, 900)
    assert c.turnstile_secret_key == ""


def test_config_lee_limites_y_secret_y_no_muestra_el_secret():
    c = Config.desde_entorno(
        {
            **ENTORNO,
            "LOGIN_LIMITE_IP": "7",
            "LOGIN_LIMITE_EMAIL": "3",
            "LOGIN_VENTANA_SEG": "60",
            "TURNSTILE_SECRET_KEY": "ts-secreto",
        }
    )
    assert (c.login_limite_ip, c.login_limite_email, c.login_ventana_seg) == (7, 3, 60)
    assert c.turnstile_secret_key == "ts-secreto" and "ts-secreto" not in repr(c)


@pytest.mark.parametrize(
    "var,valor",
    [
        ("LOGIN_LIMITE_IP", "0"),
        ("LOGIN_LIMITE_EMAIL", "abc"),
        ("LOGIN_VENTANA_SEG", "-5"),
        ("LOGIN_IP_HEADER", "X-Real-IP"),
        ("LOGIN_PROXIES_CONFIABLES", "0"),
    ],
)
def test_config_rechaza_valores_invalidos_de_proteccion_de_login(var, valor):
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**ENTORNO, var: valor})


async def test_cambiar_el_entorno_despues_de_crear_la_app_no_tiene_efecto(monkeypatch):
    app, _ = _app(config_prueba(login_limite_ip=1, login_limite_email=100))  # sin header configurado
    monkeypatch.setenv("LOGIN_IP_HEADER", "CF-Connecting-IP")
    async with http(app) as c:
        a = await c.post("/auth/login", json=CRED, headers={**H, "CF-Connecting-IP": "203.0.113.1"})
        b = await c.post("/auth/login", json=CRED, headers={**H, "CF-Connecting-IP": "203.0.113.2"})
    assert (a.status_code, b.status_code) == (200, 429)


def test_config_arma_la_config_de_ip():
    assert Config.desde_entorno(ENTORNO).config_ip == ConfigIp()
    c = Config.desde_entorno({**ENTORNO, "LOGIN_IP_HEADER": "X-Forwarded-For", "LOGIN_PROXIES_CONFIABLES": "2"})
    assert c.config_ip == ConfigIp(header="x-forwarded-for", proxies_confiables=2)


def test_config_acepta_los_headers_de_ip_soportados():
    Config.desde_entorno({**ENTORNO, "LOGIN_IP_HEADER": "cf-connecting-ip"})
    Config.desde_entorno({**ENTORNO, "LOGIN_IP_HEADER": "X-Forwarded-For", "LOGIN_PROXIES_CONFIABLES": "2"})


# ------------------------------------------------------------ topes por cuenta


def _ip_mixta(i: int) -> str:
    """Redes distintas: IPv4, direcciones de un mismo /64 de IPv6 y /64 distintos."""
    return (f"198.51.100.{i + 1}", f"2001:db8:1:2::{i + 1:x}", f"2001:db8:{i + 1:x}::1")[i % 3]


async def test_fallos_de_otra_ip_no_dejan_afuera_al_admin_y_el_tope_por_ip_y_email_sigue():
    cfg = config_prueba(login_limite_ip=10_000, login_limite_email=3, config_ip=ConfigIp(header="CF-Connecting-IP"))
    app, sb = _app(cfg)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    atacante = {**H, "CF-Connecting-IP": "198.51.100.9"}
    async with http(app) as c:
        for _ in range(3):
            assert (await c.post("/auth/login", json=CRED, headers=atacante)).status_code == 401
        assert (await c.post("/auth/login", json=CRED, headers=atacante)).status_code == 429
        sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal1")))
        admin = await c.post("/auth/login", json=CRED, headers={**H, "CF-Connecting-IP": "203.0.113.7"})
    assert admin.status_code == 200


async def test_cien_codigos_contra_el_mismo_factor_desde_ips_v6_de_un_64_se_frenan_por_cuenta():
    cfg = config_prueba(login_limite_ip=20, login_limite_email=5, config_ip=ConfigIp(header="CF-Connecting-IP"))
    app, sb = _app(cfg)
    factor = "11111111-1111-1111-1111-111111111111"
    sb.responder("POST", f"/auth/v1/factors/{factor}/challenge", 200, {"id": "22222222-2222-2222-2222-222222222222"})
    sb.responder("POST", f"/auth/v1/factors/{factor}/verify", 400, {"error": "invalid code"})
    sb.responder("POST", "/auth/v1/logout", 204)
    acceso = token(aal="aal1", is_platform_admin=True)
    estados = []
    async with http(app) as c:
        for i in range(100):
            r = await c.post(
                "/auth/mfa/verificar",
                json={"factor_id": factor, "codigo": "123456"},
                headers={**H, "Authorization": f"Bearer {acceso}", "CF-Connecting-IP": _ip_mixta(i)},
            )
            estados.append(r.status_code)
    verificaciones = [x for x in sb.llamadas if x.url.path.endswith("/verify")]
    assert len(verificaciones) == 5
    assert estados[:5] == [401] * 5
    assert estados[5:] == [429] * 95


async def test_con_turnstile_un_token_de_otra_action_se_rechaza():
    otra = httpx.MockTransport(lambda _req: httpx.Response(200, json={"success": True, "action": "aceptar_invitacion"}))
    app, sb = _app(config_prueba(turnstile_secret_key="secreto-ts"), VerificadorTurnstile("secreto-ts", transport=otra))
    async with http(app) as c:
        r = await c.post("/auth/login", json={**CRED, "turnstile_token": "bueno"}, headers=H)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    assert sb.llamadas == []


# --- El verificador por defecto, armado desde una Config de producción -----------------------------------------


def _config_de_produccion() -> Config:
    """La Config que arma `desde_entorno` en producción; solo se apagan las defensas de Cloudflare."""
    import dataclasses

    from turnos_seguridad_http import ConfigOrigen

    from admin_backend.tests.test_config_unitario import ENTORNO_PRODUCCION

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
    ("hostname", "action", "estado"),
    [
        ("admin.ejemplo.test", "login", 200),
        ("Admin.Ejemplo.Test", "login", 200),
        ("otro.ejemplo.test", "login", 400),
        ("admin.ejemplo.test", "aceptar_invitacion", 400),
        ("admin.ejemplo.test", "", 400),
        (None, "login", 400),
    ],
)
async def test_el_verificador_por_defecto_valida_hostname_y_action_con_la_config_de_produccion(
    monkeypatch, hostname, action, estado
):
    config = _config_de_produccion()
    assert config.turnstile_hostname == "admin.ejemplo.test"
    cuerpo = {"success": True, "action": action}
    if hostname is not None:
        cuerpo["hostname"] = hostname
    vistos = _siteverify_simulado(monkeypatch, cuerpo)
    app, _ = _app(config)  # sin inyectar verificador: el que arma `servicios_auth`
    async with http(app) as c:
        r = await c.post(
            "/auth/login", json={**CRED, "turnstile_token": "tok"}, headers={"Origin": config.admin_origin}
        )
    assert len(vistos) == 1
    assert r.status_code == estado
    if estado == 400:
        assert r.json()["detail"]["codigo"] == "turnstile_invalido"
