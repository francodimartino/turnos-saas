"""Sentry del bot: nunca lleva el cuerpo del update de Telegram ni la cabecera del secreto del webhook."""

import secrets

import pytest
import sentry_sdk

from turnos_bot.app import iniciar_sentry_del_bot
from turnos_bot.webhook import CABECERA_SECRET


@pytest.fixture
def opciones_de_sentry(monkeypatch):
    capturadas: dict = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **opciones: capturadas.update(opciones))
    return capturadas


def test_sin_dsn_no_inicializa(opciones_de_sentry, monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert iniciar_sentry_del_bot() is False
    assert opciones_de_sentry == {}


def test_no_captura_el_cuerpo_de_los_pedidos(opciones_de_sentry, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://publica@o0.ingest.sentry.io/1")
    assert iniciar_sentry_del_bot() is True
    assert opciones_de_sentry["max_request_body_size"] == "never"
    assert opciones_de_sentry["send_default_pii"] is False


@pytest.mark.parametrize(
    "nombre", [CABECERA_SECRET, CABECERA_SECRET.lower(), CABECERA_SECRET.upper().replace("-", "_")]
)
def test_quita_la_cabecera_del_secreto_en_cualquier_forma(opciones_de_sentry, monkeypatch, nombre):
    monkeypatch.setenv("SENTRY_DSN", "https://publica@o0.ingest.sentry.io/1")
    iniciar_sentry_del_bot()
    secreto = secrets.token_urlsafe(48)
    evento = {
        "request": {
            "headers": {nombre: secreto, "Content-Type": "application/json"},
            "data": {"message": {"text": "contenido"}},
        },
        "extra": {"x": 1},
    }
    limpio = opciones_de_sentry["before_send"](evento, {})
    assert secreto not in repr(limpio)
    assert limpio["request"]["headers"] == {"Content-Type": "application/json"}


def test_quita_la_cabecera_cuando_viene_como_lista_de_pares(opciones_de_sentry, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://publica@o0.ingest.sentry.io/1")
    iniciar_sentry_del_bot()
    secreto = secrets.token_urlsafe(48)
    evento = {"request": {"headers": [[CABECERA_SECRET, secreto], ["Accept", "*/*"]]}}
    limpio = opciones_de_sentry["before_send"](evento, {})
    assert secreto not in repr(limpio)
    assert ["Accept", "*/*"] in limpio["request"]["headers"]


def test_un_evento_sin_pedido_pasa_sin_error(opciones_de_sentry, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://publica@o0.ingest.sentry.io/1")
    iniciar_sentry_del_bot()
    assert opciones_de_sentry["before_send"]({"message": "x"}, {}) == {"message": "x"}
