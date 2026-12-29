"""Topes por cuenta de `/auth/login` y `/auth/mfa/verificar`: el dueño no queda afuera por intentos ajenos y la fuerza
bruta distribuida (muchas IPs, un mismo email o un mismo usuario) igual se frena."""

import asyncio
import dataclasses
import secrets
import uuid

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from platform_auth import IdentidadJWT
from turnos_http import respuesta_error
from turnos_observabilidad import configurar_clave_eventos
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales
from turnos_proteccion_login import ClavesConocidas, ConfigIp, LimitadorIntentos, RitmoPorClave, VerificadorTurnstile
from turnos_supabase_proxy import (
    AuthNoDisponible,
    CodigoMFAInvalido,
    CredencialesInvalidas,
    ErrorSupabaseAuth,
    TokensSesion,
)

from turnos_sesion import CookiesSesion, DependenciasSesion, ServiciosAuth, rutas_auth

USUARIO = uuid.uuid4()
FACTOR = str(uuid.uuid4())
TOKENS = TokensSesion(access_token="acc-123", refresh_token="ref-456", expires_in=3600)
MALA = "m4la-y-ajena"
DUENO = "la-del-dueno-123"
CRED = {"email": "dueno@ejemplo.test"}


class _Cliente:
    def __init__(self):
        self.contrasena_correcta = False
        self.proveedor_caido = False
        self.intentos_login = 0
        self.intentos_totp = 0
        self.cerradas: list[str] = []

    async def login_password(self, email, password):
        self.intentos_login += 1
        if self.proveedor_caido:
            raise AuthNoDisponible()
        if not (self.contrasena_correcta or password == DUENO):
            raise CredencialesInvalidas()
        return TOKENS

    async def verificar_totp(self, access_token, factor_id, codigo):
        self.intentos_totp += 1
        if self.proveedor_caido:
            raise AuthNoDisponible()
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


def _app(
    *,
    por_ip=10_000,
    por_email=5,
    distribuido=20,
    ritmo=None,
    mfa=5,
    header="",
    max_claves_email=10_000,
    max_claves_ip=10_000,
    por_ip_refresco=100,
):
    configurar_clave_eventos(secrets.token_urlsafe(32))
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
        por_ip=LimitadorIntentos(por_ip, 900, max_claves=max_claves_ip),
        por_email=LimitadorIntentos(por_email, 900, max_claves=max_claves_email),
        por_ip_refresco=LimitadorIntentos(por_ip_refresco, 900, max_claves=max_claves_ip),
        nombre_totp="Turnos",
        codigo_sin_acceso="sin_acceso_x",
        mensaje_sin_acceso="sin acceso",
        tiene_acceso=lambda i: True,
        exige_mfa=lambda i: False,
        auditar=auditar,
        cuerpo_sesion=cuerpo_sesion,
        por_email_distribuido=LimitadorIntentos(distribuido, 900),
        ritmo_email=ritmo if ritmo is not None else RitmoPorClave(0.05, 0.25),
        por_cuenta_mfa=LimitadorIntentos(mfa, 900),
    )
    return app, cliente


def _http(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


def _ip(n):
    return {"cf-connecting-ip": n}


async def _login(c, ip, clave=MALA, cookie=None, **extra):
    cabeceras = {**_ip(ip), **({"cookie": cookie.encode()} if cookie else {})}
    return await c.post("/auth/login", json={**CRED, "password": clave, **extra}, headers=cabeceras)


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


async def test_fuerza_bruta_distribuida_por_email_queda_en_fila_y_solo_pasan_los_que_caben_en_ella():
    reloj_fijo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)  # el reloj no avanza: la fila admite 6 turnos
    app, cliente = _app(por_email=5, distribuido=10, ritmo=reloj_fijo, header="cf-connecting-ip")
    async with _http(app) as c:
        for i in range(10):  # 10 fallos desde 10 IPs: ninguna agota su propio tope y el email llega al umbral
            assert (await _login(c, f"198.51.100.{i + 1}")).status_code == 401
        cliente.intentos_login = 0
        # 100 pedidos a la vez, de 100 IPs nuevas: hacen fila de 0,05 s y la fila admite 0,25 s de espera.
        estados = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}") for i in range(100)))
    codigos = [r.status_code for r in estados]
    assert codigos.count(401) == 6 and codigos.count(429) == 94
    assert cliente.intentos_login == 6


async def test_con_el_atacante_insistiendo_el_dueno_entra_desde_su_ip_sin_ningun_429():
    app, _ = _app(por_email=5, distribuido=3, header="cf-connecting-ip")

    async def atacante(c):
        return [(await _login(c, f"198.51.100.{i + 1}")).status_code for i in range(40)]

    async def dueno(c):
        await asyncio.sleep(0.3)  # ya superado el umbral y con el atacante en plena fila
        return [(await _login(c, "203.0.113.7", clave=DUENO)).status_code for _ in range(3)]

    async with _http(app) as c:
        del_atacante, del_dueno = await asyncio.gather(atacante(c), dueno(c))
    assert del_dueno == [200, 200, 200]
    assert 429 not in del_atacante


async def test_con_un_atacante_concurrente_y_sostenido_el_dueno_ya_conocido_sigue_entrando():
    app, _ = _app(por_email=5, distribuido=3, ritmo=RitmoPorClave(0.05, 0.25), header="cf-connecting-ip")
    async with _http(app) as c:
        # El dueño ya había entrado alguna vez desde su IP (el carril propio queda registrado).
        assert (await _login(c, "203.0.113.7", clave=DUENO)).status_code == 200

        async def atacante():
            # Oleadas de pedidos a la vez desde muchas IPs, sin pausa: la fila por email queda llena todo el rato.
            codigos = []
            for oleada in range(4):
                rs = await asyncio.gather(*(_login(c, f"198.51.{oleada}.{i + 1}") for i in range(60)))
                codigos += [r.status_code for r in rs]
            return codigos

        async def dueno():
            await asyncio.sleep(0.1)
            return [(await _login(c, "203.0.113.7", clave=DUENO)).status_code for _ in range(5)]

        del_atacante, del_dueno = await asyncio.gather(atacante(), dueno())
    assert del_dueno == [200] * 5
    assert del_atacante.count(429) > 100  # la fuerza bruta distribuida sigue frenada


async def test_el_dueno_con_su_navegador_entra_desde_otra_ip_y_tras_un_reinicio_con_la_fila_llena():
    app, _ = _app(por_email=5, distribuido=3, ritmo=RitmoPorClave(0.05, 0.25), header="cf-connecting-ip")
    async with _http(app) as c:
        primero = await _login(c, "203.0.113.7", clave=DUENO)
        assert primero.status_code == 200
        cookie = next(x.split(";")[0] for x in primero.headers.get_list("set-cookie") if "_dispositivo=" in x)
        app.state.auth = dataclasses.replace(
            app.state.auth, claves_conocidas=ClavesConocidas()
        )  # reinicio: carril por IP vacío

        async def atacante():
            codigos = []
            for oleada in range(4):
                rs = await asyncio.gather(*(_login(c, f"198.51.{oleada}.{i + 1}") for i in range(60)))
                codigos += [r.status_code for r in rs]
            return codigos

        async def dueno():
            await asyncio.sleep(0.1)  # con la fila ya llena, desde una IP que nunca vio el servidor
            return [(await _login(c, "203.0.113.200", clave=DUENO, cookie=cookie)).status_code for _ in range(5)]

        del_atacante, del_dueno = await asyncio.gather(atacante(), dueno())
    assert del_dueno == [200] * 5
    assert del_atacante.count(429) > 100


async def test_una_cookie_de_dispositivo_ajena_o_falsa_no_da_carril():
    app, cliente = _app(
        por_email=5, distribuido=2, ritmo=RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0), header="cf-connecting-ip"
    )
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        cliente.intentos_login = 0
        falsa = "t_dispositivo=" + "0" * 64
        estados = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}", cookie=falsa) for i in range(50)))
    assert [r.status_code for r in estados].count(401) == 6


async def test_con_el_limitador_por_ip_lleno_de_bloqueos_login_mfa_y_refresco_no_cortan_a_toda_ip_nueva():
    app, cliente = _app(por_ip=1, max_claves_ip=2, por_ip_refresco=1, header="cf-connecting-ip")
    async with _http(app) as c:
        for ip in ("198.51.100.1", "198.51.100.2"):  # dos IPs bloqueadas llenan el limitador
            assert (await _login(c, ip)).status_code == 401
            assert (await _login(c, ip)).status_code == 429
            assert (await _mfa(c, ip)).status_code == 429
            assert (await c.post("/auth/refrescar", headers=_ip(ip))).status_code in (401, 429)
        login = await _login(c, "203.0.113.50")
        mfa = await _mfa(c, "203.0.113.51")
        refresco = await c.post("/auth/refrescar", headers=_ip("203.0.113.52"))
        cliente.contrasena_correcta = True
        dueno = await _login(c, "203.0.113.53")
    assert login.status_code == 401
    assert mfa.status_code == 401
    assert refresco.status_code == 401  # sin cookie de refresco; no es un 429
    assert dueno.status_code == 200


def _cookie_de(app, email, emitida, password=MALA):
    c = app.state.auth.cookies
    huella = c.huella_credencial(email, password)
    return f"{c.dispositivo}={int(emitida)}.{huella}.{c._sello_dispositivo(email, huella, int(emitida))}"


@pytest.mark.parametrize(
    "caso",
    ["otro_email", "no_ascii", "vieja", "futura", "sin_fecha", "numero_enorme", "firma_no_ascii", "vacia"],
)
async def test_una_cookie_de_dispositivo_invalida_no_da_carril_y_nunca_da_500(caso):
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=5, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    c0 = app.state.auth.cookies
    ahora = c0.reloj()
    nombre = c0.dispositivo
    cookies = {
        "otro_email": _cookie_de(app, "otro@ejemplo.test", ahora),
        "no_ascii": f"{nombre}=\u00e9\u00f1.\u00fc\u00e9",
        "vieja": _cookie_de(app, CRED["email"], ahora - 91 * 24 * 3600),
        "futura": _cookie_de(app, CRED["email"], ahora + 3600),
        "sin_fecha": f"{nombre}=abc",
        "numero_enorme": f"{nombre}={'9' * 400}.ab",
        "firma_no_ascii": f"{nombre}={int(ahora)}.\u00e9\u00e9\u00e9",
        "vacia": f"{nombre}=",
    }
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        cliente.intentos_login = 0
        estados = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}", cookie=cookies[caso]) for i in range(50)))
    codigos = [r.status_code for r in estados]
    assert 500 not in codigos
    assert codigos.count(401) == 6  # solo caben los de la fila: no hubo carril


async def test_una_cookie_de_dispositivo_vigente_si_da_carril():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=5, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    cookie = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj() - 80 * 24 * 3600, DUENO)
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        estados = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}", clave=DUENO, cookie=cookie) for i in range(5)))
    assert [r.status_code for r in estados] == [200] * 5


async def test_tras_cambiar_la_contrasena_la_cookie_anterior_no_da_carril_pero_el_dueno_entra_por_la_fila():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=5, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    nueva = "la-nueva-del-dueno-456"
    cookie_vieja = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj(), DUENO)  # emitida antes del cambio
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        cliente.contrasena_correcta = True
        entra = await _login(c, "203.0.113.200", clave=nueva, cookie=cookie_vieja)  # hace fila: la fila tiene lugar
        cliente.contrasena_correcta = False
        cliente.intentos_login = 0
        con_cookie = await asyncio.gather(
            *(_login(c, f"192.0.2.{i + 1}", clave=MALA, cookie=cookie_vieja) for i in range(50))
        )
    assert entra.status_code == 200
    # Sin carril: solo caben los turnos que quedan en la fila (6 menos el del dueño).
    assert [r.status_code for r in con_cookie].count(401) == 5


async def test_una_cookie_valida_con_una_contrasena_equivocada_no_da_carril():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=5, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    cookie = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj(), DUENO)
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        cliente.intentos_login = 0
        estados = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}", cookie=cookie) for i in range(50)))
    assert [r.status_code for r in estados].count(401) == 6  # solo los turnos de la fila


async def test_agotado_el_tope_del_carril_la_correcta_con_la_misma_cookie_recibe_429_con_la_fila_llena():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=50, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    cookie = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj(), DUENO)
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        # Con el carril entero, la correcta entra aunque la fila esté llena de incorrectas.
        antes = await _login(c, "192.0.2.250", clave=DUENO, cookie=cookie)
        # Un atacante con la cookie prueba contraseñas desde muchas IPs: gastan el tope del carril (5) y la fila (6).
        for i in range(30):
            await _login(c, f"192.0.2.{i + 1}", cookie=cookie)
        cliente.intentos_login = 0
        despues = await _login(c, "192.0.2.251", clave=DUENO, cookie=cookie)
    assert antes.status_code == 200
    assert despues.status_code == 429 and cliente.intentos_login == 0  # sin carril, y la fila está llena


async def test_con_la_fila_llena_desde_antes_las_incorrectas_con_cookie_agotan_el_carril_y_la_correcta_da_429():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=50, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    cookie = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj(), DUENO)
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        for i in range(10):  # primero se llena la fila, sin cookie
            await _login(c, f"198.51.101.{i + 1}")
        # Ahora, con la fila llena, incorrectas con la cookie desde IPs distintas: todas 429, y gastan el carril.
        incorrectas = [(await _login(c, f"192.0.2.{i + 1}", cookie=cookie)).status_code for i in range(10)]
        cliente.intentos_login = 0
        correcta = await _login(c, "192.0.2.250", clave=DUENO, cookie=cookie)
    assert incorrectas == [429] * 10
    assert correcta.status_code == 429 and cliente.intentos_login == 0


async def test_lo_mismo_para_la_clave_conocida_con_el_tope_por_email_e_ip_mayor_que_el_del_carril():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=50, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    huella = app.state.auth.cookies.huella_credencial(CRED["email"], DUENO)
    app.state.auth.claves_conocidas.agregar(f"{CRED['email']}|203.0.113.7", huella)
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        for i in range(10):
            await _login(c, f"198.51.101.{i + 1}")
        incorrectas = [(await _login(c, "203.0.113.7")).status_code for _ in range(10)]
        cliente.intentos_login = 0
        correcta = await _login(c, "203.0.113.7", clave=DUENO)
    assert incorrectas == [429] * 10
    assert correcta.status_code == 429 and cliente.intentos_login == 0


async def test_una_falla_del_proveedor_no_gasta_el_carril_del_dueno():
    app, cliente = _app(por_email=50, distribuido=2, header="cf-connecting-ip")
    cookie = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj(), DUENO)
    cliente.proveedor_caido = True
    async with _http(app) as c:
        caidos = [(await _login(c, f"192.0.2.{i + 1}", clave=DUENO, cookie=cookie)).status_code for i in range(10)]
        cliente.proveedor_caido = False
        ok = await _login(c, "192.0.2.250", clave=DUENO, cookie=cookie)
    assert caidos == [502] * 10 and ok.status_code == 200


async def test_agotado_el_tope_de_la_clave_conocida_la_correcta_desde_esa_ip_recibe_429_con_la_fila_llena():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=50, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    huella = app.state.auth.cookies.huella_credencial(CRED["email"], DUENO)
    app.state.auth.claves_conocidas.agregar(f"{CRED['email']}|203.0.113.7", huella)
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        for _ in range(30):  # alguien que comparte la IP del dueño prueba contraseñas
            await _login(c, "203.0.113.7")
        cliente.intentos_login = 0
        despues = await _login(c, "203.0.113.7", clave=DUENO)
    assert despues.status_code == 429 and cliente.intentos_login == 0


async def test_un_rechazo_por_el_tope_de_email_e_ip_no_gasta_el_carril_del_dueno():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=2, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    cookie = _cookie_de(app, CRED["email"], app.state.auth.cookies.reloj(), DUENO)
    async with _http(app) as c:
        for _ in range(2):  # llenan el umbral distribuido y, desde una IP, el tope por (email, IP)
            await _login(c, "198.51.100.1")
        for _ in range(10):  # el dueño reintenta la correcta desde esa IP bloqueada: 429 sin gastar el carril
            r = await _login(c, "198.51.100.1", clave=DUENO, cookie=cookie)
            assert r.status_code == 429
        for i in range(10):
            await _login(c, f"192.0.2.{i + 1}")  # llenan la fila
        cliente.intentos_login = 0
        desde_otra = await _login(c, "203.0.113.9", clave=DUENO, cookie=cookie)
    assert desde_otra.status_code == 200


async def test_el_rechazo_de_la_fila_gasta_el_tope_por_email_e_ip_del_dueno():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=5, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    clave = f"{CRED['email']}|203.0.113.7"
    huella = app.state.auth.cookies.huella_credencial(CRED["email"], DUENO)
    app.state.auth.claves_conocidas.agregar(clave, huella)  # el dueño ya había entrado desde esta IP
    async with _http(app) as c:
        for i in range(2):
            await _login(c, f"198.51.100.{i + 1}")
        cliente.intentos_login = 0
        # Alguien que comparte la IP del dueño y no sabe la contraseña, con la fila llena.
        estados = await asyncio.gather(*(_login(c, "203.0.113.7") for _ in range(30)))
    assert cliente.intentos_login <= 5  # el tope por (email, IP) no se devolvió con los rechazos de la fila
    assert [r.status_code for r in estados].count(429) >= 25
    assert not app.state.auth.por_email.consultar(clave).permitido


async def test_el_atacante_no_gana_el_carril_del_dueno_con_contrasenas_incorrectas():
    ritmo = RitmoPorClave(0.05, 0.25, reloj=lambda: 0.0)
    app, cliente = _app(por_email=5, distribuido=2, ritmo=ritmo, header="cf-connecting-ip")
    async with _http(app) as c:
        for i in range(2):  # fallos desde varias IPs: ninguna queda como conocida
            await _login(c, f"198.51.100.{i + 1}")
        cliente.intentos_login = 0
        estados = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}") for i in range(50)))
    assert [r.status_code for r in estados].count(401) == 6 and cliente.intentos_login == 6


async def test_con_el_limitador_por_email_lleno_de_bloqueos_el_login_no_se_corta_para_todos():
    app, cliente = _app(por_email=1, distribuido=20, max_claves_email=2, header="cf-connecting-ip")
    async with _http(app) as c:
        cliente.contrasena_correcta = True
        assert (await _login(c, "203.0.113.7")).status_code == 200  # el dueño ya es conocido
        cliente.contrasena_correcta = False
        for ip in ("198.51.100.1", "198.51.100.2"):  # dos claves bloqueadas llenan el limitador
            assert (await _login(c, ip)).status_code == 401
            assert (await _login(c, ip)).status_code == 429
        cliente.contrasena_correcta = True
        nuevo = await _login(c, "203.0.113.99")  # un dueño desde una IP nueva: no hay lugar, pero entra
        conocido = await _login(c, "203.0.113.7")
        cliente.contrasena_correcta = False
        # La fuerza bruta contra el email sigue acotada por el tope distribuido (20) y su fila.
        rs = await asyncio.gather(*(_login(c, f"192.0.2.{i + 1}") for i in range(100)))
    assert nuevo.status_code == 200 and conocido.status_code == 200
    assert 429 in [r.status_code for r in rs]


async def test_la_demora_no_rechaza_al_dueno_aunque_pase_el_umbral_distribuido():
    app, cliente = _app(distribuido=3, header="cf-connecting-ip")
    async with _http(app) as c:
        for i in range(4):
            await _login(c, f"198.51.100.{i + 1}")
        r = await _login(c, "203.0.113.7", clave=DUENO)
    assert r.status_code == 200


async def test_los_pedidos_a_la_vez_no_pasan_el_tope_por_email_e_ip():
    app, cliente = _app(por_email=3, header="cf-connecting-ip")
    async with _http(app) as c:
        estados = await asyncio.gather(*(_login(c, "198.51.100.9") for _ in range(50)))
    assert [r.status_code for r in estados].count(401) == 3
    assert cliente.intentos_login == 3


async def test_un_error_del_proveedor_no_gasta_el_tope_del_login():
    app, cliente = _app(por_email=1, distribuido=1, header="cf-connecting-ip")
    cliente.proveedor_caido = True
    async with _http(app) as c:
        caidos = [(await _login(c, "198.51.100.9")).status_code for _ in range(5)]
        cliente.proveedor_caido = False
        cliente.contrasena_correcta = True
        ok = await _login(c, "198.51.100.9")
    assert caidos == [502] * 5 and ok.status_code == 200


async def test_un_login_correcto_no_gasta_el_tope():
    app, cliente = _app(por_email=1, header="cf-connecting-ip")
    cliente.contrasena_correcta = True
    async with _http(app) as c:
        estados = [(await _login(c, "198.51.100.9")).status_code for _ in range(5)]
    assert estados == [200] * 5


async def test_login_con_email_raro_no_da_500_ni_comparte_clave():
    app, _ = _app(por_email=1, header="cf-connecting-ip")
    async with _http(app) as c:
        for email in ("a|b@x.co", "a@x.co|198.51.100.1"):
            assert (
                await c.post(
                    "/auth/login", json={**CRED, "password": MALA, "email": email}, headers=_ip("198.51.100.1")
                )
            ).status_code == 401
        vacio = await c.post("/auth/login", json={**CRED, "password": MALA, "email": ""}, headers=_ip("198.51.100.1"))
    assert vacio.status_code == 422


# ------------------------------------------------------------------------------------------------ mfa


async def test_cien_codigos_contra_el_mismo_factor_desde_ips_distintas_se_frenan():
    app, cliente = _app(mfa=5, header="cf-connecting-ip")
    estados = []
    async with _http(app) as c:
        for i in range(100):
            estados.append((await _mfa(c, f"198.51.100.{i + 1}")).status_code)
    assert estados[:5] == [401] * 5
    assert estados[5:] == [429] * 95
    assert cliente.intentos_totp == 5


async def test_las_ips_de_un_mismo_64_no_dan_un_contador_nuevo_a_cada_direccion():
    app, cliente = _app(mfa=10_000, por_ip=3, header="cf-connecting-ip")
    estados = []
    async with _http(app) as c:
        for i in range(20):
            estados.append((await _mfa(c, f"2001:db8:1:2::{i + 1:x}")).status_code)
    assert estados.count(429) == 17
    assert cliente.intentos_totp == 3


async def test_agotar_el_tope_de_la_cuenta_cierra_la_sesion_y_deja_el_evento_sin_datos_personales():
    app, cliente = _app(mfa=2, header="cf-connecting-ip")
    with capturar_eventos() as capturados:
        async with _http(app) as c:
            await _mfa(c, "198.51.100.1")
            await _mfa(c, "198.51.100.2")
            r = await _mfa(c, "198.51.100.3")
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert cliente.cerradas == ["acc-1"]
    fallidos = capturados.de("mfa_fallido")
    assert [e["motivo"] for e in fallidos] == ["codigo_mfa_invalido", "codigo_mfa_invalido", "limite_cuenta"]
    for e in fallidos:
        sin_datos_personales(e, "198.51.100", str(USUARIO))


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


async def test_un_error_del_proveedor_no_gasta_el_tope_del_codigo():
    app, cliente = _app(mfa=1, header="cf-connecting-ip")
    cliente.proveedor_caido = True
    async with _http(app) as c:
        caidos = [(await _mfa(c, "198.51.100.1")).status_code for _ in range(5)]
        cliente.proveedor_caido = False
        mal = await _mfa(c, "198.51.100.1")
        agotado = await _mfa(c, "198.51.100.1")
    assert caidos == [502] * 5
    assert mal.status_code == 401 and agotado.status_code == 429
