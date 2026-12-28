"""Tests de observabilidad común (ARCHITECTURE.md §6.1 y §6.3)."""

import io
import json
import logging

import pytest

from turnos_observabilidad import (
    PII_CAMPOS,
    configurar_logging,
    contexto_log,
    iniciar_sentry,
    log_evento_obligatorio,
    sentry_before_send,
)


def _evento_con_pii():
    return {
        "message": "falló el envío",
        "extra": {
            "phone": "+5491155550000",
            "name": "María Pérez",
            "channel_user_id": "123456",
            "text": "hola quiero turno",
            "end_customer_id": "abc",
        },
        "request": {
            "url": "https://x/webhook",
            "data": {"customer": {"phone": "+54911", "name": "Ana"}, "body": "mensaje privado"},
        },
        "breadcrumbs": {
            "values": [
                {"message": "recibido", "data": {"channel_user_id": "99", "message_text": "hola"}},
                {"message": "otro", "data": {"items": [{"phone": "1"}]}},
            ]
        },
    }


def _claves(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _claves(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _claves(v)


def test_before_send_elimina_pii_en_cualquier_nivel():
    salida = sentry_before_send(_evento_con_pii(), {})
    claves = set(_claves(salida))
    for prohibida in ("phone", "name", "channel_user_id", "text", "body", "message_text"):
        assert prohibida not in claves
    assert salida["extra"]["end_customer_id"] == "abc"
    assert salida["request"]["url"] == "https://x/webhook"
    assert salida["message"] == "falló el envío"


def test_before_send_no_muta_el_original():
    original = _evento_con_pii()
    sentry_before_send(original, {})
    assert "phone" in original["extra"]


def test_before_send_ignora_mayusculas():
    salida = sentry_before_send({"extra": {"Phone": "1", "NAME": "x", "ok": 1}}, {})
    assert salida == {"extra": {"ok": 1}}


def test_iniciar_sentry_sin_dsn_no_inicializa(monkeypatch):
    llamadas = []
    monkeypatch.setattr("turnos_observabilidad.sentry.sentry_sdk.init", lambda **kw: llamadas.append(kw))
    assert iniciar_sentry("", "bot") is False
    assert iniciar_sentry(None, "bot") is False
    assert llamadas == []


def test_iniciar_sentry_con_dsn_configura_sin_pii(monkeypatch):
    llamadas = []
    monkeypatch.setattr("turnos_observabilidad.sentry.sentry_sdk.init", lambda **kw: llamadas.append(kw))
    assert iniciar_sentry("https://clave@o0.ingest.sentry.io/1", "turnos-bot") is True
    kw = llamadas[0]
    assert kw["send_default_pii"] is False
    assert kw["before_send"] is sentry_before_send
    assert kw["server_name"] == "turnos-bot"
    assert "max_request_body_size" not in kw  # por defecto, el SDK decide


def test_iniciar_sentry_sin_cuerpos_de_pedidos_no_los_adjunta(monkeypatch):
    llamadas = []
    monkeypatch.setattr("turnos_observabilidad.sentry.sentry_sdk.init", lambda **kw: llamadas.append(kw))
    assert iniciar_sentry("https://clave@o0.ingest.sentry.io/1", "web-backend", cuerpos_de_pedidos=False) is True
    assert llamadas[0]["max_request_body_size"] == "never"


def _capturar():
    buf = io.StringIO()
    configurar_logging(stream=buf)
    return buf


def test_logging_json_con_contexto():
    buf = _capturar()
    with contexto_log(tenant_id="t-1", actor_type="tenant_user"):
        logging.getLogger("x").info("hola")
    linea = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert linea["message"] == "hola"
    assert linea["level"] == "INFO"
    assert linea["tenant_id"] == "t-1"
    assert linea["actor_type"] == "tenant_user"


def test_logging_sin_contexto_omite_claves():
    buf = _capturar()
    logging.getLogger("x").warning("sin ctx")
    linea = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert "tenant_id" not in linea
    assert "actor_type" not in linea


def test_contexto_se_restaura_al_salir():
    buf = _capturar()
    with contexto_log(tenant_id="t-1"):
        pass
    logging.getLogger("x").info("fuera")
    assert "tenant_id" not in json.loads(buf.getvalue().strip().splitlines()[-1])


def test_logging_incluye_excepcion():
    buf = _capturar()
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("x").exception("error")
    linea = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert "ValueError" in linea["exc_info"]


def test_configurar_logging_es_idempotente():
    buf = _capturar()
    configurar_logging(stream=buf)
    logging.getLogger("x").info("una vez")
    assert len(buf.getvalue().strip().splitlines()) == 1


def test_evento_obligatorio_anonymize():
    buf = _capturar()
    log_evento_obligatorio("anonymize_end_customer", end_customer_id="e-1", tenant_id="t-1")
    linea = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert linea["evento"] == "anonymize_end_customer"
    assert linea["end_customer_id"] == "e-1"
    assert linea["tenant_id"] == "t-1"


def test_evento_obligatorio_purga():
    buf = _capturar()
    log_evento_obligatorio("tenant_purge_step", tenant_id="t-1", step="purge_tenant_data")
    linea = json.loads(buf.getvalue().strip().splitlines()[-1])
    assert linea["evento"] == "tenant_purge_step"
    assert linea["step"] == "purge_tenant_data"


def test_evento_obligatorio_rechaza_evento_desconocido():
    with pytest.raises(ValueError):
        log_evento_obligatorio("otra_cosa", tenant_id="t")


@pytest.mark.parametrize("campo", sorted(PII_CAMPOS))
def test_evento_obligatorio_rechaza_pii(campo):
    with pytest.raises(ValueError):
        log_evento_obligatorio("anonymize_end_customer", **{campo: "x"})


def test_reportar_a_sentry_envia_un_mensaje_con_etiquetas_y_sin_otros_datos():
    from sentry_sdk.transport import Transport

    from turnos_observabilidad import reportar_a_sentry

    eventos: list[dict] = []

    class Captura(Transport):
        def capture_envelope(self, envelope):
            if envelope.get_event() is not None:
                eventos.append(envelope.get_event())

    import sentry_sdk

    sentry_sdk.init(dsn="https://clave@o0.ingest.example.test/1", transport=Captura(), default_integrations=False)
    try:
        reportar_a_sentry("falló un aviso", motivo="http_403", tenant_id="t-1")
        sentry_sdk.flush()
    finally:
        sentry_sdk.get_client().close()
        sentry_sdk.init()
    assert len(eventos) == 1
    assert eventos[0]["message"] == "falló un aviso" and eventos[0]["level"] == "error"
    assert eventos[0]["tags"] == {"motivo": "http_403", "tenant_id": "t-1"}


def test_configurar_logging_deja_sin_salida_el_access_log_de_uvicorn():
    """El access log de uvicorn escribe IP y ruta con query (nombres, emails) sin pasar por el filtro de PII."""
    acceso = logging.getLogger("uvicorn.access")
    salida = io.StringIO()
    acceso.disabled = False
    acceso.propagate = True
    acceso.addHandler(logging.StreamHandler(salida))
    try:
        configurar_logging(stream=io.StringIO())
        acceso.info('%s - "GET /clientes?busqueda=%s HTTP/1.1" 200', "203.0.113.9", "Maria Perez")
        assert salida.getvalue() == ""
        assert acceso.disabled is True and acceso.propagate is False and acceso.handlers == []
    finally:
        acceso.disabled = False
        acceso.propagate = True


def test_sentry_before_send_quita_el_querystring_del_pedido_y_de_los_breadcrumbs():
    evento = {
        "request": {
            "url": "https://api.test/clientes?busqueda=Zoilo+Perez&q=otro",
            "query_string": "busqueda=Zoilo+Perez&q=otro",
            "method": "GET",
        },
        "breadcrumbs": {
            "values": [
                {
                    "type": "http",
                    "data": {"url": "https://api.test/clientes", "http.query": "q=Zoilo+Perez", "http.fragment": "f"},
                }
            ]
        },
    }
    salida = sentry_before_send(evento)
    assert "Zoilo" not in repr(salida)
    assert "query_string" not in salida["request"]
    assert salida["request"]["url"] == "https://api.test/clientes" and salida["request"]["method"] == "GET"


def test_busqueda_es_un_campo_de_pii_en_claves_y_en_querystrings():
    assert "busqueda" in PII_CAMPOS
    assert "Zoilo" not in repr(sentry_before_send({"extra": {"busqueda": "Zoilo Perez"}}))
    assert "Zoilo" not in repr(sentry_before_send({"message": "GET /clientes?busqueda=Zoilo+Perez 500"}))
