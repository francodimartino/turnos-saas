"""Los `params` de una fila del outbox se validan contra un esquema antes de usarse.

Elección de `extra`: los campos de más se IGNORAN (los `params` los escribe el propio sistema y pueden crecer sin romper
a quien lee: `inicio_propuesto` ya es uno de ellos). Los tipos incorrectos y el `booking_id` ausente se RECHAZAN con
`ParametrosDeAvisoInvalidos`, cuyo mensaje nombra los campos pero nunca trae sus valores.
"""

import json
import uuid
from datetime import datetime, timezone

import pytest

from turnos_negocio import ParametrosDeAvisoInvalidos, validar_parametros_del_aviso

BOOKING = uuid.uuid4()
INICIO = "2031-03-01T10:00:00+00:00"


def _fila(params):
    return {"params": params if isinstance(params, str) else json.dumps(params)}


def test_params_validos_como_texto_o_ya_decodificados():
    ok = {"booking_id": str(BOOKING), "inicio": INICIO}
    por_texto = validar_parametros_del_aviso(_fila(ok))
    ya_decodificado = validar_parametros_del_aviso({"params": ok})
    assert por_texto == ya_decodificado
    assert por_texto.booking_id == BOOKING
    assert por_texto.inicio == datetime(2031, 3, 1, 10, 0, tzinfo=timezone.utc)  # noqa: UP017


def test_la_sincronizacion_de_calendar_solo_lleva_el_turno():
    p = validar_parametros_del_aviso(_fila({"booking_id": str(BOOKING)}))
    assert p.inicio is None and p.inicio_propuesto is None


def test_el_cambio_de_horario_lleva_el_inicio_propuesto():
    p = validar_parametros_del_aviso(
        _fila({"booking_id": str(BOOKING), "inicio": INICIO, "inicio_propuesto": "2031-03-02T10:00:00+00:00"})
    )
    assert p.inicio_propuesto is not None and p.inicio_propuesto.day == 2


def test_los_campos_de_mas_se_ignoran():
    p = validar_parametros_del_aviso(
        _fila({"booking_id": str(BOOKING), "inicio": INICIO, "campo_nuevo": {"a": [1, 2]}, "otro": None})
    )
    assert p.booking_id == BOOKING


def test_un_campo_de_mas_grande_se_ignora_mientras_entre_en_el_tope():
    p = validar_parametros_del_aviso(_fila({"booking_id": str(BOOKING), "relleno": "x" * 3500}))
    assert p.booking_id == BOOKING


@pytest.mark.parametrize(
    "params",
    [
        pytest.param("", id="texto_vacio"),
        pytest.param("{}", id="objeto_vacio"),
        pytest.param("[]", id="lista_vacia"),
        pytest.param("[1]", id="lista"),
        pytest.param("null", id="nulo"),
        pytest.param("5", id="numero"),
        pytest.param('"texto"', id="texto"),
        pytest.param("no es json", id="no_es_json"),
        pytest.param("{", id="json_cortado"),
        pytest.param(None, id="none"),
        pytest.param({"booking_id": 5}, id="booking_id_numerico"),
        pytest.param({"booking_id": None}, id="booking_id_nulo"),
        pytest.param({"booking_id": ["x"]}, id="booking_id_lista"),
        pytest.param({"booking_id": "no-es-un-uuid"}, id="booking_id_mal_formado"),
        pytest.param({"booking_id": ""}, id="booking_id_vacio"),
        pytest.param({"inicio": INICIO}, id="sin_booking_id"),
        pytest.param({"booking_id": str(BOOKING), "inicio": 1772359200}, id="inicio_numerico"),
        pytest.param({"booking_id": str(BOOKING), "inicio": ["x"]}, id="inicio_lista"),
        pytest.param({"booking_id": str(BOOKING), "inicio": "ayer"}, id="inicio_no_es_fecha"),
        pytest.param({"booking_id": str(BOOKING), "inicio": ""}, id="inicio_vacio"),
        pytest.param({"booking_id": str(BOOKING), "inicio": "2031-03-01T10:00:00"}, id="inicio_sin_zona"),
        pytest.param({"booking_id": str(BOOKING), "inicio": True}, id="inicio_booleano"),
        pytest.param(
            {"booking_id": str(BOOKING), "inicio": INICIO, "inicio_propuesto": "mañana"}, id="propuesto_no_es_fecha"
        ),
        pytest.param({"booking_id": str(BOOKING), "relleno": "x" * 5000}, id="enorme"),
        pytest.param("[" * 50_000, id="anidado_sin_cerrar"),
        pytest.param("[" * 50_000 + "]" * 50_000, id="anidado_profundo"),
    ],
)
def test_params_invalidos_levantan_el_error_de_dominio(params):
    with pytest.raises(ParametrosDeAvisoInvalidos):
        validar_parametros_del_aviso({"params": params} if not isinstance(params, dict) else _fila(params))


def test_el_error_nombra_los_campos_pero_no_filtra_valores():
    secreto = "valor-que-no-debe-salir"
    with pytest.raises(ParametrosDeAvisoInvalidos) as e:
        validar_parametros_del_aviso(_fila({"booking_id": secreto, "inicio": secreto}))
    assert set(e.value.campos) == {"booking_id", "inicio"}
    assert secreto not in str(e.value) and secreto not in repr(e.value)
