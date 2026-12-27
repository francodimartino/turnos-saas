"""Topes por cuenta de `/auth/login` y `/auth/mfa/verificar`: el dueño no queda afuera por intentos ajenos y la fuerza
bruta distribuida (muchas IPs, un mismo email o un mismo usuario) igual se frena."""

import uuid

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from platform_auth import IdentidadJWT
from turnos_http import respuesta_error
from turnos_proteccion_login import ConfigIp, LimitadorIntentos, VerificadorTurnstile
from turnos_supabase_proxy import CodigoMFAInvalido, CredencialesInvalidas, ErrorSupabaseAuth, TokensSesion

from turnos_sesion import CookiesSesion, DependenciasSesion, ServiciosAuth, rutas_auth

USUARIO = uuid.uuid4()
FACTOR = str(uuid.uuid4())
TOKENS = TokensSesion(access_token="acc-123", refresh_token="ref-456", expires_in=3600)
CRED = {"email": "dueno@ejemplo.test", "password": "x"}


class _Cliente:
    def __init__(self):
        self.contrasena_correcta = False
        self.intentos_login = 0
        self.intentos_totp = 0
        self.cerradas: list[str] = []

    async def login_password(self, email, password):
        self.intentos_login += 1
        if not self.contrasena_correcta:
            raise CredencialesInvalidas()
        return TOKENS

    async def verificar_totp(self, access_token, factor_id, codigo):
        self.intentos_totp += 1
        if codigo != "000000":
            raise CodigoMFAInvalido()
        return TOKENS

    async def cerrar_sesion(self, acceso):
        self.cerradas.append(acceso)


class _Verificador:
    def verificar(self, token):
        return IdentidadJWT(user_id=USUARIO, tenant_id=None, is_owner=False, is_platform_admin=True, aal="aal2")


class _Sesion:
    aal = "aal1"
    user_id = USUARIO
    tenant_id = None


def _app(*, por_ip=10_000, por_email=5, distribuido=20, ritmo=None, mfa=5, header=""):
    cliente = _Cliente()

    async def auditar(accion, quien, metadata=None):
        return None

    async def cuerpo_sesion(request):
        return {}

    async def enrollment(request):
        return _Sesion()

    app = FastAPI()

    @app.exception_handler(ErrorSupabaseAuth)
    async def _error(_request, error):
        return respuesta_error(error.status_http, error.codigo, error.mensaje)

    app.include_router(rutas_auth.router)
    app.state.dependencias = DependenciasSesion(lambda r: None, enrollment, actor_type="x")
    app.state.auth = ServiciosAuth(
        cliente=cliente,
        verificador=_Verificador(),
        cookies=CookiesSesion("t", secure=True, samesite="strict", refresh_max_age=60),
        turnstile=VerificadorTurnstile(None),
        config_ip=ConfigIp(header=header),
        por_ip=LimitadorIntentos(por_ip, 900),
        por_email=LimitadorIntentos(por_email, 900),
        por_ip_refresco=LimitadorIntentos(100, 900),
        nombre_totp="Turnos",
        codigo_sin_acceso="sin_acceso_x",
        mensaje_sin_acceso="sin acceso",
        tiene_acceso=lambda i: True,
        exige_mfa=lambda i: False,
        auditar=auditar,
        cuerpo_sesion=cuerpo_sesion,
        por_email_distribuido=LimitadorIntentos(distribuido, 900),
        ritmo_email=ritmo if ritmo is not None else LimitadorIntentos(1, 10),
        por_cuenta_mfa=LimitadorIntentos(mfa, 900),
    )
    return app, cliente


def _http(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _ip(n):
    return {"cf-connecting-ip": n}


async def _login(c, ip, **extra):
    return await c.post("/auth/login", json={**CRED, **extra}, headers=_ip(ip))


async def _mfa(c, ip, codigo="123456"):
    return await c.post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": codigo},
        headers={**_ip(ip), "authorization": "Bearer acc-1"},
    )


# ------------------------------------------------------------------------------------------------ login


async def test_fallos_de_otras_ips_no_dejan_afuera_al_dueno():
    app, cliente = _app(header="cf-connecting-ip")
    async with _http(app) as c:
        for _ in range(5):  # el atacante agota SU clave (email + su IP)
            assert (await _login(c, "198.51.100.9")).status_code == 401
        assert (await _login(c, "198.51.100.9")).status_code == 429
        cliente.contrasena_correcta = True
        r = await _login(c, "203.0.113.7")  # el dueño, desde su IP
    assert r.status_code == 200


async def test_el_bloqueo_por_email_e_ip_sigue_valiendo_para_esa_misma_ip():
    app, cliente = _app(por_email=2, header="cf-connecting-ip")
    async with _http(app) as c:
        for _ in range(2):
            await _login(c, "198.51.100.9")
        cliente.contrasena_correcta = True
        r = await _login(c, "198.51.100.9")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


async def test_las_ips_de_un_mismo_64_comparten_el_bloqueo_por_email():
    app, _ = _app(por_email=2, header="cf-connecting-ip")
    async with _http(app) as c:
        await _login(c, "2001:db8:1:2::1")
        await _login(c, "2001:db8:1:2:ffff::2")
        r = await _login(c, "2001:db8:1:2::abcd")
        otro = await _login(c, "2001:db8:1:3::1")
    assert r.status_code == 429
    assert otro.status_code == 401


async def test_fuerza_bruta_distribuida_por_email_se_frena_con_un_ritmo():
    app, cliente = _app(por_email=5, distribuido=10, header="cf-connecting-ip")
    estados = []
    async with _http(app) as c:
        for i in range(100):  # 100 IPs distintas, ninguna agota su propio tope
            estados.append((await _login(c, f"198.51.100.{i + 1}")).status_code)
    assert estados[:10] == [401] * 10
    # Superado el umbral solo pasa un intento por ritmo (10 s): el resto es 429 y no llega a Supabase.
    assert estados[10] == 401 and set(estados[11:]) == {429}
    assert cliente.intentos_login == 11


async def test_pasado_el_umbral_distribuido_el_dueno_entra_apenas_se_libera_el_ritmo():
    reloj = type("R", (), {"t": 0.0, "__call__": lambda s: s.t})()
    app, cliente = _app(distribuido=3, ritmo=LimitadorIntentos(1, 10, reloj=reloj), header="cf-connecting-ip")
    async with _http(app) as c:
        for i in range(4):
            await _login(c, f"198.51.100.{i + 1}")
        cliente.contrasena_correcta = True
        bloqueado = await _login(c, "203.0.113.7")
        reloj.t += 11
        dueno = await _login(c, "203.0.113.7")
    assert bloqueado.status_code == 429 and int(bloqueado.headers["retry-after"]) <= 10
    assert dueno.status_code == 200


async def test_login_con_email_raro_no_da_500_ni_comparte_clave():
    app, _ = _app(por_email=1, header="cf-connecting-ip")
    async with _http(app) as c:
        for email in ("a|b@x.co", "a@x.co|198.51.100.1"):
            assert (
                await c.post("/auth/login", json={**CRED, "email": email}, headers=_ip("198.51.100.1"))
            ).status_code == 401
        vacio = await c.post("/auth/login", json={**CRED, "email": ""}, headers=_ip("198.51.100.1"))
    assert vacio.status_code == 422


# ------------------------------------------------------------------------------------------------ mfa


async def test_cien_codigos_contra_el_mismo_factor_desde_ips_distintas_se_frenan():
    app, cliente = _app(mfa=5, header="cf-connecting-ip")
    estados = []
    async with _http(app) as c:
        for i in range(100):
            estados.append((await _mfa(c, f"198.51.100.{i + 1}")).status_code)
    assert estados[:5] == [400] * 5 or all(e in (400, 401, 422) for e in estados[:5])
    assert set(estados[5:]) == {429}
    assert cliente.intentos_totp == 5


async def test_las_ips_de_un_mismo_64_no_dan_un_contador_nuevo_a_cada_direccion():
    app, cliente = _app(mfa=10_000, por_ip=3, header="cf-connecting-ip")
    estados = []
    async with _http(app) as c:
        for i in range(20):
            estados.append((await _mfa(c, f"2001:db8:1:2::{i + 1:x}")).status_code)
    assert estados.count(429) == 17
    assert cliente.intentos_totp == 3


async def test_agotar_el_tope_de_la_cuenta_cierra_la_sesion_y_deja_el_motivo_en_el_log(caplog):
    app, cliente = _app(mfa=2, header="cf-connecting-ip")
    async with _http(app) as c:
        await _mfa(c, "198.51.100.1")
        await _mfa(c, "198.51.100.2")
        r = await _mfa(c, "198.51.100.3")
    assert r.status_code == 429 and "retry-after" in r.headers
    assert cliente.cerradas == ["acc-1"]
    assert "198.51.100" not in caplog.text and str(USUARIO) not in caplog.text


async def test_el_codigo_correcto_no_gasta_un_intento_del_tope():
    app, cliente = _app(mfa=2, header="cf-connecting-ip")
    async with _http(app) as c:
        for i in range(10):
            r = await _mfa(c, f"198.51.100.{i + 1}", codigo="000000")
            assert r.status_code == 200
    assert cliente.intentos_totp == 10


async def test_la_concurrencia_no_deja_pasar_mas_intentos_que_el_tope():
    import asyncio

    app, cliente = _app(mfa=5, header="cf-connecting-ip")
    async with _http(app) as c:
        await asyncio.gather(*(_mfa(c, f"198.51.100.{i + 1}") for i in range(50)))
    assert cliente.intentos_totp == 5


async def test_si_cerrar_la_sesion_falla_igual_responde_429():
    app, cliente = _app(mfa=1, header="cf-connecting-ip")

    async def falla(acceso):
        raise ErrorSupabaseAuth()

    cliente.cerrar_sesion = falla
    async with _http(app) as c:
        await _mfa(c, "198.51.100.1")
        r = await _mfa(c, "198.51.100.2")
    assert r.status_code == 429
