"""Lo que contesta Google (token y calendario) se valida contra un esquema antes de usarse.

Una respuesta vacía, enorme, con tipos erróneos o con campos de más nunca termina en una excepción no controlada:
siempre es un error de calendario. Los campos de más se ignoran (Google agrega campos sin avisar); un campo
requerido ausente o de otro tipo se rechaza.
"""

import contextlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import httpx
import pytest
from platform_secrets import Secreto

from platform_calendar import (
    ErrorCalendar,
    ErrorOAuth,
    EventoCalendario,
    crear_calendario,
)

INTEGRACION = uuid.uuid4()
PROFESIONAL = uuid.uuid4()
TENANT = uuid.uuid4()
USUARIO = uuid.uuid4()
INICIO = datetime(2030, 3, 4, 13, 0, tzinfo=timezone.utc)  # noqa: UP017


def _servicio(config, almacen, respuesta):
    """Servicio cuyo único interlocutor devuelve siempre `respuesta` (una función `request -> Response`)."""
    cliente = httpx.AsyncClient(transport=httpx.MockTransport(respuesta))
    return crear_calendario(config, almacen, cliente)


async def _con_integracion(almacen):
    refresh = "rt-" + secrets.token_hex(8)
    await almacen.guardar_profesional(
        PROFESIONAL, {"calendar_id": "primary"}, Secreto(json.dumps({"refresh_token": refresh}))
    )
    return almacen.por_profesional[PROFESIONAL]


def _evento():
    return EventoCalendario(titulo="t", descripcion="d", inicio=INICIO, fin=INICIO + timedelta(minutes=30))


def _respuesta_con(*, token=None, evento=None, contenido=None):
    """Handler: el endpoint de token devuelve `token` y la Calendar API devuelve `evento` (o `contenido` en crudo)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com":
            if contenido is not None and evento is None:
                return httpx.Response(200, content=contenido)
            return httpx.Response(200, json=token)
        if contenido is not None:
            return httpx.Response(200, content=contenido)
        return httpx.Response(200, json=evento)

    return handler


# --- respuesta del endpoint de tokens al refrescar -------------------------------------------------------------------

TOKEN_OK = {"access_token": "at-valido", "expires_in": 3600}
INVALIDAS_DE_TOKEN = [
    pytest.param({}, id="objeto_vacio"),
    pytest.param([], id="lista_vacia"),
    pytest.param([1], id="lista_de_numeros"),
    pytest.param("texto", id="texto"),
    pytest.param(None, id="nulo"),
    pytest.param({"access_token": 123, "expires_in": 3600}, id="access_token_numerico"),
    pytest.param({"access_token": ["a"], "expires_in": 3600}, id="access_token_lista"),
    pytest.param({"access_token": "", "expires_in": 3600}, id="access_token_vacio"),
    pytest.param({"access_token": "at", "expires_in": "mucho"}, id="expires_in_texto"),
    pytest.param({"access_token": "at", "expires_in": [3600]}, id="expires_in_lista"),
    pytest.param({"access_token": "at", "expires_in": True}, id="expires_in_booleano"),
    pytest.param({"access_token": "at", "expires_in": -5}, id="expires_in_negativo"),
    pytest.param({"access_token": "at", "expires_in": 10**12}, id="expires_in_desmedido"),
    pytest.param({"access_token": "x" * 100_000, "expires_in": 3600}, id="access_token_enorme"),
]


@pytest.mark.parametrize("cuerpo", INVALIDAS_DE_TOKEN)
async def test_un_token_con_forma_invalida_es_un_error_de_oauth(config, almacen, cuerpo):
    integracion = await _con_integracion(almacen)
    servicio = _servicio(config, almacen, _respuesta_con(token=cuerpo))
    with pytest.raises(ErrorOAuth):
        await servicio.token_de_acceso(integracion)
    assert integracion not in servicio._tokens  # nada inválido llega a la caché


@pytest.mark.parametrize(
    "contenido",
    [
        pytest.param(b"", id="vacio"),
        pytest.param(b"no es json", id="no_es_json"),
        pytest.param(b"\xff\xfe", id="bytes_basura"),
        pytest.param(b"[" * 100_000, id="listas_anidadas"),
        pytest.param(b"{" + b'"a":' * 50_000, id="objetos_anidados"),
    ],
)
async def test_un_cuerpo_ilegible_o_con_anidado_absurdo_es_un_error_de_oauth(config, almacen, contenido):
    integracion = await _con_integracion(almacen)
    servicio = _servicio(config, almacen, _respuesta_con(contenido=contenido))
    with pytest.raises(ErrorOAuth):
        await servicio.token_de_acceso(integracion)


async def test_un_cuerpo_enorme_de_token_se_rechaza(config, almacen):
    integracion = await _con_integracion(almacen)
    enorme = json.dumps({"access_token": "at", "expires_in": 3600, "relleno": "x" * 3_000_000}).encode()
    servicio = _servicio(config, almacen, _respuesta_con(contenido=enorme))
    with pytest.raises(ErrorOAuth):
        await servicio.token_de_acceso(integracion)


async def test_un_token_con_campos_de_mas_se_acepta_y_se_ignoran(config, almacen):
    integracion = await _con_integracion(almacen)
    cuerpo = {**TOKEN_OK, "scope": "x", "token_type": "Bearer", "campo_nuevo": {"a": [1, 2]}}
    servicio = _servicio(config, almacen, _respuesta_con(token=cuerpo))
    token = await servicio.token_de_acceso(integracion)
    assert token.revelar() == "at-valido"


async def test_expires_in_decimal_se_acepta(config, almacen):
    integracion = await _con_integracion(almacen)
    servicio = _servicio(config, almacen, _respuesta_con(token={"access_token": "at", "expires_in": 3599.5}))
    assert (await servicio.token_de_acceso(integracion)).revelar() == "at"


# --- respuesta del endpoint de tokens al canjear el código ----------------------------------------------------------


@pytest.mark.parametrize(
    "cuerpo",
    [
        pytest.param({}, id="vacio"),
        pytest.param([], id="lista"),
        pytest.param({"refresh_token": 123}, id="refresh_numerico"),
        pytest.param({"refresh_token": {"a": 1}}, id="refresh_objeto"),
        pytest.param({"refresh_token": ""}, id="refresh_vacio"),
        pytest.param({"refresh_token": "r" * 100_000}, id="refresh_enorme"),
    ],
)
async def test_el_canje_del_codigo_con_forma_invalida_es_un_error_de_oauth(config, almacen, cuerpo):
    servicio = _servicio(config, almacen, _respuesta_con(token=cuerpo))
    state = unquote(servicio.url_autorizacion(TENANT, PROFESIONAL, USUARIO).split("state=")[1].split("&")[0])
    with pytest.raises(ErrorOAuth):
        await servicio.completar_autorizacion("codigo", state, TENANT, USUARIO)
    assert almacen.por_profesional == {}  # no se guardó nada


# --- respuesta de la Calendar API ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "evento",
    [
        pytest.param({}, id="vacio"),
        pytest.param({"id": 123}, id="id_numerico"),
        pytest.param({"id": ["a"]}, id="id_lista"),
        pytest.param({"id": ""}, id="id_vacio"),
        pytest.param({"id": "e" * 100_000}, id="id_enorme"),
        pytest.param([], id="lista"),
        pytest.param([1], id="lista_de_numeros"),
        pytest.param("texto", id="texto"),
    ],
)
async def test_crear_un_evento_con_respuesta_invalida_es_un_error_de_calendario(config, almacen, evento):
    await _con_integracion(almacen)
    servicio = _servicio(config, almacen, _respuesta_con(token=TOKEN_OK, evento=evento))
    with pytest.raises(ErrorCalendar):
        await servicio.sincronizar_evento(PROFESIONAL, _evento())


@pytest.mark.parametrize("evento", [[1], "texto", 5, {"id": 5}])
async def test_actualizar_un_evento_con_respuesta_de_otra_forma_no_levanta_una_excepcion_cruda(config, almacen, evento):
    await _con_integracion(almacen)
    servicio = _servicio(config, almacen, _respuesta_con(token=TOKEN_OK, evento=evento))
    with contextlib.suppress(ErrorCalendar):  # un error de dominio vale; un TypeError/ValueError suelto no
        await servicio.sincronizar_evento(
            PROFESIONAL, EventoCalendario("t", "d", INICIO, INICIO + timedelta(hours=1), id_externo="e1")
        )


async def test_un_evento_con_campos_de_mas_se_acepta(config, almacen):
    await _con_integracion(almacen)
    evento = {"id": "evt1", "kind": "calendar#event", "attendees": [{"email": "a@b.c"}], "nuevo": {"x": 1}}
    servicio = _servicio(config, almacen, _respuesta_con(token=TOKEN_OK, evento=evento))
    resultado = await servicio.sincronizar_evento(PROFESIONAL, _evento())
    assert resultado.event_id == "evt1"


async def test_un_cuerpo_enorme_de_evento_se_rechaza(config, almacen):
    await _con_integracion(almacen)
    enorme = json.dumps({"id": "evt1", "descripcion": "x" * 3_000_000}).encode()
    servicio = _servicio(config, almacen, _respuesta_con(token=TOKEN_OK, contenido=enorme))
    with pytest.raises(ErrorCalendar):
        await servicio.sincronizar_evento(PROFESIONAL, _evento())
