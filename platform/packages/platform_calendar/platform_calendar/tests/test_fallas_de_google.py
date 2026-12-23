"""Google falla, tarda, redirige o devuelve basura: siempre un error de calendario, sin filtrar su contenido.

Los pedidos solo salen a hosts de Google, y una redirección (por ejemplo hacia la dirección de metadatos de la nube)
no se sigue ni se toma por un éxito.
"""

import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from platform_secrets import Secreto

from platform_calendar import ErrorApiCalendar, ErrorCalendar, ErrorOAuth, EventoCalendario, crear_calendario
from platform_calendar.errores import ErrorRedCalendar

PROFESIONAL = uuid.uuid4()
INICIO = datetime(2030, 3, 4, 13, 0, tzinfo=timezone.utc)  # noqa: UP017
HOSTS_DE_GOOGLE = {"oauth2.googleapis.com", "www.googleapis.com", "accounts.google.com"}
METADATOS = {"Location": "https://169.254.169.254/latest/meta-data/"}
FUGA = "contenido-interno-" + secrets.token_hex(4)


def _evento() -> EventoCalendario:
    return EventoCalendario(titulo="t", descripcion="d", inicio=INICIO, fin=INICIO + timedelta(minutes=30))


async def _preparar(config, almacen, calendario_responde):
    """Servicio con el token de acceso ya en regla: lo que falla es la Calendar API o el endpoint de tokens."""
    vistos: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "at-" + secrets.token_hex(4), "expires_in": 3600})
        return calendario_responde(request)

    await almacen.guardar_profesional(
        PROFESIONAL, {"calendar_id": "primary"}, Secreto(json.dumps({"refresh_token": "rt-" + secrets.token_hex(8)}))
    )
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return crear_calendario(config, almacen, cliente), vistos


def _lanza(error: BaseException):
    def handler(_request):
        raise error

    return handler


@pytest.mark.parametrize("estado", [300, 301, 302, 303, 307, 308])
async def test_una_redireccion_de_la_calendar_api_no_se_sigue_ni_vale_como_exito(config, almacen, estado):
    servicio, vistos = await _preparar(
        config, almacen, lambda r: httpx.Response(estado, headers=METADATOS, json={"id": "evento-falso"})
    )
    with pytest.raises(ErrorApiCalendar) as e:
        await servicio.sincronizar_evento(PROFESIONAL, _evento())
    assert e.value.status == estado
    assert all(r.url.host in HOSTS_DE_GOOGLE for r in vistos)


@pytest.mark.parametrize("estado", [204, 400, 401, 403, 404, 429, 500, 502, 503])
async def test_un_estado_de_error_o_inesperado_de_la_calendar_api_es_un_error_de_calendario(config, almacen, estado):
    servicio, _ = await _preparar(config, almacen, lambda r: httpx.Response(estado, text=FUGA))
    with pytest.raises(ErrorCalendar) as e:
        await servicio.sincronizar_evento(PROFESIONAL, _evento())
    assert FUGA not in str(e.value)


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("sin respuesta " + FUGA),
        httpx.ReadTimeout("lento"),
        httpx.ConnectError("no resuelve"),
        httpx.RemoteProtocolError("cortado"),
        httpx.TooManyRedirects("muchas"),
    ],
)
async def test_una_falla_de_red_con_la_calendar_api_es_un_error_de_red_sin_el_detalle(config, almacen, error):
    servicio, _ = await _preparar(config, almacen, _lanza(error))
    with pytest.raises(ErrorRedCalendar) as e:
        await servicio.sincronizar_evento(PROFESIONAL, _evento())
    assert FUGA not in str(e.value)


@pytest.mark.parametrize("estado", [302, 307, 429, 500, 503, 200])
async def test_un_estado_que_no_es_un_exito_del_endpoint_de_tokens_es_un_error_de_oauth(config, almacen, estado):
    await almacen.guardar_profesional(
        PROFESIONAL, {"calendar_id": "primary"}, Secreto(json.dumps({"refresh_token": "rt-" + secrets.token_hex(8)}))
    )
    visto: list[str] = []

    def handler(request):
        visto.append(request.url.host)
        cuerpo = {"access_token": 1} if estado == 200 else {"access_token": "at", "expires_in": 3600}
        return httpx.Response(estado, headers=METADATOS if 300 <= estado < 400 else {}, json=cuerpo)

    servicio = crear_calendario(config, almacen, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    integracion = almacen.por_profesional[PROFESIONAL]
    with pytest.raises(ErrorOAuth):
        await servicio.token_de_acceso(integracion)
    assert visto == ["oauth2.googleapis.com"]  # no se siguió ninguna redirección
    assert integracion not in servicio._tokens


@pytest.mark.parametrize(
    "error", [httpx.ConnectTimeout("lento"), httpx.ReadTimeout("lento"), httpx.RemoteProtocolError("cortado")]
)
async def test_una_falla_de_red_con_el_endpoint_de_tokens_es_un_error_de_red(config, almacen, error):
    await almacen.guardar_profesional(
        PROFESIONAL, {"calendar_id": "primary"}, Secreto(json.dumps({"refresh_token": "rt-" + secrets.token_hex(8)}))
    )
    servicio = crear_calendario(config, almacen, httpx.AsyncClient(transport=httpx.MockTransport(_lanza(error))))
    with pytest.raises(ErrorRedCalendar):
        await servicio.token_de_acceso(almacen.por_profesional[PROFESIONAL])
