"""Sentry y logs quitan las claves con forma de credencial (regla acotada), también anidadas."""

import io
import json
import logging
import secrets

import pytest

from turnos_observabilidad import configurar_logging, log_evento_obligatorio, sentry_before_send
from turnos_observabilidad.logs import EVENTOS_OBLIGATORIOS
from turnos_observabilidad.pii import MARCA_FILTRADO, es_clave_credencial, limpiar_valor

CLAVES = [
    "access_token",
    "refresh_token",
    "id_token",
    "ACCESS_TOKEN",
    "accessToken",
    "x-csrf-token",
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
    "credentials",
    "bearer",
]
CONSERVADAS = ["token_type", "Token_Type", "expires_in", "tokens_usados", "status_code", "servicio"]


@pytest.mark.parametrize("clave", CLAVES)
def test_quita_la_clave_en_el_evento(clave):
    valor = secrets.token_urlsafe(24)
    evento = {"extra": {clave: valor, "ok": "visible"}, "request": {"data": {"a": [{clave: valor}]}}}
    salida = sentry_before_send(evento)
    assert valor not in str(salida)
    assert salida["extra"]["ok"] == "visible"
    assert salida["request"]["data"]["a"] == [{}]


@pytest.mark.parametrize("clave", CONSERVADAS)
def test_conserva_metadatos_que_no_son_secretos(clave):
    assert not es_clave_credencial(clave)
    assert limpiar_valor({clave: "x"}) == {clave: "x"}


@pytest.mark.parametrize("vacio", [None, "", 0, [], {}])
def test_valores_vacios_o_none_tambien_se_quitan_la_clave(vacio):
    assert limpiar_valor({"access_token": vacio, "ok": 1}) == {"ok": 1}


def test_claves_duplicadas_con_distinta_capitalizacion():
    a, b = secrets.token_urlsafe(16), secrets.token_urlsafe(16)
    salida = limpiar_valor({"Access_Token": a, "access_token": b, "ACCESS_TOKEN": a, "token_type": "bearer"})
    assert salida == {"token_type": "bearer"}


def test_breadcrumbs_contexts_y_vars_de_stack():
    v = secrets.token_urlsafe(24)
    evento = {
        "breadcrumbs": {"values": [{"data": {"refresh_token": v, "status_code": 200}}]},
        "contexts": {"oauth": {"accessToken": v, "token_type": "Bearer"}},
        "exception": {"values": [{"stacktrace": {"frames": [{"vars": {"client_secret": v, "n": 1}}]}}]},
    }
    salida = sentry_before_send(evento)
    assert v not in str(salida)
    assert salida["breadcrumbs"]["values"][0]["data"] == {"status_code": 200}
    assert salida["contexts"]["oauth"] == {"token_type": "Bearer"}
    assert salida["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"] == {"n": 1}


def test_formas_textuales_siguen_filtradas():
    v = secrets.token_urlsafe(24)
    salida = sentry_before_send(
        {
            "message": f"GET /cb?access_token={v}&state=ok",
            "extra": {"cuerpo": json.dumps({"refresh_token": v, "token_type": "bearer"}), "h": f"Bearer {v}"},
        }
    )
    assert v not in str(salida)
    assert "state=ok" in salida["message"]
    assert MARCA_FILTRADO in salida["extra"]["h"]


def test_log_evento_obligatorio_solo_rechaza_pii_y_acepta_token_type():
    # Una clave de credencial no rompe el evento (se filtra al formatear); la PII sigue rechazada.
    buf = io.StringIO()
    configurar_logging(stream=buf)
    evento = sorted(EVENTOS_OBLIGATORIOS)[0]
    v = secrets.token_urlsafe(24)
    log_evento_obligatorio(evento, token_type="x", access_token=v)
    assert v not in buf.getvalue()
    with pytest.raises(ValueError):
        log_evento_obligatorio(evento, phone="1")
    logging.getLogger().handlers.clear()
