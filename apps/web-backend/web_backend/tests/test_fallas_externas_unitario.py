"""Turnstile, Resend y la base fallan, tardan o devuelven basura: la respuesta es la segura y no revela nada interno.

Segura quiere decir: el captcha o el envío que no se pueden confirmar rechazan el pedido (nunca dejan pasar), la
respuesta es un error de dominio con su código (400 o 503, jamás un 500) y el cuerpo no trae trazas, SQL, hosts,
secretos ni el contenido de lo que contestó el servicio externo. Las respuestas se simulan con `httpx.MockTransport`
sobre los clientes reales, así que también queda probado que no se siguen redirecciones.
"""

import asyncio
import json
import secrets

import asyncpg
import httpx
import pytest
from turnos_email import ClienteEmail
from turnos_proteccion_login import VerificadorTurnstile

from web_backend import externos
from web_backend.tests.soporte import ORIGEN, app_de_prueba, config_prueba, http

EMAIL = "ana.perez@ejemplo.test"
IP = "203.0.113.10"
SECRETO_DEL_SERVICIO = secrets.token_urlsafe(16)
PRUEBA_DE_FUGA = "contenido-interno-" + secrets.token_hex(4)
PROHIBIDO_EN_EL_CUERPO = (
    "Traceback",
    'File "',
    "asyncpg",
    "select ",
    "insert ",
    "pg_catalog",
    "cloudflare",
    "resend",
    "supabase.co",
    "169.254",
    PRUEBA_DE_FUGA,
    SECRETO_DEL_SERVICIO,
    EMAIL,
)


async def _pedir(app):
    token = "captcha-" + secrets.token_hex(4)
    return await http(app).post(
        "/negocios/sol/codigos",
        json={"email": EMAIL, "turnstile_token": token},
        headers={"CF-Connecting-IP": IP, "Origin": ORIGEN},
    )


def _cuerpo_seguro(r: httpx.Response) -> None:
    for fragmento in PROHIBIDO_EN_EL_CUERPO:
        assert fragmento.lower() not in r.text.lower(), fragmento
    cuerpo = r.json()
    assert set(cuerpo) == {"detail"} and cuerpo["detail"]["codigo"] and cuerpo["detail"]["mensaje"]


def _turnstile(handler) -> VerificadorTurnstile:
    return VerificadorTurnstile(SECRETO_DEL_SERVICIO, httpx.MockTransport(handler), reutilizar_cliente=True)


def _correo(handler) -> ClienteEmail:
    async def sin_espera(_segundos):
        return None

    return ClienteEmail(config_prueba().email, transporte=httpx.MockTransport(handler), dormir=sin_espera)


def _lanza(error: BaseException):
    def handler(_request):
        raise error

    return handler


def _json(estado: int, cuerpo) -> httpx.Response:
    return httpx.Response(estado, content=json.dumps(cuerpo).encode(), headers={"content-type": "application/json"})


class _Colgado(httpx.AsyncBaseTransport):
    """Transporte que no contesta nunca: lo corta el plazo del cliente o el de la ruta."""

    async def handle_async_request(self, request):
        await asyncio.sleep(30)
        raise AssertionError("no debía contestar")


METADATOS = {"Location": "https://169.254.169.254/latest/meta-data/"}
CAPTCHA_RECHAZADO = (400, "turnstile_invalido")
CAPTCHA_CAIDO = (503, "turnstile_no_disponible")


@pytest.mark.parametrize(
    ("respuesta", "esperado"),
    [
        # Falla del servicio o respuesta que no es una verificación: nunca un visto bueno.
        (lambda r: httpx.Response(500, text=PRUEBA_DE_FUGA), CAPTCHA_CAIDO),
        (lambda r: httpx.Response(503), CAPTCHA_CAIDO),
        (lambda r: _json(403, {"success": True}), CAPTCHA_CAIDO),  # un 4xx con success no vale
        (lambda r: _json(401, {"success": True}), CAPTCHA_CAIDO),
        (lambda r: _json(429, {"success": True}), CAPTCHA_CAIDO),
        (lambda r: httpx.Response(302, headers=METADATOS), CAPTCHA_CAIDO),  # no se sigue la redirección
        (lambda r: httpx.Response(200, content=b""), CAPTCHA_CAIDO),
        (lambda r: httpx.Response(200, content=b"<html>" + PRUEBA_DE_FUGA.encode()), CAPTCHA_CAIDO),
        (lambda r: httpx.Response(200, content=b"\xff\xfe\x00basura"), CAPTCHA_CAIDO),
        (lambda r: httpx.Response(200, content=b"[" * 100_000), CAPTCHA_CAIDO),  # anidado que desborda el parser
        (lambda r: httpx.Response(200, content=b"x" * 2_000_000), CAPTCHA_CAIDO),
        # Respuesta legible pero que no dice que el token es bueno: el captcha se rechaza.
        (lambda r: _json(200, {"success": False, "error-codes": [PRUEBA_DE_FUGA]}), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, []), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, None), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, "true"), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, {}), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, {"success": "true"}), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, {"success": 1}), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, {"success": None}), CAPTCHA_RECHAZADO),
        (lambda r: _json(200, {"Success": True}), CAPTCHA_RECHAZADO),
        # Fallas de red y de protocolo.
        (_lanza(httpx.ConnectTimeout("sin respuesta")), CAPTCHA_CAIDO),
        (_lanza(httpx.ReadTimeout("lento")), CAPTCHA_CAIDO),
        (_lanza(httpx.ConnectError("no resuelve " + PRUEBA_DE_FUGA)), CAPTCHA_CAIDO),
        (_lanza(httpx.RemoteProtocolError("cortado")), CAPTCHA_CAIDO),
        (_lanza(httpx.TooManyRedirects("muchas")), CAPTCHA_CAIDO),
    ],
)
async def test_si_turnstile_falla_o_devuelve_basura_el_pedido_se_rechaza(respuesta, esperado):
    app, pool = app_de_prueba()
    app.state.turnstile = _turnstile(respuesta)
    r = await _pedir(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == esperado
    _cuerpo_seguro(r)
    assert pool.conn.acceso.codigos == [] and app.state.cliente_email.enviados == []
    await app.state.turnstile.cerrar()


async def test_un_turnstile_que_levanta_una_falla_imprevista_tambien_rechaza_con_503():
    app, pool = app_de_prueba()
    app.state.turnstile.error = RuntimeError("select * from tabla_interna -- " + PRUEBA_DE_FUGA)
    r = await _pedir(app)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    _cuerpo_seguro(r)
    assert pool.conn.acceso.codigos == [] and app.state.cliente_email.enviados == []


async def test_un_captcha_invalido_no_consulta_la_base_ni_manda_nada():
    app, pool = app_de_prueba()
    app.state.turnstile.valido = False
    r = await _pedir(app)
    assert r.status_code == 400
    _cuerpo_seguro(r)
    assert pool.conn.acceso.codigos == [] and app.state.cliente_email.enviados == []


async def test_el_captcha_cuelga_para_siempre_y_el_pedido_se_corta(monkeypatch):
    monkeypatch.setattr(externos, "TIMEOUT_CAPTCHA_SEG", 0.05)
    app, pool = app_de_prueba()
    app.state.turnstile = VerificadorTurnstile(SECRETO_DEL_SERVICIO, _Colgado(), reutilizar_cliente=True)
    r = await _pedir(app)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    _cuerpo_seguro(r)
    assert pool.conn.acceso.codigos == []
    await app.state.turnstile.cerrar()


ENVIO_CAIDO = (503, "envio_no_disponible")


@pytest.mark.parametrize(
    "respuesta",
    [
        lambda r: httpx.Response(500, text="select * from " + PRUEBA_DE_FUGA),
        lambda r: httpx.Response(502),
        lambda r: httpx.Response(503, headers={"Retry-After": "999999"}),
        lambda r: httpx.Response(429, headers={"Retry-After": "no-es-un-numero"}),
        lambda r: httpx.Response(429, headers={"Retry-After": "-5"}),
        lambda r: httpx.Response(401, text=PRUEBA_DE_FUGA),
        lambda r: httpx.Response(403),
        lambda r: httpx.Response(422, text=PRUEBA_DE_FUGA),
        lambda r: httpx.Response(302, headers=METADATOS),  # no se sigue la redirección
        _lanza(httpx.ConnectTimeout("sin respuesta")),
        _lanza(httpx.ReadTimeout("lento")),
        _lanza(httpx.ConnectError(PRUEBA_DE_FUGA)),
        _lanza(httpx.RemoteProtocolError("cortado")),
        _lanza(RuntimeError("falla imprevista " + PRUEBA_DE_FUGA)),
    ],
)
async def test_si_resend_falla_el_pedido_da_503_y_el_codigo_no_se_activa(respuesta):
    app, pool = app_de_prueba()
    app.state.cliente_email = _correo(respuesta)
    r = await _pedir(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == ENVIO_CAIDO
    _cuerpo_seguro(r)
    assert all(not fila["activado"] for fila in pool.conn.acceso.codigos)
    await app.state.cliente_email.cerrar()


async def test_resend_que_no_contesta_a_tiempo_corta_el_envio_con_503():
    app, pool = app_de_prueba()
    cfg = config_prueba().email
    chico = type(cfg)(**{**cfg.__dict__, "timeout_total": 0.05, "timeout_conexion": 0.05, "max_reintentos": 0})
    app.state.cliente_email = ClienteEmail(chico, transporte=_Colgado())
    r = await _pedir(app)
    assert (r.status_code, r.json()["detail"]["codigo"]) == ENVIO_CAIDO
    _cuerpo_seguro(r)
    assert all(not fila["activado"] for fila in pool.conn.acceso.codigos)
    await app.state.cliente_email.cerrar()


async def test_resend_no_recibe_redirecciones_ni_hosts_distintos_al_configurado():
    vistos: list[str] = []

    def handler(request):
        vistos.append(str(request.url))
        return httpx.Response(302, headers=METADATOS)

    app, _ = app_de_prueba()
    app.state.cliente_email = _correo(handler)
    await _pedir(app)
    assert vistos
    assert all(u.startswith("https://api.resend.com/") for u in vistos)
    await app.state.cliente_email.cerrar()


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.PostgresError("syntax error en: select * from public.end_customers where email = '" + EMAIL + "'"),
        asyncpg.InterfaceError("connection is closed"),
        asyncpg.InsufficientPrivilegeError("permission denied for table notification_outbox"),
        asyncpg.QueryCanceledError("canceling statement due to statement timeout"),
        asyncpg.TooManyConnectionsError("sorry, too many clients already"),
        ConnectionResetError("reset por " + PRUEBA_DE_FUGA),
        OSError("no hay ruta al host"),
        TimeoutError(),
    ],
)
async def test_si_la_base_falla_el_cliente_recibe_503_con_codigo_y_sin_detalle(error):
    app, pool = app_de_prueba()
    pool.conn.error = error
    pedido = {"headers": {"CF-Connecting-IP": IP, "Origin": ORIGEN}}
    respuestas = [
        await http(app).get("/negocios/sol", **pedido),
        await http(app).post("/negocios/sol/codigos", json={"email": EMAIL, "turnstile_token": "t"}, **pedido),
    ]
    for r in respuestas:
        assert r.status_code == 503, (r.status_code, r.text)
        _cuerpo_seguro(r)
        for fragmento in ("permission denied", "notification_outbox", "statement timeout", "too many clients"):
            assert fragmento not in r.text


async def test_si_no_hay_conexion_en_el_pool_el_cliente_recibe_503_sin_detalle():
    app, pool = app_de_prueba()
    pool.error_al_adquirir = asyncpg.InterfaceError("pool is closing")
    r = await http(app).get("/negocios/sol", headers={"Origin": ORIGEN})
    assert r.status_code == 503
    _cuerpo_seguro(r)
    assert "pool" not in r.text.lower()
