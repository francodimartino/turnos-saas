"""`sentry_before_send` limpia cada sección del evento y tolera estructuras raras sin devolverlas sin filtrar."""

import secrets

import pytest

from turnos_observabilidad import sentry_before_send
from turnos_observabilidad.pii import PII_CAMPOS, es_clave_credencial

SECCIONES = ["request", "user", "extra", "breadcrumbs", "contexts", "exception"]


def _valor() -> str:
    return secrets.token_urlsafe(18)


def _evento_con(clave: str, valor: str) -> dict:
    return {
        "request": {
            "headers": {clave: valor, "Accept": "json"},
            "cookies": {clave: valor},
            "data": {clave: valor, "otro": "ok"},
            "query_string": f"{clave}={valor}&x=1",
        },
        "user": {clave: valor, "id": "u1"},
        "extra": {clave: valor, "ok": "visible"},
        "breadcrumbs": {"values": [{"category": "http", "data": {clave: valor}, "message": f"{clave}={valor}"}]},
        "contexts": {"app": {clave: valor, "nombre_app": "x"}},
        "exception": {"values": [{"type": "Error", "value": f"fallo {clave}={valor}", "mechanism": {clave: valor}}]},
    }


@pytest.mark.parametrize("clave", sorted(PII_CAMPOS))
def test_cada_campo_de_la_lista_se_limpia_en_todas_las_secciones(clave):
    valor = _valor()
    salida = sentry_before_send(_evento_con(clave, valor))
    assert valor not in str(salida)
    for seccion in SECCIONES:
        assert seccion in salida
    assert salida["extra"] == {"ok": "visible"}
    assert salida["request"]["data"] == {"otro": "ok"}
    assert salida["user"] == {"id": "u1"}
    assert salida["request"]["headers"] == {"Accept": "json"}
    assert salida["contexts"]["app"] == {"nombre_app": "x"}
    assert "query_string" not in salida["request"]  # el querystring entero se quita, no solo las claves conocidas


def test_el_evento_original_no_se_modifica():
    valor = _valor()
    evento = _evento_con("email", valor)
    sentry_before_send(evento)
    assert evento["extra"]["email"] == valor


@pytest.mark.parametrize("seccion", SECCIONES)
def test_evento_sin_una_seccion(seccion):
    evento = _evento_con("email", _valor())
    del evento[seccion]
    salida = sentry_before_send(evento)
    assert seccion not in salida
    assert set(salida) == set(SECCIONES) - {seccion}


@pytest.mark.parametrize("raro", [None, [], ["a", {"email": "x@y.com"}], "texto con a@b.com", 7, ()])
@pytest.mark.parametrize("seccion", SECCIONES)
def test_seccion_con_tipo_inesperado_no_lanza_ni_pasa_sin_filtrar(seccion, raro):
    evento = {seccion: raro, "extra": {"email": "a@b.com"}}
    salida = sentry_before_send(evento)
    assert "email" not in salida["extra"]
    assert "a@b.com" not in str(salida)
    assert "x@y.com" not in str(salida)


@pytest.mark.parametrize("raro", [None, [], "texto", 5])
def test_evento_que_no_es_un_dict(raro):
    assert sentry_before_send(raro) == raro


def test_evento_vacio():
    assert sentry_before_send({}) == {}


def test_estructura_anidada_muy_profunda_no_lanza_ni_filtra_el_secreto():
    valor = _valor()
    anidado: object = {"email": valor, "nombre": valor}
    for _ in range(500):
        anidado = {"n": [anidado]}
    salida = sentry_before_send({"extra": anidado, "contexts": {"a": anidado}})
    assert valor not in str(salida)


def test_referencia_circular_no_lanza():
    ciclo: dict = {"email": _valor()}
    ciclo["yo"] = ciclo
    salida = sentry_before_send({"extra": ciclo})
    assert "email" not in str(salida["extra"])


def test_valores_duplicados_y_claves_repetidas_en_listas():
    valor = _valor()
    evento = {"breadcrumbs": [{"data": {"token": valor}}, {"data": {"token": valor}}], "extra": {"Token": valor}}
    salida = sentry_before_send(evento)
    assert valor not in str(salida)


def test_claves_en_mayusculas_se_limpian():
    valor = _valor()
    salida = sentry_before_send({"extra": {"EMAIL": valor, "Phone": valor}})
    assert salida["extra"] == {}


def test_clave_no_texto_no_rompe():
    valor = _valor()
    salida = sentry_before_send({"extra": {1: valor, None: "x", ("a",): "y"}})
    assert isinstance(salida["extra"], dict)


@pytest.mark.parametrize("clave", ["accesstoken", "idtoken", "refreshtoken", "CSRFToken", "XSRFTOKEN", "csrftoken"])
def test_claves_de_credencial_sin_separador_ni_camel(clave):
    valor = _valor()
    assert es_clave_credencial(clave)
    assert valor not in str(sentry_before_send({"extra": {clave: valor}, "request": {"headers": {clave: valor}}}))


@pytest.mark.parametrize("clave", ["token_type", "tokentype", "expires_in", "tokens_usados"])
def test_metadatos_de_token_se_conservan(clave):
    assert not es_clave_credencial(clave)
