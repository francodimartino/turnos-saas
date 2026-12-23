"""Sentry no deja salir la cabecera secreta de origen, cuyo nombre elige el operador."""

import secrets
from unittest.mock import patch

import pytest

from turnos_observabilidad import iniciar_sentry, sentry_before_send

NOMBRE = "X-Origen-Verificado"
SECRETO = secrets.token_urlsafe(32)
CABECERA = (NOMBRE, SECRETO)


def _evento(headers):
    return {"request": {"url": "https://api.test/x", "method": "GET", "headers": headers}}


def _limpio(evento):
    return sentry_before_send(evento, None, cabecera_secreta=CABECERA)


@pytest.mark.parametrize("nombre", [NOMBRE, NOMBRE.lower(), NOMBRE.upper(), NOMBRE.replace("-", "_")])
def test_dict_sin_la_cabecera_en_cualquier_capitalizacion(nombre):
    salida = _limpio(_evento({nombre: SECRETO, "Accept": "x"}))
    assert salida["request"]["headers"] == {"Accept": "x"}
    assert SECRETO not in repr(salida)


@pytest.mark.parametrize("nombre", [NOMBRE, NOMBRE.lower(), NOMBRE.upper()])
@pytest.mark.parametrize("forma", [list, tuple])
def test_lista_de_pares_sin_la_cabecera(nombre, forma):
    pares = [forma([nombre, SECRETO]), forma(["Accept", "x"])]
    salida = _limpio(_evento(pares))
    assert [list(p) for p in salida["request"]["headers"]] == [["Accept", "x"]]
    assert SECRETO not in repr(salida)


def test_el_valor_coincidente_bajo_otro_nombre_tambien_se_limpia():
    salida = _limpio(_evento({"X-Reenviado": SECRETO, "Accept": "x"}))
    assert salida["request"]["headers"] == {"Accept": "x"}
    salida = _limpio(_evento([["X-Reenviado", SECRETO], ["Accept", "x"]]))
    assert salida["request"]["headers"] == [["Accept", "x"]]


def test_el_valor_coincidente_en_el_env_del_pedido_se_limpia():
    evento = {"request": {"env": {"HTTP_X_ALGO": SECRETO, "SERVER_NAME": "t"}, "headers": {}}}
    assert SECRETO not in repr(_limpio(evento))


def test_un_valor_parecido_no_se_borra():
    salida = _limpio(_evento({"X-Otro": SECRETO + "x", "Accept": "x"}))
    assert salida["request"]["headers"] == {"X-Otro": SECRETO + "x", "Accept": "x"}


def test_no_modifica_el_evento_original():
    original = _evento({NOMBRE: SECRETO})
    _limpio(original)
    assert original["request"]["headers"] == {NOMBRE: SECRETO}


def test_sin_configuracion_de_origen_no_rompe_nada():
    salida = sentry_before_send(_evento({"Accept": "x"}))
    assert salida["request"]["headers"] == {"Accept": "x"}
    assert sentry_before_send(_evento({"Accept": "x"}), None, cabecera_secreta=None)["request"]["headers"] == {
        "Accept": "x"
    }


def test_evento_sin_request_o_con_headers_raros_no_rompe():
    assert _limpio({"message": "hola"}) == {"message": "hola"}
    assert _limpio({"request": {}}) == {"request": {}}
    assert _limpio({"request": {"headers": None}}) == {"request": {"headers": None}}
    assert _limpio({"request": {"headers": [["solo-uno"]]}})["request"]["headers"] == [["solo-uno"]]


def test_iniciar_sentry_pasa_la_cabecera_al_before_send():
    with patch("turnos_observabilidad.sentry.sentry_sdk.init") as init:
        assert iniciar_sentry("https://k@sentry.test/1", "svc", cabecera_secreta=CABECERA) is True
    hook = init.call_args.kwargs["before_send"]
    salida = hook(_evento({NOMBRE: SECRETO}), None)
    assert SECRETO not in repr(salida)


def test_iniciar_sentry_sin_cabecera_sigue_funcionando_en_desarrollo():
    with patch("turnos_observabilidad.sentry.sentry_sdk.init") as init:
        iniciar_sentry("https://k@sentry.test/1", "svc")
    hook = init.call_args.kwargs["before_send"]
    assert hook(_evento({"Accept": "x"}), None)["request"]["headers"] == {"Accept": "x"}
