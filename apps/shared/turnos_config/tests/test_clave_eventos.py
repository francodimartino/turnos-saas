"""`clave_de_eventos`: la clave de los seudónimos de los eventos de seguridad de cada servicio."""

import secrets

import pytest

from turnos_config import ConfigInvalida, clave_de_eventos

VARIABLE = "SERVICIO_CLAVE_HMAC"


def test_la_clave_configurada_se_usa_tal_cual_sin_espacios():
    clave = secrets.token_urlsafe(32)
    assert clave_de_eventos({VARIABLE: f"  {clave}  "}, VARIABLE) == clave


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_en_desarrollo_sin_clave_se_genera_una_distinta_por_llamada(valor):
    entorno = {} if valor is None else {VARIABLE: valor}
    a, b = clave_de_eventos(entorno, VARIABLE), clave_de_eventos(entorno, VARIABLE)
    assert len(a) >= 32 and a != b


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_en_produccion_la_clave_es_obligatoria_y_el_error_nombra_la_variable(valor):
    entorno = {"RENDER": "true"} if valor is None else {"RENDER": "true", VARIABLE: valor}
    with pytest.raises(ConfigInvalida, match=VARIABLE):
        clave_de_eventos(entorno, VARIABLE)


def test_el_largo_minimo_es_32_caracteres_y_el_error_no_repite_la_clave():
    corta = "a" * 31
    with pytest.raises(ConfigInvalida, match=VARIABLE) as e:
        clave_de_eventos({VARIABLE: corta}, VARIABLE)
    assert corta not in str(e.value)
    assert clave_de_eventos({VARIABLE: "a" * 32}, VARIABLE) == "a" * 32
