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


COMBINACIONES = [(o, f) for o in sorted(OPERACIONES) for f in sorted(FALLAS) if (o, f) not in LEGITIMAS]


@pytest.mark.parametrize(("operacion", "falla"), COMBINACIONES)
async def test_toda_falla_es_un_error_propio_sin_el_contenido_de_supabase(operacion, falla):
    cliente = _cliente(FALLAS[falla])
    with pytest.raises(ErrorSupabaseAuth) as e:
        await OPERACIONES[operacion](cliente)
    assert FUGA not in str(e.value) and FUGA not in e.value.mensaje
    assert ANON not in str(e.value)
    assert 400 <= e.value.status_http < 600 and e.value.codigo


@pytest.mark.parametrize("operacion", ["login", "refrescar", "enrolar", "verificar", "invitacion"])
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
