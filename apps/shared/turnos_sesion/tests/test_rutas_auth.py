"""Fija el flujo `/auth/*` compartido: lo que cada backend parametriza y lo que nunca cambia."""

import uuid

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from platform_auth import ClavesNoDisponibles, IdentidadJWT, NoAutenticado
from turnos_http import respuesta_error
from turnos_proteccion_login import ConfigIp, LimitadorIntentos, VerificadorTurnstile
from turnos_supabase_proxy import CredencialesInvalidas, ErrorSupabaseAuth, TokensSesion

from turnos_sesion import CookiesSesion, DependenciasSesion, ServiciosAuth, rutas_auth

USUARIO = uuid.uuid4()
TOKENS = TokensSesion(access_token="acc-123", refresh_token="ref-456", expires_in=3600)


class _Cliente:
    def __init__(self):
        self.cerradas: list[str] = []
        self.refrescados: list[str] = []
        self.falla = False
        self.logout_falla = False

    async def login_password(self, email, password):
        if self.falla:
            raise CredencialesInvalidas()
        return TOKENS

    async def cerrar_sesion(self, acceso):
        self.cerradas.append(acceso)
        return not self.logout_falla

    async def refrescar(self, refresco):
        self.refrescados.append(refresco)
        return TokensSesion(access_token="acc-nuevo", refresh_token="ref-nuevo", expires_in=3600)


class _Verificador:
    jwks_caido = False

    def verificar(self, token):
        if self.jwks_caido:
            raise ClavesNoDisponibles()
        return IdentidadJWT(user_id=USUARIO, tenant_id=None, is_owner=False, is_platform_admin=True, aal="aal2")

    def revocar(self, identidad):
        pass


def _app(limite_ip=100, limite_email=100, exige_mfa=True):
    cliente, verificador, auditoria = _Cliente(), _Verificador(), []

    async def auditar(accion, quien, metadata=None):
        auditoria.append((accion, quien.user_id if quien else None, metadata))

    async def cuerpo_sesion(request):
        return {"user_id": "u-1", "aal": "aal1"}

    app = FastAPI()

    @app.exception_handler(ErrorSupabaseAuth)
    async def _error_supabase(_request, error):
        return respuesta_error(error.status_http, error.codigo, error.mensaje)

    app.include_router(rutas_auth.router)
    app.state.dependencias = DependenciasSesion(lambda r: None, lambda r: None, actor_type="x")
    app.state.auth = ServiciosAuth(
        cliente=cliente,
        verificador=verificador,
        cookies=CookiesSesion("t", secure=True, samesite="strict", refresh_max_age=60),
        turnstile=VerificadorTurnstile(None),
        config_ip=ConfigIp(),
        por_ip=LimitadorIntentos(limite_ip, 60),
        por_email=LimitadorIntentos(limite_email, 60),
        por_ip_refresco=LimitadorIntentos(100, 60),
        nombre_totp="Turnos",
        codigo_sin_acceso="sin_acceso_x",
        mensaje_sin_acceso="sin acceso",
        tiene_acceso=lambda i: i.is_platform_admin,
        exige_mfa=lambda i: exige_mfa,
        auditar=auditar,
        cuerpo_sesion=cuerpo_sesion,
    )
    return app, cliente, verificador, auditoria


def _http(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def test_login_pone_cookies_fuera_del_body_y_audita():
    app, _, _, auditoria = _app()
    async with _http(app) as c:
        r = await c.post("/auth/login", json={"email": "a@b.com", "password": "x"})
    assert r.status_code == 200
    assert r.json() == {"siguiente_paso": "enrolar_mfa", "expira_en": 3600}
    assert "acc-123" not in r.text and "__Host-t_acceso" in r.headers["set-cookie"]
    assert auditoria == [("auth_login_succeeded", USUARIO, {"siguiente_paso": "enrolar_mfa"})]


async def test_si_el_backend_no_exige_mfa_sin_factores_el_paso_es_listo():
    app, *_ = _app(exige_mfa=False)
    async with _http(app) as c:
        r = await c.post("/auth/login", json={"email": "a@b.com", "password": "x"})
    assert r.json()["siguiente_paso"] == "listo"


async def test_el_limite_por_email_cuenta_solo_fallos_y_responde_429_con_retry_after():
    app, cliente, *_ = _app(limite_email=1)
    cliente.falla = True
    async with _http(app) as c:
        primero = await c.post("/auth/login", json={"email": "a@b.com", "password": "x"})
        segundo = await c.post("/auth/login", json={"email": "a@b.com", "password": "x"})
    assert primero.status_code != 429
    assert segundo.status_code == 429 and int(segundo.headers["retry-after"]) >= 1
    assert segundo.json()["detail"]["codigo"] == "demasiados_intentos"


def test_limitar_ip_cuenta_por_red_64_pero_devuelve_la_ip_real_para_turnstile():
    from types import SimpleNamespace

    app, *_ = _app(limite_ip=2)
    app.state.auth = ServiciosAuth(**{**vars(app.state.auth), "config_ip": ConfigIp(header="CF-Connecting-IP")})

    def pedido(ip):
        return SimpleNamespace(app=app, headers={"cf-connecting-ip": ip}, client=SimpleNamespace(host="10.0.0.9"))

    assert rutas_auth.limitar_ip(pedido("2001:db8:1:2::1")) == "2001:db8:1:2::1"  # la real, no `2001:db8:1:2::`
    assert rutas_auth.limitar_ip(pedido("2001:db8:1:2::ffff")) == "2001:db8:1:2::ffff"
    with pytest.raises(HTTPException) as error:  # una tercera dirección de la misma /64 agota el tope
        rutas_auth.limitar_ip(pedido("2001:db8:1:2::abcd"))
    assert error.value.status_code == 429


async def test_logout_cierra_la_sesion_aunque_el_jwks_no_este_disponible_y_omite_el_audit():
    app, cliente, verificador, auditoria = _app()
    verificador.jwks_caido = True
    async with _http(app) as c:
        r = await c.post("/auth/logout", headers={"authorization": "Bearer abc"})
    assert r.status_code == 204 and cliente.cerradas == ["abc"] and auditoria == []


async def test_logout_con_el_jwks_caido_tambien_revoca_el_refresh():
    app, cliente, verificador, _ = _app()
    verificador.jwks_caido = True
    async with _http(app) as c:
        r = await c.post("/auth/logout", headers={"cookie": "__Host-t_acceso=abc; __Host-t_refresco=ref-viejo"})
    assert r.status_code == 204
    # No se pudo verificar el access: no se sabe si servía, así que el refresh se canjea y se cierra igual.
    assert cliente.cerradas == ["abc", "acc-nuevo"] and cliente.refrescados == ["ref-viejo"]


async def test_logout_con_un_access_valido_no_canjea_el_refresh():
    app, cliente, _, _ = _app()
    async with _http(app) as c:
        await c.post("/auth/logout", headers={"cookie": "__Host-t_acceso=abc; __Host-t_refresco=ref-viejo"})
    assert cliente.cerradas == ["abc"] and cliente.refrescados == []


async def test_si_supabase_no_pudo_cerrar_con_el_access_el_logout_prueba_con_el_refresh():
    app, cliente, _, _ = _app()
    cliente.logout_falla = True
    async with _http(app) as c:
        r = await c.post("/auth/logout", headers={"cookie": "__Host-t_acceso=abc; __Host-t_refresco=ref-viejo"})
    # El POST /logout falló (500, 429 o red): el refresh puede seguir vivo, así que se canjea y se cierra con él.
    assert r.status_code == 204
    assert cliente.cerradas == ["abc", "acc-nuevo"] and cliente.refrescados == ["ref-viejo"]


async def test_sesion_delega_en_el_cuerpo_del_backend():
    app, *_ = _app()
    async with _http(app) as c:
        r = await c.get("/auth/sesion")
    assert r.json() == {"user_id": "u-1", "aal": "aal1"}


def test_no_importa_codigo_de_las_apps():
    import ast
    from pathlib import Path

    fuente = Path(rutas_auth.__file__).read_text(encoding="utf-8")
    nombres = {
        n.module.split(".")[0] for n in ast.walk(ast.parse(fuente)) if isinstance(n, ast.ImportFrom) and n.module
    }
    assert not nombres & {"turnos_bot", "dashboard_backend", "admin_backend"}


async def test_al_vencer_anota_la_sesion_como_revocada_y_la_cierra():
    from turnos_sesion import cerrar_al_vencer

    revocadas: list[object] = []

    class _V:
        def verificar(self, token):
            if token == "vencido":
                raise NoAutenticado("vencido")
            return f"identidad-de-{token}"

        def revocar(self, identidad):
            revocadas.append(identidad)

    cliente = _Cliente()
    al_vencer = cerrar_al_vencer(cliente, _V())
    await al_vencer("vigente")
    await al_vencer("vencido")  # no se puede verificar: se cierra igual, sin anotar nada
    assert revocadas == ["identidad-de-vigente"] and cliente.cerradas == ["vigente", "vencido"]
