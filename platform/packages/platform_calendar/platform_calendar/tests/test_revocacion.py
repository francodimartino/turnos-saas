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


def test_el_scope_pedido_es_solo_eventos(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    url = servicio.url_autorizacion(uuid.uuid4(), PROF, uuid.uuid4())
    assert parse_qs(urlsplit(url).query)["scope"] == ["https://www.googleapis.com/auth/calendar.events"]
    assert SCOPE == "https://www.googleapis.com/auth/calendar.events"


def test_la_url_de_revocacion_es_la_de_google():
    assert URL_REVOCACION == "https://oauth2.googleapis.com/revoke"


async def test_revoca_el_refresh_token_en_google(config, almacen, google):
    servicio, integ, refresh = await _conectado(config, almacen, google)
    assert await servicio.revocar_acceso(integ) is True
    pedidos = _revocaciones(google)
    assert len(pedidos) == 1 and pedidos[0][0] == "POST"
    assert parse_qs(pedidos[0][3]) == {"token": [refresh]}


async def test_revocar_descarta_el_token_de_acceso_cacheado(config, almacen, google):
    servicio, integ, _ = await _conectado(config, almacen, google)
    await servicio.token_de_acceso(integ)
    assert integ in servicio._tokens
    await servicio.revocar_acceso(integ)
    assert integ not in servicio._tokens


async def test_sin_credenciales_no_hay_nada_que_revocar(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    assert await servicio.revocar_acceso(uuid.uuid4()) is False  # integración inexistente
    integ = await almacen.guardar_profesional(PROF, {}, Secreto("no-es-json"))
    assert await servicio.revocar_acceso(integ) is False  # credenciales ilegibles
    assert _revocaciones(google) == []


async def test_fallo_de_red_levanta_error_de_red_sin_filtrar_el_token(config, almacen, google):
    servicio, integ, refresh = await _conectado(config, almacen, google)
    google.revocacion_status = None
    with pytest.raises(ErrorRedCalendar) as e:
        await servicio.revocar_acceso(integ)
    assert refresh not in str(e.value) and e.value.__cause__ is None


@pytest.mark.parametrize("status", [400, 401, 500, 503])
async def test_respuesta_de_error_de_google_levanta_error_de_api(config, almacen, google, status):
    servicio, integ, refresh = await _conectado(config, almacen, google)
    google.revocacion_status = status
    with pytest.raises(ErrorApiCalendar) as e:
        await servicio.revocar_acceso(integ)
    assert e.value.status == status and refresh not in str(e.value)


async def test_revocar_dos_veces_pide_dos_veces_y_no_duplica_estado(config, almacen, google):
    servicio, integ, _ = await _conectado(config, almacen, google)
    assert await servicio.revocar_acceso(integ) is True
    assert await servicio.revocar_acceso(integ) is True
    assert len(_revocaciones(google)) == 2


async def test_timeout_de_google_es_error_de_red(config, almacen, google):
    servicio, integ, _ = await _conectado(config, almacen, google)

    def lento(request):
        raise httpx.ReadTimeout("lento", request=request)

    servicio = crear_calendario(config, almacen, httpx.AsyncClient(transport=httpx.MockTransport(lento)))
    with pytest.raises(ErrorRedCalendar):
        await servicio.revocar_acceso(integ)
