"""Sentry y logs quitan las claves con forma de credencial, también anidadas."""

import secrets

import pytest

from turnos_observabilidad import sentry_before_send
from turnos_observabilidad.pii import MARCA_FILTRADO, limpiar_valor

CLAVES = [
    "access_token",
    "refresh_token",
    "id_token",
    "ACCESS_TOKEN",
    "accessToken",
    "authorization",
    "Authorization",
    "cookie",
    "Set-Cookie",
    "password",
    "client_secret",
    "secret",
    "api_key",
    "x-api-key",
    "apikey",
    "private_key",
]


@pytest.mark.parametrize("clave", CLAVES)
def test_quita_la_clave_en_el_evento(clave):
    valor = secrets.token_urlsafe(24)
    evento = {"extra": {clave: valor, "ok": "visible"}, "request": {"data": {"a": [{clave: valor}]}}}
    salida = sentry_before_send(evento)
    assert valor not in str(salida)
    assert salida["extra"]["ok"] == "visible"
    assert salida["request"]["data"]["a"] == [{}]


def test_conserva_claves_inocuas():
    assert limpiar_valor({"status_code": 200, "servicio": "bot"}) == {"status_code": 200, "servicio": "bot"}
    assert MARCA_FILTRADO == "[filtrado]"
