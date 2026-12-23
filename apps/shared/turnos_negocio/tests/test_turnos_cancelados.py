"""Aviso agrupado de cancelación: texto, límites del canal, sanitizado y formato compacto de los `params`."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from turnos_negocio import (
    LIMITE_MENSAJE,
    MAX_TURNOS_AGRUPADOS,
    DemasiadosTurnosCancelados,
    ParametrosDeAvisoInvalidos,
    ServicioDeTurnoInvalido,
    SinTurnosCancelados,
    TurnoCancelado,
    TurnoCanceladoSinZona,
    TurnosCanceladosInvalidos,
    mensaje_turnos_cancelados,
    normalizar_turnos,
    params_de_turnos_cancelados,
    turnos_de_params,
    validar_parametros_del_aviso,
)
from turnos_negocio.turnos_cancelados import LimiteDeMensajeInvalido, ParamsDeTurnosDemasiadoGrandes

UTC = timezone.utc  # noqa: UP017
BASE = datetime(2026, 10, 21, 15, 30, tzinfo=UTC)  # miércoles 21/10 12:30 en Buenos Aires


def _turno(horas=0, servicio="Corte"):
    return TurnoCancelado(BASE + timedelta(hours=horas), servicio)


def test_con_un_solo_turno_el_texto_es_el_individual_en_singular():
    assert mensaje_turnos_cancelados([_turno()]) == "Tu turno de Corte del 21/10/2026 12:30 fue cancelado."


def test_con_varios_turnos_lista_fecha_hora_y_servicio_del_mas_proximo_al_mas_lejano():
    texto = mensaje_turnos_cancelados([_turno(24, "Color"), _turno(0, "Corte")])
    assert texto == ("Se cancelaron tus 2 turnos:\n- 21/10/2026 12:30: Corte\n- 22/10/2026 12:30: Color")


def test_dos_turnos_distintos_con_el_mismo_inicio_y_servicio_no_se_colapsan():
    assert len(normalizar_turnos([_turno(), _turno(), _turno(0, "Color")])) == 3
    texto = mensaje_turnos_cancelados([_turno(), _turno()])
    assert texto.startswith("Se cancelaron tus 2 turnos:") and texto.count("- 21/10/2026 12:30: Corte") == 2


def test_los_params_conservan_los_turnos_repetidos_y_ida_y_vuelta_da_la_misma_cantidad():
    campos = params_de_turnos_cancelados([_turno(), _turno()])
    assert campos["servicios"] == ["Corte"] and len(campos["turnos"]) == 2
    assert len(turnos_de_params(campos["servicios"], campos["turnos"])) == 2


def test_el_inicio_se_unifica_en_utc_sin_importar_la_zona_del_dato():
    otra_zona = datetime(2026, 10, 21, 12, 30, tzinfo=timezone(timedelta(hours=-3)))
    unificados = normalizar_turnos([_turno(), TurnoCancelado(otra_zona, "Corte")])
    assert len(unificados) == 2 and unificados[0].inicio == unificados[1].inicio


def test_el_tope_de_turnos_del_pedido_en_bloque_entra_en_el_limite_o_lo_dice():
    turnos = [_turno(i, f"Servicio con nombre bastante largo {i:02d} extra") for i in range(MAX_TURNOS_AGRUPADOS)]
    texto = mensaje_turnos_cancelados(turnos)
    assert len(texto) <= LIMITE_MENSAJE
    assert texto.startswith(f"Se cancelaron tus {MAX_TURNOS_AGRUPADOS} turnos:")
    if "más que no entran" in texto:
        lineas = [linea for linea in texto.splitlines() if linea.startswith("- ")]
        assert f"y {MAX_TURNOS_AGRUPADOS - len(lineas)} más" in texto


def test_con_el_tope_de_turnos_y_nombres_cortos_sale_la_lista_completa():
    texto = mensaje_turnos_cancelados([_turno(i) for i in range(MAX_TURNOS_AGRUPADOS)])
    assert len([linea for linea in texto.splitlines() if linea.startswith("- ")]) == MAX_TURNOS_AGRUPADOS
    assert "más que no entran" not in texto


def test_un_limite_chico_recorta_y_lo_dice_sin_cortar_nunca_a_la_mitad_de_una_linea():
    turnos = [_turno(i) for i in range(10)]
    texto = mensaje_turnos_cancelados(turnos, limite=200)
    assert len(texto) <= 200
    lineas = texto.splitlines()
    assert lineas[-1].startswith("... y ") and "más que no entran" in lineas[-1]
    cuerpo = lineas[1:-1]
    assert all(linea.startswith("- ") and linea.endswith(": Corte") for linea in cuerpo)
    assert f"y {10 - len(cuerpo)} más" in lineas[-1]


@pytest.mark.parametrize("limite", [0, 199, -1, True, "4096", None, 4096.0])
def test_un_limite_invalido_es_un_error_de_dominio(limite):
    with pytest.raises(LimiteDeMensajeInvalido) as error:
        mensaje_turnos_cancelados([_turno()], limite=limite)
    assert error.value.codigo == "limite_invalido"


def test_sin_turnos_es_un_error_de_dominio():
    with pytest.raises(SinTurnosCancelados) as error:
        mensaje_turnos_cancelados([])
    assert error.value.codigo == "sin_turnos"


def test_pasarse_del_tope_es_un_error_de_dominio_y_justo_en_el_tope_no():
    normalizar_turnos([_turno(i) for i in range(MAX_TURNOS_AGRUPADOS)])
    with pytest.raises(DemasiadosTurnosCancelados) as error:
        normalizar_turnos([_turno(i) for i in range(MAX_TURNOS_AGRUPADOS + 1)])
    assert error.value.codigo == "demasiados_turnos"


def test_un_inicio_sin_zona_es_un_error_de_dominio():
    with pytest.raises(TurnoCanceladoSinZona) as error:
        normalizar_turnos([TurnoCancelado(datetime(2026, 10, 21, 12, 30), "Corte")])
    assert error.value.codigo == "inicio_sin_zona"


@pytest.mark.parametrize("servicio", ["", "   ", "\u200b\n\t", None, 7])
def test_un_servicio_vacio_o_que_no_es_texto_es_un_error_de_dominio(servicio):
    with pytest.raises(ServicioDeTurnoInvalido) as error:
        normalizar_turnos([TurnoCancelado(BASE, servicio)])
    assert error.value.codigo == "servicio_invalido"


def test_el_servicio_no_puede_partir_una_linea_ni_disfrazar_el_texto():
    texto = mensaje_turnos_cancelados([_turno(0, "Corte\n- 01/01/2030 00:00: Falso\r\u202eX\u200b"), _turno(1)])
    assert len(texto.splitlines()) == 3
    assert "\u202e" not in texto and "\u200b" not in texto and "\r" not in texto


def test_el_marcado_no_se_interpreta_porque_el_texto_es_plano_y_se_conserva_tal_cual():
    texto = mensaje_turnos_cancelados([_turno(0, "<b>Corte</b> & Co"), _turno(1)])
    assert "<b>Corte</b> & Co" in texto


def test_un_servicio_largo_se_acota_con_puntos_suspensivos():
    texto = mensaje_turnos_cancelados([_turno(0, "x" * 500)])
    assert "x" * 39 + "…" in texto and "x" * 41 not in texto


def test_los_params_son_compactos_sin_repetir_servicios_y_ordenados():
    campos = params_de_turnos_cancelados([_turno(5, "Color"), _turno(0, "Corte"), _turno(1, "Corte")])
    assert campos["servicios"] == ["Corte", "Color"]
    assert [par[1] for par in campos["turnos"]] == [0, 0, 1]
    assert campos["turnos"][0][0] == int(BASE.timestamp())


def test_los_params_del_tope_entran_en_el_limite_de_la_tabla_incluso_con_servicios_distintos():
    turnos = [_turno(i, f"{i:02d}" + "s" * 60) for i in range(MAX_TURNOS_AGRUPADOS)]
    params = {"booking_id": str(uuid.uuid4()), "inicio": BASE.isoformat(), **params_de_turnos_cancelados(turnos)}
    assert len(json.dumps(params)) <= 4000


def test_ida_y_vuelta_por_los_params_validados_del_enviador():
    original = [_turno(0, "Corte"), _turno(3, "Color")]
    params = {"booking_id": str(uuid.uuid4()), "inicio": BASE.isoformat(), **params_de_turnos_cancelados(original)}
    validados = validar_parametros_del_aviso({"params": json.dumps(params)})
    assert turnos_de_params(validados.servicios, validados.turnos) == tuple(original)


def test_un_aviso_individual_no_es_agrupado():
    validados = validar_parametros_del_aviso({"params": {"booking_id": str(uuid.uuid4())}})
    assert validados.turnos is None and turnos_de_params(validados.servicios, validados.turnos) is None


@pytest.mark.parametrize(
    "extra",
    [
        {"turnos": []},
        {"turnos": [[1, 0]]},  # sin servicios
        {"servicios": ["a"], "turnos": [[1, 1]]},  # posición fuera de lista
        {"servicios": ["a"], "turnos": [[1, -1]]},
        {"servicios": ["a"], "turnos": [["x", 0]]},
        {"servicios": ["a"], "turnos": [[1, 0, 2]]},
        {"servicios": [1], "turnos": [[1, 0]]},
        {"servicios": ["a"], "turnos": "no"},
    ],
)
def test_params_agrupados_malformados_se_rechazan_nombrando_el_campo_sin_valores(extra):
    with pytest.raises(ParametrosDeAvisoInvalidos) as error:
        validar_parametros_del_aviso({"params": {"booking_id": str(uuid.uuid4()), **extra}})
    assert error.value.campos and all(campo.split(".")[0] in {"turnos", "servicios"} for campo in error.value.campos)


def test_una_fecha_fuera_de_rango_en_los_params_es_un_error_de_dominio():
    with pytest.raises(TurnosCanceladosInvalidos):
        turnos_de_params(["a"], [[10**18, 0]])


def test_servicios_demasiado_largos_no_entran_en_los_params():
    # con el nombre acotado a 40 caracteres el tope de 50 siempre entra: se prueba el borde con el límite forzado
    import turnos_negocio.turnos_cancelados as modulo

    original = modulo.MAX_CARACTERES_PARAMS
    modulo.MAX_CARACTERES_PARAMS = 300
    try:
        with pytest.raises(ParamsDeTurnosDemasiadoGrandes) as error:
            params_de_turnos_cancelados([_turno(i, f"{i:02d}" + "s" * 30) for i in range(20)])
        assert error.value.codigo == "params_demasiado_grandes"
    finally:
        modulo.MAX_CARACTERES_PARAMS = original


def test_el_texto_no_lleva_datos_del_cliente_porque_no_los_recibe():
    import inspect

    assert set(inspect.signature(mensaje_turnos_cancelados).parameters) == {"turnos", "limite"}
    assert set(TurnoCancelado.__dataclass_fields__) == {"inicio", "servicio"}
