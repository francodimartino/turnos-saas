"""Recuperar la contraseña olvidada del panel: pedir el enlace y fijar la contraseña nueva, con Supabase simulado."""

import json
import uuid
from urllib.parse import parse_qs

import httpx
import pytest
from turnos_email import ErrorEmail
from turnos_observabilidad.eventos_seguridad import ActorEvento, TipoIdentidad, actor_id_de
from turnos_observabilidad.testing import apariciones, capturar_eventos, sin_datos_personales
from turnos_proteccion_login import VerificadorTurnstile
from turnos_supabase_proxy.cliente import para_gotrue

from dashboard_backend.tests.soporte import (
    ORIGEN,
    SupabaseSimulado,
    app_de_prueba,
    config_prueba,
    http,
    sesion_json,
    token,
)

CABECERAS = {"Origin": ORIGEN}
EMAIL = "marina.lopez@ejemplo.test"
FUERTE = "una frase larga y unica 58"
CON_EMAIL = "marina.lopez2026!"
CON_NEGOCIO = "peluqueria marisol 2026"
FACTOR = str(uuid.uuid4())
FACTOR_VERIFICADO = {"id": FACTOR, "factor_type": "totp", "status": "verified"}

SOLICITAR = "/auth/recuperar"
CONFIRMAR = "/auth/recuperar/confirmar"


class CorreoFalso:
    def __init__(self, falla=False):
        self.enviados: list[tuple[str, str, str]] = []
        self.falla = falla

    async def enviar(self, destino, asunto, texto, **_):
        if self.falla:
            raise ErrorEmail(estado_http=500)
        self.enviados.append((destino, asunto, texto))

    async def cerrar(self):
        return None


class Escenario:
    def __init__(self, *, factores=(), tenant=True, config=None, turnstile=None, user_id=None, supabase=None):
        self.supabase = supabase or SupabaseSimulado()
        self.user_id = user_id or uuid.uuid4()
        self.tenant_id = uuid.uuid4() if tenant else None
        # Con un `session_id` UUID, como los de Supabase: es lo que permite anotar la sesión como cerrada.
        self.acceso = token(
            user_id=self.user_id, tenant_id=self.tenant_id, is_owner=bool(factores), session_id=str(uuid.uuid4())
        )
        sesion = sesion_json(access=self.acceso, factores=factores)
        self.supabase.responder("POST", "/auth/v1/recover", 200, {})
        self.supabase.responder("POST", "/auth/v1/verify", 200, sesion)
        self.usuario = {"id": str(self.user_id), "email": EMAIL, "factors": list(factores)}
        self.supabase.responder("GET", "/auth/v1/user", 200, self.usuario)
        self.supabase.responder("PUT", "/auth/v1/user", 200, self.usuario)
        self.supabase.responder("POST", "/auth/v1/logout", 204)
        self.app, _, self.pool = app_de_prueba(supabase=self.supabase, config=config, verificador_turnstile=turnstile)
        self.pool.conn.negocios = [self.tenant_id] if tenant else []
        self.correo = CorreoFalso()
        self.app.state.cliente_email = self.correo

    def llamadas(self, metodo, ruta):
        return [r for r in self.supabase.llamadas if r.method == metodo and r.url.path == f"/auth/v1{ruta}"]


async def _post(c, ruta, cuerpo):
    return await c.post(ruta, json=cuerpo, headers=CABECERAS)


def _confirmacion(**cambios):
    return {"token_hash": "hash-del-enlace", "password": FUERTE, **cambios}


# --- Pedir el enlace ---


async def test_pedir_el_enlace_dispara_el_email_de_supabase():
    e = Escenario()
    async with http(e.app) as c:
        r = await _post(c, SOLICITAR, {"email": "  Marina.Lopez@Ejemplo.test "})

    assert r.status_code == 202 and r.json() == {"enviado": True}
    assert r.headers["Cache-Control"] == "no-store"
    (pedido,) = e.llamadas("POST", "/recover")
    assert b"marina.lopez@ejemplo.test" in pedido.content


@pytest.mark.parametrize("estado", [200, 400, 404, 422, 429, 500])
async def test_la_respuesta_es_identica_haga_lo_que_haga_supabase(estado):
    """Sin enumeración: una cuenta que no existe, un límite o una caída del proveedor se ven igual que el éxito."""
    e = Escenario()
    e.supabase.responder("POST", "/auth/v1/recover", estado, {"msg": "detalle"})
    async with http(e.app) as c:
        r = await _post(c, SOLICITAR, {"email": EMAIL})

    assert (r.status_code, r.json()) == (202, {"enviado": True})


async def test_con_la_red_caida_tambien_responde_igual_y_deja_el_evento():
    e = Escenario()
    e.supabase.fallar_red("POST", "/auth/v1/recover")
    with capturar_eventos() as eventos:
        async with http(e.app) as c:
            r = await _post(c, SOLICITAR, {"email": EMAIL})

    assert (r.status_code, r.json()) == (202, {"enviado": True})
    (fallo,) = eventos.de("fallo_integracion")
    sin_datos_personales(fallo, EMAIL)


async def test_un_error_inesperado_al_pedir_no_es_un_500():
    e = Escenario()

    async def explota(_email):
        raise RuntimeError(EMAIL)

    e.app.state.auth.cliente.pedir_recuperacion = explota
    async with http(e.app) as c:
        r = await _post(c, SOLICITAR, {"email": EMAIL})

    assert r.status_code == 202


async def test_responde_antes_de_hablar_con_supabase():
    """El tiempo de respuesta no depende de la cuenta: Supabase se llama después de mandar la respuesta."""
    orden: list[str] = []

    class Registrador(SupabaseSimulado):
        def _atender(self, request):
            orden.append("proveedor")
            return super()._atender(request)

    e = Escenario(supabase=Registrador())

    async def envuelta(scope, receive, send):
        async def anotar(mensaje):
            if mensaje["type"] == "http.response.body" and not mensaje.get("more_body"):
                orden.append("respuesta")
            await send(mensaje)

        await e.app(scope, receive, anotar)

    envuelta.state = e.app.state  # el cliente de pruebas lee de ahí las cookies para completar la de actividad
    async with http(envuelta) as c:
        await _post(c, SOLICITAR, {"email": EMAIL})

    assert orden == ["respuesta", "proveedor"]


@pytest.mark.parametrize("email", ["sin-arroba", "@x.com", "a@", "con espacio@x.com", ""])
async def test_un_email_mal_formado_se_rechaza(email):
    e = Escenario()
    async with http(e.app) as c:
        r = await _post(c, SOLICITAR, {"email": email})

    assert r.status_code == 422
    assert not e.supabase.llamadas


async def test_tope_por_email_igual_exista_o_no():
    e = Escenario()
    async with http(e.app) as c:
        estados = [(await _post(c, SOLICITAR, {"email": EMAIL})).status_code for _ in range(3)]
        bloqueado = await _post(c, SOLICITAR, {"email": EMAIL.upper()})
        otro = await _post(c, SOLICITAR, {"email": "nadie@ejemplo.test"})

    assert estados == [202, 202, 202]
    assert bloqueado.status_code == 429 and bloqueado.json()["detail"]["codigo"] == "demasiadas_solicitudes"
    assert int(bloqueado.headers["Retry-After"]) > 0
    assert otro.status_code == 202
    assert len(e.llamadas("POST", "/recover")) == 4


async def test_tope_por_ip():
    e = Escenario()
    tope = e.app.state.auth.por_ip
    async with http(e.app) as c:
        estados = [
            (await _post(c, SOLICITAR, {"email": f"persona{i}@ejemplo.test"})).status_code
            for i in range(tope._limite + 1)
        ]

    assert estados[-1] == 429
    assert estados[:-1] == [202] * tope._limite


class _Cloudflare:
    def __init__(self, respuesta):
        self.pedidos = []
        self.respuesta = respuesta
        self.verificador = VerificadorTurnstile("secreto-de-prueba", transport=httpx.MockTransport(self._atender))

    def _atender(self, request):
        self.pedidos.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json=self.respuesta)


@pytest.mark.parametrize(
    ("ruta", "cuerpo", "accion"),
    [
        (SOLICITAR, {"email": EMAIL}, "recuperar_contrasena"),
        (CONFIRMAR, _confirmacion(), "nueva_contrasena"),
    ],
)
async def test_cada_formulario_exige_turnstile_con_su_propia_action(ruta, cuerpo, accion):
    ajena = _Cloudflare({"success": True, "action": "login"})
    e = Escenario(turnstile=ajena.verificador)
    async with http(e.app) as c:
        sin_token = await _post(c, ruta, cuerpo)
        de_otro_formulario = await _post(c, ruta, {**cuerpo, "turnstile_token": "t"})
    assert sin_token.json()["detail"]["codigo"] == "turnstile_invalido"
    assert de_otro_formulario.status_code == 400
    assert not e.supabase.llamadas

    propia = _Cloudflare({"success": True, "action": accion})
    e = Escenario(turnstile=propia.verificador)
    async with http(e.app) as c:
        r = await _post(c, ruta, {**cuerpo, "turnstile_token": "t"})
    assert r.status_code in (200, 202)


# --- Fijar la contraseña nueva -------------------------------------------------------------------------------------


async def test_fijar_la_contrasena_cierra_las_sesiones_audita_y_avisa():
    e = Escenario()
    with capturar_eventos() as eventos:
        async with http(e.app) as c:
            r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 200, r.text
    assert r.json() == {"contrasena_cambiada": True, "otras_sesiones_cerradas": True}
    (canje,) = e.llamadas("POST", "/verify")
    assert b'"recovery"' in canje.content and b"hash-del-enlace" in canje.content
    (cambio,) = e.llamadas("PUT", "/user")
    assert FUERTE.encode() in cambio.content
    assert [r.url.params["scope"] for r in e.llamadas("POST", "/logout")] == ["others", "local"]
    (fila,) = e.pool.conn.auditoria
    assert "auth_password_recovered" in fila
    assert EMAIL not in str(fila) and FUERTE not in str(fila)
    assert [d for d, _, _ in e.correo.enviados] == [EMAIL]
    assert FUERTE not in e.correo.enviados[0][2]
    (cambio_evento,) = eventos.de("cambio_credenciales")
    assert cambio_evento["resultado"] == "ok"
    sin_datos_personales(cambio_evento, EMAIL, FUERTE)
    # No queda ninguna sesión abierta en este navegador: hay que ingresar (y pasar por el segundo factor).
    assert not [v for v in r.headers.get_list("set-cookie") if "Max-Age=0" not in v]
    # El access token de la sesión de recuperación deja de valer aunque no haya vencido.
    async with http(e.app) as c:
        despues = await c.get("/auth/sesion", headers={"Authorization": f"Bearer {e.acceso}"})
    assert despues.status_code == 401


@pytest.mark.parametrize(
    "password",
    [
        "corta",
        "password1234!",
        "aaaaaaaaaaaaaaaa",
        "1234567890123456",
        "qwertyuiopasdfghjkl",
        "una frase demasiado larga " * 5,
    ],
)
async def test_una_contrasena_debil_no_gasta_el_enlace(password):
    e = Escenario()
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion(password=password))

    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert "12 caracteres" in r.json()["detail"]["mensaje"]
    assert not e.supabase.llamadas


async def test_una_frase_larga_con_enie_vale_y_viaja_reducida_a_supabase():
    """Más de 72 bytes (el límite de bcrypt) no se rechaza: se reduce igual que en el ingreso y el cambio."""
    frase = "el ñandú corrió por el cañadón añejo y después durmió bajo un jacarandá"
    assert len(frase) <= 128 and len(frase.encode()) > 72
    e = Escenario()
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion(password=frase))

    assert r.status_code == 200, r.text
    (cambio,) = e.llamadas("PUT", "/user")
    assert json.loads(cambio.content) == {"password": para_gotrue(frase)}


def _llenar_la_fila(app, email):
    """La fila contra la fuerza bruta repartida, sin turnos libres: solo entra quien tiene carril."""
    auth = app.state.auth
    while auth.por_email_distribuido.intentar(email).permitido:
        pass
    auth.ritmo_email.reservar = lambda _clave: None


async def test_tras_recuperar_ni_el_navegador_ni_la_ip_conocidos_dan_carril_a_la_credencial_nueva():
    """El carril del ingreso (cookie de dispositivo y clave conocida) va atado a la contraseña con la que se ganó."""
    e = Escenario()
    e.supabase.responder("POST", "/auth/v1/token", 200, sesion_json(access=e.acceso))
    anterior = {"email": EMAIL, "password": "la clave anterior de marina"}
    async with http(e.app) as c:
        assert (await _post(c, "/auth/login", anterior)).status_code == 200
        assert e.app.state.auth.cookies.dispositivo in c.cookies
        _llenar_la_fila(e.app, EMAIL)
        antes = await _post(c, "/auth/login", anterior)
        cambio = await _post(c, CONFIRMAR, _confirmacion())
        assert e.app.state.auth.cookies.dispositivo in c.cookies  # la cookie sigue ahí, pero ya no sirve
        despues = await _post(c, "/auth/login", {"email": EMAIL, "password": FUERTE})

    assert antes.status_code == 200
    assert cambio.status_code == 200, cambio.text
    assert despues.status_code == 429 and despues.json()["detail"]["codigo"] == "demasiados_intentos"
    assert len(e.llamadas("POST", "/token")) == 2


async def test_una_contrasena_con_el_email_se_rechaza_y_se_puede_reintentar():
    e = Escenario()
    async with http(e.app) as c:
        primero = await _post(c, CONFIRMAR, _confirmacion(password=CON_EMAIL))
        assert primero.status_code == 422 and primero.json()["detail"]["codigo"] == "contrasena_debil"
        assert "email" in primero.json()["detail"]["mensaje"]
        assert not e.llamadas("PUT", "/user")
        (cookie,) = primero.headers.get_list("set-cookie")
        assert cookie.startswith("__Host-dash_recuperacion=")
        for atributo in ("HttpOnly", "Secure", "Path=/;", "SameSite=strict"):
            assert atributo in cookie + ";"
        assert "Domain" not in cookie
        segundo = await _post(c, CONFIRMAR, _confirmacion())

    assert segundo.status_code == 200, segundo.text
    assert len(e.llamadas("POST", "/verify")) == 1  # el enlace ya estaba gastado: se usó la sesión guardada


async def test_la_sesion_guardada_de_otro_enlace_no_sirve():
    """Un `token_hash` ajeno en el mismo navegador no aprovecha la recuperación a medias de otra persona."""
    e = Escenario()
    async with http(e.app) as c:
        await _post(c, CONFIRMAR, _confirmacion(password=CON_EMAIL))
        e.supabase.responder("POST", "/auth/v1/verify", 403, {"error_code": "otp_expired"})
        r = await _post(c, CONFIRMAR, _confirmacion(token_hash="hash-de-otra-persona"))

    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "enlace_invalido"
    assert not e.llamadas("PUT", "/user")


@pytest.mark.parametrize("estado", [400, 401, 403, 404, 422])
async def test_enlace_vencido_reutilizado_o_ajeno(estado):
    e = Escenario()
    e.supabase.responder("POST", "/auth/v1/verify", estado, {"error_code": "otp_expired"})
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "enlace_invalido"
    assert not e.llamadas("PUT", "/user")


@pytest.mark.parametrize(
    ("metodo", "ruta"), [("POST", "/auth/v1/verify"), ("GET", "/auth/v1/user"), ("PUT", "/auth/v1/user")]
)
@pytest.mark.parametrize("falla", ["red", 500, 429])
async def test_con_el_proveedor_caido_nunca_responde_500(metodo, ruta, falla):
    e = Escenario()
    if falla == "red":
        e.supabase.fallar_red(metodo, ruta)
    else:
        e.supabase.responder(metodo, ruta, falla, {})
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == (429 if falla == 429 else 502), r.text
    assert r.json()["detail"]["codigo"] in ("auth_no_disponible", "demasiados_intentos")
    # Si el enlace ya se canjeó, queda la sesión para reintentar.
    if metodo != "POST":
        assert any(v.startswith("__Host-dash_recuperacion=") for v in r.headers.get_list("set-cookie"))


async def test_si_no_se_pueden_cerrar_las_otras_sesiones_lo_dice():
    e = Escenario()
    e.supabase.responder("POST", "/auth/v1/logout", 500, {})
    with capturar_eventos() as eventos:
        async with http(e.app) as c:
            r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 200
    assert r.json() == {"contrasena_cambiada": True, "otras_sesiones_cerradas": False}
    assert e.correo.enviados
    cambio, sin_cerrar = eventos.de("cambio_credenciales")
    assert (cambio["resultado"], cambio["motivo"]) == ("ok", "contrasena_recuperada")
    assert (sin_cerrar["resultado"], sin_cerrar["motivo"]) == ("fallido", "sesiones_no_cerradas")
    assert sin_cerrar.get("tenant_id") is None  # es un evento de la cuenta
    sin_datos_personales(sin_cerrar, EMAIL, FUERTE)


async def test_si_el_aviso_no_sale_el_cambio_queda_hecho():
    e = Escenario()
    e.correo.falla = True
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 200


async def test_reintentar_con_la_contrasena_ya_fijada_termina_bien():
    """Si Supabase aplicó el cambio pero la respuesta se perdió, el reintento cierra las sesiones y avisa."""
    e = Escenario()
    e.supabase.responder("PUT", "/auth/v1/user", 422, {"error_code": "same_password"})
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 200
    assert [x.url.params["scope"] for x in e.llamadas("POST", "/logout")] == ["others", "local"]


async def test_sin_negocio_cambia_igual_y_no_audita():
    e = Escenario(tenant=False)
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 200
    assert not e.pool.conn.auditoria


async def test_el_nombre_del_negocio_no_puede_ser_la_contrasena_aunque_el_token_no_diga_cual_es():
    e = Escenario()
    e.pool.conn.nombre_negocio = "Peluquería Marisol"
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion(password=CON_NEGOCIO))

    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "contrasena_debil"
    assert not e.llamadas("PUT", "/user")


async def test_con_varios_negocios_cambia_igual_y_queda_auditado_en_cada_uno():
    e = Escenario()
    e.pool.conn.negocios = [e.tenant_id, uuid.uuid4()]
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 200, r.text
    assert e.llamadas("PUT", "/user")
    assert [fila[0] for fila in e.pool.conn.auditoria] == ["auth_password_recovered"] * 2


# --- Con segundo factor ---


def _con_factor(**kw):
    e = Escenario(factores=(FACTOR_VERIFICADO,), **kw)
    aal2 = token(user_id=e.user_id, tenant_id=e.tenant_id, is_owner=True, aal="aal2")
    e.supabase.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    e.supabase.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=aal2))
    e.aal2 = aal2
    return e


async def test_con_segundo_factor_el_email_solo_no_alcanza():
    e = _con_factor()
    async with http(e.app) as c:
        sin_codigo = await _post(c, CONFIRMAR, _confirmacion())
        assert sin_codigo.status_code == 422
        assert sin_codigo.json()["detail"]["codigo"] == "codigo_mfa_requerido"
        assert not e.llamadas("PUT", "/user")
        con_codigo = await _post(c, CONFIRMAR, _confirmacion(codigo="123456"))

    assert con_codigo.status_code == 200, con_codigo.text
    (cambio,) = e.llamadas("PUT", "/user")
    assert cambio.headers["Authorization"] == f"Bearer {e.aal2}"
    assert len(e.llamadas("POST", "/verify")) == 1


async def test_un_codigo_incorrecto_no_cambia_la_contrasena_y_tiene_tope():
    e = _con_factor()
    e.supabase.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 422, {})
    tope = e.app.state.auth.por_cuenta_mfa._limite
    async with http(e.app) as c:
        respuestas = [await _post(c, CONFIRMAR, _confirmacion(codigo="000000")) for _ in range(tope)]
        agotado = await _post(c, CONFIRMAR, _confirmacion(codigo="000000"))

    assert {(r.status_code, r.json()["detail"]["codigo"]) for r in respuestas} == {(401, "codigo_mfa_invalido")}
    # Código propio: la pantalla lo distingue del tope por IP, porque este enlace ya no sirve.
    assert (agotado.status_code, agotado.json()["detail"]["codigo"]) == (429, "demasiados_codigos")
    assert not e.llamadas("PUT", "/user")


def _codigo_incorrecto(e):
    e.supabase.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 422, {})


async def test_un_codigo_incorrecto_deja_el_evento_y_la_auditoria_como_en_el_ingreso():
    e = _con_factor()
    _codigo_incorrecto(e)
    with capturar_eventos() as eventos:
        async with http(e.app) as c:
            r = await _post(c, CONFIRMAR, _confirmacion(codigo="987654"))

    assert r.status_code == 401
    (fallo,) = eventos.de("mfa_fallido")
    assert (fallo["motivo"], fallo.get("tenant_id")) == ("codigo_mfa_invalido", None)
    assert fallo["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, e.user_id))
    sin_datos_personales(fallo, EMAIL, FUERTE, FACTOR)
    assert apariciones("987654", fallo) == []
    (fila,) = e.pool.conn.auditoria
    assert "auth_mfa_failed" in fila and "codigo_mfa_invalido" in str(fila)
    assert str(e.tenant_id) in str(fila) or str(e.user_id) in str(fila)
    assert apariciones("987654", fila) == []
    assert FACTOR not in str(fila) and EMAIL not in str(fila)


async def test_al_agotar_el_tope_cierra_la_sesion_canjeada_borra_la_cookie_y_dice_que_cuenta_es():
    e = _con_factor()
    _codigo_incorrecto(e)
    tope = e.app.state.auth.por_cuenta_mfa._limite
    with capturar_eventos() as eventos:
        async with http(e.app) as c:
            for _ in range(tope):
                await _post(c, CONFIRMAR, _confirmacion(codigo="000000"))
            assert e.app.state.auth.cookies.recuperacion in c.cookies
            assert not e.llamadas("POST", "/logout")
            agotado = await _post(c, CONFIRMAR, _confirmacion(codigo="000000"))
            assert e.app.state.auth.cookies.recuperacion not in c.cookies

    assert agotado.status_code == 429 and int(agotado.headers["Retry-After"]) > 0
    (cierre,) = e.llamadas("POST", "/logout")
    assert cierre.headers["Authorization"] == f"Bearer {e.acceso}"
    *incorrectos, limite = eventos.de("mfa_fallido")
    assert len(incorrectos) == tope
    assert (limite["motivo"], limite.get("tenant_id")) == ("limite_cuenta", None)
    assert limite["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, e.user_id))
    sin_datos_personales(limite, EMAIL, FUERTE)
    # Como en el ingreso: se audita cada código rechazado; el pedido que ya no llega a probarse solo deja el evento.
    assert len(e.pool.conn.auditoria) == tope


async def _verificar_en_el_ingreso(c, e):
    return await c.post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "000000"},
        headers={**CABECERAS, "Authorization": f"Bearer {e.acceso}"},
    )


@pytest.mark.parametrize("primero", ["ingreso", "recuperacion"])
async def test_el_contador_de_codigos_es_el_mismo_en_el_ingreso_y_en_la_recuperacion(primero):
    """Los intentos gastados por un camino no dejan intentos nuevos por el otro."""
    e = _con_factor()
    _codigo_incorrecto(e)
    tope = e.app.state.auth.por_cuenta_mfa._limite

    async def ingreso(c):
        return await _verificar_en_el_ingreso(c, e)

    async def recuperacion(c):
        return await _post(c, CONFIRMAR, _confirmacion(codigo="000000"))

    gastar, probar = (ingreso, recuperacion) if primero == "ingreso" else (recuperacion, ingreso)
    async with http(e.app) as c:
        gastados = [(await gastar(c)).status_code for _ in range(tope)]
    async with http(e.app) as c:
        despues = await probar(c)

    assert gastados == [401] * tope
    esperado = "demasiados_codigos" if probar is recuperacion else "demasiados_intentos"
    assert despues.status_code == 429 and despues.json()["detail"]["codigo"] == esperado
    assert len(e.llamadas("POST", f"/factors/{FACTOR}/verify")) == tope


def _romper_el_factor(e, paso, falla):
    ruta = f"/auth/v1/factors/{FACTOR}/{paso}"
    if falla == "red":
        e.supabase.fallar_red("POST", ruta)
    else:
        e.supabase.responder("POST", ruta, falla, {"msg": "detalle interno"})


@pytest.mark.parametrize("falla", ["red", 500, 429])
@pytest.mark.parametrize("paso", ["challenge", "verify"])
async def test_con_el_factor_caido_no_responde_500_ni_cambia_la_contrasena_y_se_puede_reintentar(paso, falla):
    e = _con_factor()
    _romper_el_factor(e, paso, falla)
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion(codigo="123456"))
        assert e.app.state.auth.cookies.recuperacion in c.cookies

    assert r.status_code == (429 if falla == 429 else 502), r.text
    assert "detalle interno" not in r.text
    assert not e.llamadas("PUT", "/user")


@pytest.mark.parametrize("falla", ["red", 500, 429])
@pytest.mark.parametrize("paso", ["challenge", "verify"])
async def test_una_caida_del_factor_no_gasta_el_tope_de_codigos(paso, falla):
    e = _con_factor()
    bien = dict(e.supabase.rutas)
    _romper_el_factor(e, paso, falla)
    tope = e.app.state.auth.por_cuenta_mfa._limite
    async with http(e.app) as c:
        caidos = [(await _post(c, CONFIRMAR, _confirmacion(codigo="123456"))).status_code for _ in range(tope + 2)]
        e.supabase.rutas.update(bien)
        r = await _post(c, CONFIRMAR, _confirmacion(codigo="123456"))

    assert caidos == [429 if falla == 429 else 502] * (tope + 2)
    assert r.status_code == 200, r.text
    assert len(e.llamadas("POST", "/verify")) == 1  # siempre la misma sesión de recuperación: un solo enlace


async def test_con_una_sesion_vencida_en_el_navegador_la_recuperacion_funciona_igual():
    """La pestaña del formulario abierta mientras vence la sesión: estas rutas no dependen de ella."""
    e = Escenario()
    # Cookie de acceso sin la de actividad: una sesión que ya no vale.
    cabeceras = {**CABECERAS, "Cookie": f"{e.app.state.auth.cookies.acceso}={e.acceso}"}
    async with http(e.app, completar_actividad=False) as c:
        pedido = await c.post(SOLICITAR, json={"email": EMAIL}, headers=cabeceras)
        cambio = await c.post(CONFIRMAR, json=_confirmacion(), headers=cabeceras)

    assert pedido.status_code == 202, pedido.text
    assert cambio.status_code == 200, cambio.text


async def test_una_sesion_guardada_que_ya_no_sirve_se_descarta():
    e = Escenario()
    e.supabase.responder("GET", "/auth/v1/user", 401, {})
    async with http(e.app) as c:
        r = await _post(c, CONFIRMAR, _confirmacion())

    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "enlace_invalido"


async def test_tope_por_ip_al_fijar():
    e = Escenario(config=config_prueba())
    tope = e.app.state.auth.por_ip._limite
    e.supabase.responder("POST", "/auth/v1/verify", 403, {})
    async with http(e.app) as c:
        estados = [(await _post(c, CONFIRMAR, _confirmacion())).status_code for _ in range(tope + 1)]

    assert estados[-1] == 429
    assert len(e.llamadas("POST", "/verify")) == tope


@pytest.mark.parametrize("ruta", [SOLICITAR, CONFIRMAR])
async def test_desde_otro_origen_se_rechaza(ruta):
    e = Escenario()
    async with http(e.app) as c:
        r = await c.post(ruta, json=_confirmacion(email=EMAIL), headers={"Origin": "https://otro.ejemplo.test"})

    assert r.status_code == 403
    assert not e.supabase.llamadas


# --- El caso de la invitación con la contraseña rechazada ---


async def test_quien_gasto_la_invitacion_con_una_contrasena_rechazada_recupera_el_acceso():
    """El canje consume el enlace; pasados 15 minutos u otro navegador no queda cookie: el acceso vuelve por acá."""
    e = Escenario()
    e.supabase.responder("PUT", "/auth/v1/user", 422, {"error_code": "weak_password"})
    async with http(e.app) as c:
        invitacion = await _post(c, "/auth/invitacion/aceptar", {"token_hash": "invitacion", "password": FUERTE})
    assert invitacion.status_code == 422

    async with http(e.app) as otro_navegador:
        e.supabase.responder("POST", "/auth/v1/verify", 403, {"error_code": "otp_expired"})
        gastada = await _post(
            otro_navegador, "/auth/invitacion/aceptar", {"token_hash": "invitacion", "password": FUERTE}
        )
        assert gastada.json()["detail"]["codigo"] == "invitacion_invalida"

        e.supabase.responder("POST", "/auth/v1/verify", 200, sesion_json(access=e.acceso))
        e.supabase.responder("PUT", "/auth/v1/user", 200, e.usuario)
        pedido = await _post(otro_navegador, SOLICITAR, {"email": EMAIL})
        fijada = await _post(otro_navegador, CONFIRMAR, _confirmacion(token_hash="recuperacion"))

    assert pedido.status_code == 202
    assert fijada.status_code == 200, fijada.text
