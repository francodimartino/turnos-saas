"""Sentry quita por nombre las cabeceras que el servicio declara secretas, sin conocer su valor."""

import secrets

import pytest

from turnos_observabilidad import sentry_before_send

NOMBRE = "X-Telegram-Bot-Api-Secret-Token"
VALOR = secrets.token_urlsafe(48)


def _limpio(headers, ocultas=(NOMBRE,)):
    evento = {"request": {"headers": headers}}
    return sentry_before_send(evento, None, cabeceras_ocultas=ocultas)


@pytest.mark.parametrize("nombre", [NOMBRE, NOMBRE.lower(), NOMBRE.upper().replace("-", "_")])
def test_dict_sin_la_cabecera_oculta(nombre):
    salida = _limpio({nombre: VALOR, "Accept": "x"})
    assert salida["request"]["headers"] == {"Accept": "x"}


def test_lista_de_pares_sin_la_cabecera_oculta():
    salida = _limpio([[NOMBRE, VALOR], ("accept", "x")])
    assert VALOR not in repr(salida)
    assert [list(p) for p in salida["request"]["headers"]] == [["accept", "x"]]


def test_sin_cabeceras_ocultas_no_cambia_nada():
    # Sin lista de ocultas, una cabecera de nombre neutro queda; una con forma de credencial la quita el filtro general.
    salida = _limpio({"X-Cliente": "abc", NOMBRE: VALOR}, ocultas=())
    assert salida["request"]["headers"] == {"X-Cliente": "abc"}


def test_se_combina_con_la_cabecera_secreta_de_origen():
    evento = {"request": {"headers": {NOMBRE: VALOR, "X-Origen": "o" * 40, "Accept": "x"}}}
    salida = sentry_before_send(evento, None, cabecera_secreta=("X-Origen", "o" * 40), cabeceras_ocultas=(NOMBRE,))
    assert salida["request"]["headers"] == {"Accept": "x"}
