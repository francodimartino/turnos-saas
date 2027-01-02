"""Qué cuenta de Google dio el permiso: se guarda su `sub` para saber si al reconectar es la misma."""

import base64
import json
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from platform_calendar import crear_calendario

PROF = uuid.uuid4()


def _id_token(cuerpo: object) -> str:
    partes = ({"alg": "RS256"}, cuerpo)
    armadas = [base64.urlsafe_b64encode(json.dumps(p).encode()).decode().rstrip("=") for p in partes]
    return ".".join([*armadas, "firma"])


def _de_google(config, **claims) -> str:
    """Un `id_token` como el que Google le emite a este cliente; `claims` reemplaza o, con `None`, quita."""
    cuerpo = {"iss": "https://accounts.google.com", "aud": config.client_id, "sub": "108442", **claims}
    return _id_token({k: v for k, v in cuerpo.items() if v is not None})


async def _conectar(config, almacen, google, extra: dict) -> dict:
    """Completa la autorización con `extra` en la respuesta de tokens y devuelve el `config` guardado."""

    def atender(request):
        respuesta = google.handler(request)
        return httpx.Response(respuesta.status_code, json={**respuesta.json(), **extra})

    http = httpx.AsyncClient(transport=httpx.MockTransport(atender))
    servicio = crear_calendario(config, almacen, http)
    tenant, usuario = uuid.uuid4(), uuid.uuid4()
    url = servicio.url_autorizacion(tenant, PROF, usuario)
    state = parse_qs(urlsplit(url).query)["state"][0]
    integracion = await servicio.completar_autorizacion("codigo", state, tenant, usuario)
    return almacen.integraciones[integracion][1]


async def test_se_pide_openid_ademas_del_permiso_de_eventos(config, almacen, google):
    servicio = crear_calendario(config, almacen, google.cliente())
    url = servicio.url_autorizacion(uuid.uuid4(), PROF, uuid.uuid4())
    assert parse_qs(urlsplit(url).query)["scope"][0].split() == [
        "openid",
        "https://www.googleapis.com/auth/calendar.events",
    ]


@pytest.mark.parametrize("emisor", ["https://accounts.google.com", "accounts.google.com"])
async def test_se_guarda_el_identificador_de_la_cuenta_y_nada_mas_del_id_token(config, almacen, google, emisor):
    token = _de_google(config, iss=emisor, email="ana@ejemplo.invalid")
    assert await _conectar(config, almacen, google, {"id_token": token}) == {
        "calendar_id": "primary",
        "cuenta_google": "108442",
    }


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"id_token": "no-es-un-jwt"},
        {"id_token": "a.%%%.c"},
        {"id_token": _id_token(["sub"])},
    ],
)
async def test_sin_un_identificador_legible_se_conecta_igual_sin_guardarlo(config, almacen, google, extra):
    assert await _conectar(config, almacen, google, extra) == {"calendar_id": "primary"}


@pytest.mark.parametrize(
    "claims",
    [
        {"sub": None},
        {"sub": 108442},
        {"sub": "x" * 256},
        {"iss": None},
        {"iss": "https://accounts.google.com.ejemplo.invalid"},
        {"iss": ["https://accounts.google.com"]},
        {"aud": None},
        {"aud": "otro-cliente.apps.googleusercontent.com"},
        {"aud": ["otro-cliente.apps.googleusercontent.com"]},
    ],
)
async def test_un_id_token_de_otro_emisor_otro_cliente_o_sin_identificador_no_dice_que_cuenta_es(
    config, almacen, google, claims
):
    """La conexión se guarda igual (el permiso lo dio Google en este canje), pero como de cuenta desconocida."""
    extra = {"id_token": _de_google(config, **claims)}
    assert await _conectar(config, almacen, google, extra) == {"calendar_id": "primary"}
