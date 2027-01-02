"""Revocación del refresh_token en Google al desconectar un calendario, y scope mínimo pedido."""

import json
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from platform_secrets import Secreto

from platform_calendar import ErrorApiCalendar, ErrorRedCalendar, crear_calendario
from platform_calendar.google import SCOPE, URL_REVOCACION

PROF = uuid.uuid4()


async def _conectado(config, almacen, google):
    refresh = "refresco-" + uuid.uuid4().hex
    integ = await almacen.guardar_profesional(PROF, {}, Secreto(json.dumps({"refresh_token": refresh})))
    return crear_calendario(config, almacen, google.cliente()), integ, refresh


def _revocaciones(google):
    return [p for p in google.pedidos if p[1] == URL_REVOCACION]


def test_el_unico_acceso_que_se_pide_es_el_de_eventos(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    url = servicio.url_autorizacion(uuid.uuid4(), PROF, uuid.uuid4())
    assert parse_qs(urlsplit(url).query)["scope"] == ["openid https://www.googleapis.com/auth/calendar.events"]
    assert SCOPE.split() == ["openid", "https://www.googleapis.com/auth/calendar.events"]


def test_la_url_de_revocacion_es_la_de_google():
    assert URL_REVOCACION == "https://oauth2.googleapis.com/revoke"


async def test_lee_el_credencial_de_renovacion_de_la_integracion(config, almacen, google):
    servicio, integ, refresh = await _conectado(config, almacen, google)
    token = await servicio.credencial_de_renovacion_de(integ)
    assert token is not None and token.revelar() == refresh
    assert refresh not in repr(token)
    assert google.pedidos == []


async def test_sin_credenciales_legibles_no_hay_refresh_token(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    assert await servicio.credencial_de_renovacion_de(uuid.uuid4()) is None  # integración inexistente
    integ = await almacen.guardar_profesional(PROF, {}, Secreto("no-es-json"))
    assert await servicio.credencial_de_renovacion_de(integ) is None  # credenciales ilegibles
    assert google.pedidos == []


async def test_revoca_el_refresh_token_en_google(config, almacen, google):
    servicio, _, refresh = await _conectado(config, almacen, google)
    await servicio.revocar_credencial(Secreto(refresh))
    pedidos = _revocaciones(google)
    assert len(pedidos) == 1 and pedidos[0][0] == "POST"
    assert parse_qs(pedidos[0][3]) == {"token": [refresh]}


async def test_la_revocacion_no_necesita_que_la_integracion_exista(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    await servicio.revocar_credencial(Secreto("rt-ya-borrado"))
    assert len(_revocaciones(google)) == 1


async def test_fallo_de_red_levanta_error_de_red_sin_filtrar_el_token(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    google.revocacion_status = None
    with pytest.raises(ErrorRedCalendar) as e:
        await servicio.revocar_credencial(Secreto("rt-secreto"))
    assert "rt-secreto" not in str(e.value) and e.value.__cause__ is None


@pytest.mark.parametrize("status", [400, 401, 500, 503])
async def test_respuesta_de_error_de_google_levanta_error_de_api(config, almacen, google, status):
    servicio = crear_calendario(config, almacen, google.cliente())
    google.revocacion_status = status
    with pytest.raises(ErrorApiCalendar) as e:
        await servicio.revocar_credencial(Secreto("rt-secreto"))
    assert e.value.status == status and "rt-secreto" not in str(e.value)


async def test_timeout_de_google_es_error_de_red(config, almacen):
    def lento(request):
        raise httpx.ReadTimeout("lento", request=request)

    servicio = crear_calendario(config, almacen, httpx.AsyncClient(transport=httpx.MockTransport(lento)))
    with pytest.raises(ErrorRedCalendar):
        await servicio.revocar_credencial(Secreto("rt-x"))


async def test_descartar_token_sigue_disponible_para_olvidar_el_acceso_cacheado(config, almacen, google):
    servicio, integ, _ = await _conectado(config, almacen, google)
    await servicio.token_de_acceso(integ)
    assert integ in servicio._tokens
    servicio.descartar_token(integ)
    assert integ not in servicio._tokens
