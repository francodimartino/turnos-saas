"""Supabase Auth falla, tarda, redirige o devuelve basura: siempre un error propio con mensaje genérico.

Nunca un éxito por una respuesta que no es un 200 de verdad (una redirección con una sesión en el cuerpo, por
ejemplo), ni una excepción de httpx sin traducir, ni el contenido de lo que contestó Supabase en el mensaje.
"""

import json
import secrets
import uuid

import httpx
import pytest

from turnos_supabase_proxy import AuthNoDisponible, ClienteSupabaseAuth, ErrorSupabaseAuth

URL = "https://proyecto.supabase.co"
ANON = secrets.token_urlsafe(24)
FUGA = "contenido-interno-" + secrets.token_hex(4)
FACTOR = str(uuid.uuid4())
SESION = {
    "access_token": "a-" + secrets.token_hex(8),
    "refresh_token": "r-" + secrets.token_hex(8),
    "expires_in": 3600,
    "user": {"factors": []},
}
METADATOS = {"Location": "https://169.254.169.254/latest/meta-data/"}


def _cliente(handler) -> ClienteSupabaseAuth:
    return ClienteSupabaseAuth(URL, ANON, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _lanza(error: BaseException):
    def handler(_request):
        raise error

    return handler


OPERACIONES = {
    "login": lambda c: c.login_password("a@ejemplo.test", "clave-de-prueba"),
    "refrescar": lambda c: c.refrescar("r-" + secrets.token_hex(4)),
    "factores": lambda c: c.factores_verificados("a-" + secrets.token_hex(4)),
    "enrolar": lambda c: c.enrolar_totp("a-" + secrets.token_hex(4), "Turnos"),
    "verificar": lambda c: c.verificar_totp("a-" + secrets.token_hex(4), FACTOR, "123456"),
    "invitacion": lambda c: c.aceptar_invitacion("h-" + secrets.token_hex(4), "clave-de-prueba"),
    "email_de_la_cuenta": lambda c: c.email_de_la_cuenta("a-" + secrets.token_hex(4)),
    "confirmar_contrasena": lambda c: c.confirmar_contrasena("a@ejemplo.test", "clave-de-prueba"),
    "cambiar_contrasena": lambda c: c.cambiar_contrasena("a-" + secrets.token_hex(4), "clave-de-prueba"),
    "cerrar_otras_sesiones": lambda c: c.cerrar_otras_sesiones("a-" + secrets.token_hex(4)),
    "pedir_recuperacion": lambda c: c.pedir_recuperacion("a@ejemplo.test"),
    "canjear_recuperacion": lambda c: c.canjear_recuperacion("h-" + secrets.token_hex(4)),
}

FALLAS = {
    "500": lambda r: httpx.Response(500, text=FUGA),
    "502": lambda r: httpx.Response(502),
    "503": lambda r: httpx.Response(503, headers={"Retry-After": "9999"}),
    "redireccion_con_sesion": lambda r: httpx.Response(302, headers=METADATOS, json=SESION),
    "200_vacio": lambda r: httpx.Response(200, content=b""),
    "200_no_es_json": lambda r: httpx.Response(200, content=b"<html>" + FUGA.encode()),
    "200_bytes_basura": lambda r: httpx.Response(200, content=b"\xff\xfe\x00"),
    "200_lista": lambda r: httpx.Response(200, content=json.dumps([SESION]).encode()),
    "200_nulo": lambda r: httpx.Response(200, content=b"null"),
    "200_sin_tokens": lambda r: httpx.Response(200, json={"user": {}}),
    "200_tokens_numericos": lambda r: httpx.Response(200, json={**SESION, "access_token": 12345}),
    "200_expira_negativo": lambda r: httpx.Response(200, json={**SESION, "expires_in": -1}),
    "200_expira_texto": lambda r: httpx.Response(200, json={**SESION, "expires_in": "mucho"}),
    "timeout_de_conexion": _lanza(httpx.ConnectTimeout("sin respuesta " + FUGA)),
    "timeout_de_lectura": _lanza(httpx.ReadTimeout("lento")),
    "sin_red": _lanza(httpx.ConnectError(FUGA)),
    "protocolo_roto": _lanza(httpx.RemoteProtocolError("cortado")),
    "demasiadas_redirecciones": _lanza(httpx.TooManyRedirects("muchas")),
}
# Estas combinaciones tienen un camino legítimo con ese estado (por ejemplo, un 200 que sí es una sesión para `factores`
# no aplica): se excluyen solo las que de verdad pueden terminar bien con esa respuesta.
LEGITIMAS = {("factores", "200_sin_tokens"), ("factores", "200_tokens_numericos"), ("factores", "200_expira_negativo"),
             ("factores", "200_expira_texto")}  # fmt: skip
# Cerrar las otras sesiones termina bien con cualquier 200 (no devuelve nada que haya que leer); cambiar la contraseña,
# con un 200 que sea un objeto (el usuario actualizado).
LEGITIMAS |= {("cerrar_otras_sesiones", f) for f in FALLAS if f.startswith("200_")}
# Pedir el email de recuperación tampoco devuelve nada que leer.
LEGITIMAS |= {("pedir_recuperacion", f) for f in FALLAS if f.startswith("200_")}
LEGITIMAS |= {
    ("cambiar_contrasena", f)
    for f in ("200_sin_tokens", "200_tokens_numericos", "200_expira_negativo", "200_expira_texto")
}


COMBINACIONES = [(o, f) for o in sorted(OPERACIONES) for f in sorted(FALLAS) if (o, f) not in LEGITIMAS]


@pytest.mark.parametrize(("operacion", "falla"), COMBINACIONES)
async def test_toda_falla_es_un_error_propio_sin_el_contenido_de_supabase(operacion, falla):
    cliente = _cliente(FALLAS[falla])
    with pytest.raises(ErrorSupabaseAuth) as e:
        await OPERACIONES[operacion](cliente)
    assert FUGA not in str(e.value) and FUGA not in e.value.mensaje
    assert ANON not in str(e.value)
    assert 400 <= e.value.status_http < 600 and e.value.codigo


@pytest.mark.parametrize(
    "operacion", ["login", "refrescar", "enrolar", "verificar", "invitacion", "canjear_recuperacion"]
)
async def test_una_redireccion_no_se_sigue_ni_se_toma_por_exito(operacion):
    destinos: list[str] = []

    def handler(request):
        destinos.append(request.url.host)
        return httpx.Response(302, headers=METADATOS, json=SESION)

    with pytest.raises(AuthNoDisponible):
        await OPERACIONES[operacion](_cliente(handler))
    assert set(destinos) == {"proyecto.supabase.co"}


async def test_el_cierre_de_sesion_nunca_lanza_aunque_supabase_falle():
    for falla in FALLAS.values():
        await _cliente(falla).cerrar_sesion("a-" + secrets.token_hex(4))


# --- Cambiar la contraseña y cerrar las otras sesiones ------------------------------------------------------------


def _respondiendo(estado: int, cuerpo=None, registro: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if registro is not None:
            registro.append(request)
        return httpx.Response(estado, json=cuerpo) if cuerpo is not None else httpx.Response(estado)

    return handler


async def test_cerrar_otras_sesiones_pide_el_alcance_otras_y_usa_el_token_de_quien_lo_pide():
    visto: list[httpx.Request] = []
    acceso = "a-" + secrets.token_hex(4)
    await _cliente(_respondiendo(204, registro=visto)).cerrar_otras_sesiones(acceso)
    [pedido] = visto
    assert (pedido.method, pedido.url.path, pedido.url.params["scope"]) == ("POST", "/auth/v1/logout", "others")
    assert pedido.headers["authorization"] == f"Bearer {acceso}"


@pytest.mark.parametrize("falla", ["500", "502", "503", "timeout_de_conexion", "sin_red", "protocolo_roto"])
async def test_si_no_se_pueden_cerrar_las_otras_sesiones_el_error_lo_dice(falla):
    from turnos_supabase_proxy import SesionesNoCerradas

    with pytest.raises(SesionesNoCerradas) as e:
        await _cliente(FALLAS[falla]).cerrar_otras_sesiones("a-" + secrets.token_hex(4))
    assert e.value.codigo == "sesiones_no_cerradas" and FUGA not in str(e.value)


async def test_un_429_al_cerrar_las_otras_sesiones_tambien_es_sesiones_no_cerradas():
    from turnos_supabase_proxy import SesionesNoCerradas

    with pytest.raises(SesionesNoCerradas):
        await _cliente(_respondiendo(429, {})).cerrar_otras_sesiones("a-" + secrets.token_hex(4))


@pytest.mark.parametrize(
    ("estado", "cuerpo", "error"),
    [
        (422, {"error_code": "same_password"}, "contrasena_igual_a_la_actual"),
        (422, {"error_code": "weak_password"}, "contrasena_debil"),
        (400, {"error_code": "weak_password"}, "contrasena_debil"),
        (401, {}, "no_autenticado"),
        (403, {}, "no_autenticado"),
        (400, {"error_code": "otra_cosa"}, "auth_no_disponible"),
    ],
)
async def test_cambiar_la_contrasena_traduce_el_rechazo_de_supabase(estado, cuerpo, error):
    with pytest.raises(ErrorSupabaseAuth) as e:
        await _cliente(_respondiendo(estado, cuerpo)).cambiar_contrasena("a-" + secrets.token_hex(4), "clave-nueva")
    assert e.value.codigo == error


async def test_cambiar_la_contrasena_manda_solo_la_nueva_con_el_token_de_la_cuenta():
    visto: list[httpx.Request] = []
    acceso, nueva = "a-" + secrets.token_hex(4), "N-" + secrets.token_urlsafe(12)
    await _cliente(_respondiendo(200, {"id": FACTOR}, visto)).cambiar_contrasena(acceso, nueva)
    [pedido] = visto
    assert (pedido.method, pedido.url.path) == ("PUT", "/auth/v1/user")
    assert json.loads(pedido.content) == {"password": nueva}
    assert pedido.headers["authorization"] == f"Bearer {acceso}"


async def test_confirmar_la_contrasena_cierra_la_sesion_de_prueba_y_si_es_mala_no_abre_ninguna():
    visto: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        visto.append(request)
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json=SESION)
        return httpx.Response(204)

    await _cliente(handler).confirmar_contrasena("a@ejemplo.test", "clave-de-prueba")
    assert [(r.method, r.url.path) for r in visto] == [("POST", "/auth/v1/token"), ("POST", "/auth/v1/logout")]
    assert visto[1].headers["authorization"] == f"Bearer {SESION['access_token']}"

    from turnos_supabase_proxy import CredencialesInvalidas

    visto.clear()
    with pytest.raises(CredencialesInvalidas):
        await _cliente(_respondiendo(400, {"error": "invalid_grant"}, visto)).confirmar_contrasena("a@b.co", "x")
    assert [r.url.path for r in visto] == ["/auth/v1/token"]


async def test_el_email_de_la_cuenta_sale_de_get_user():
    visto: list[httpx.Request] = []
    email = await _cliente(_respondiendo(200, {"email": "ana@ejemplo.test"}, visto)).email_de_la_cuenta("a-" + "1")
    assert email == "ana@ejemplo.test" and (visto[0].method, visto[0].url.path) == ("GET", "/auth/v1/user")
