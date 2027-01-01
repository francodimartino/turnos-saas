"""Render compartido de los avisos de turno: lo que envía el enviador coincide con el envío inmediato."""

from datetime import datetime, timezone

import pytest

from turnos_negocio import (
    PLANTILLA_AVISO_NEGOCIO_APROBACION,
    PLANTILLA_AVISO_NEGOCIO_CAMBIO_VENCIDO_CANCELADO,
    PLANTILLA_AVISO_NEGOCIO_CANCELACION,
    PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO,
    PLANTILLA_AVISO_NEGOCIO_RESERVA,
    PLANTILLA_CAMBIO_HORARIO_APROBADO,
    PLANTILLA_CAMBIO_HORARIO_RECHAZADO,
    PLANTILLA_CAMBIO_HORARIO_VENCIDO,
    PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO,
    PLANTILLA_RESERVA_CONFIRMADA,
    PLANTILLA_RESERVA_PENDIENTE,
    PLANTILLA_VENCIMIENTO,
    PLANTILLAS_DASHBOARD,
    TEXTO_CONFIRMADO,
    mensaje_aviso_turno,
    mensaje_vencimiento,
    plantillas_cliente,
    plantillas_conocidas,
    plantillas_negocio,
)

UTC = timezone.utc  # noqa: UP017
INICIO = datetime(2026, 10, 21, 15, 30, tzinfo=UTC)  # miércoles 21/10 12:30 en Buenos Aires


def test_vencimiento_usa_el_texto_compartido():
    assert mensaje_aviso_turno(PLANTILLA_VENCIMIENTO, servicio="Corte", profesional=None, inicio=INICIO) == (
        mensaje_vencimiento(INICIO, "Corte")
    )


@pytest.mark.parametrize("plantilla", sorted(PLANTILLAS_DASHBOARD))
def test_plantillas_del_dashboard(plantilla):
    texto = mensaje_aviso_turno(plantilla, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert "Corte" in texto and "21/10/2026 12:30" in texto
    assert "Ana" not in texto


def test_turno_cancelado_no_dice_quien_lo_cancelo_porque_lo_encolan_el_negocio_y_el_cliente():
    texto = mensaje_aviso_turno("turno_cancelado", servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Tu turno de Corte del 21/10/2026 12:30 fue cancelado."


def test_turno_movido_dice_el_horario_nuevo():
    texto = mensaje_aviso_turno("turno_movido", servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Tu turno de Corte fue movido para el 21/10/2026 12:30."


def test_reserva_confirmada_lleva_servicio_profesional_y_fecha_del_bot():
    texto = mensaje_aviso_turno(PLANTILLA_RESERVA_CONFIRMADA, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == f"{TEXTO_CONFIRMADO}\nCorte con Ana, miércoles 21/10 a las 12:30."


def test_reserva_pendiente_dice_hasta_cuando_se_aprueba():
    vence = datetime(2026, 10, 20, 15, 30, tzinfo=UTC)
    texto = mensaje_aviso_turno(
        PLANTILLA_RESERVA_PENDIENTE, servicio="Corte", profesional="Ana", inicio=INICIO, vence=vence
    )
    assert "antes del martes 20/10 a las 12:30" in texto and texto.endswith(
        "Corte con Ana, miércoles 21/10 a las 12:30."
    )


def test_plantilla_desconocida_devuelve_none_y_las_conocidas_son_todas_renderizables():
    assert mensaje_aviso_turno("otra", servicio="x", profesional=None, inicio=INICIO) is None
    for plantilla in plantillas_conocidas():
        assert mensaje_aviso_turno(plantilla, servicio="x", profesional="y", inicio=INICIO) is not None


# --- Avisos nuevos: cambio de horario (al cliente) y avisos al negocio -----------------------------------------------


def test_cambio_horario_aprobado_dice_el_horario_nuevo():
    texto = mensaje_aviso_turno(PLANTILLA_CAMBIO_HORARIO_APROBADO, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Tu cambio de horario de Corte fue aprobado: tu turno quedó para el 21/10/2026 12:30."


def test_cambio_horario_rechazado_dice_que_el_turno_sigue_como_estaba():
    texto = mensaje_aviso_turno(PLANTILLA_CAMBIO_HORARIO_RECHAZADO, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "El negocio no aprobó el cambio de horario de tu turno de Corte: sigue para el 21/10/2026 12:30."


def test_cambio_horario_vencido_dice_que_el_turno_sigue_como_estaba():
    texto = mensaje_aviso_turno(PLANTILLA_CAMBIO_HORARIO_VENCIDO, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == (
        "Tu pedido de cambio de horario de Corte venció sin respuesta del negocio: tu turno sigue para el "
        "21/10/2026 12:30."
    )


def test_cambio_horario_vencido_cancelado_dice_que_el_turno_se_cancelo_y_con_que_negocio():
    texto = mensaje_aviso_turno(
        PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO,
        servicio="Corte",
        profesional="Ana",
        inicio=INICIO,
        negocio="Peluquería Sol",
    )
    assert texto == (
        "Tu pedido de cambio de horario de Corte en Peluquería Sol venció sin respuesta y el horario original de tu "
        "turno (21/10/2026 12:30) ya había pasado: el turno quedó cancelado."
    )


def test_cambio_horario_vencido_cancelado_sin_nombre_de_negocio_usa_el_generico():
    texto = mensaje_aviso_turno(
        PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO, servicio="Corte", profesional="Ana", inicio=INICIO
    )
    assert "en el negocio venció" in texto and "None" not in texto


def test_el_nombre_del_negocio_con_llaves_no_rompe_el_texto():
    texto = mensaje_aviso_turno(
        PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO,
        servicio="Corte",
        profesional=None,
        inicio=INICIO,
        negocio="{servicio} {0} {x}",
    )
    assert "{servicio} {0} {x}" in texto


def test_aviso_al_negocio_por_cambio_vencido_cancelado_no_lleva_datos_de_la_persona():
    texto = mensaje_aviso_turno(
        PLANTILLA_AVISO_NEGOCIO_CAMBIO_VENCIDO_CANCELADO,
        servicio="Corte",
        profesional="Ana",
        inicio=INICIO,
        negocio="Peluquería Sol",
    )
    assert texto == (
        "Se canceló un turno de Corte con Ana del miércoles 21/10 a las 12:30: el cambio de horario que pidió la "
        "persona venció sin respuesta y el horario original ya había pasado."
    )


def test_aviso_al_negocio_por_reserva():
    texto = mensaje_aviso_turno(PLANTILLA_AVISO_NEGOCIO_RESERVA, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Nueva reserva: Corte con Ana, miércoles 21/10 a las 12:30."


def test_aviso_al_negocio_por_cancelacion():
    texto = mensaje_aviso_turno(PLANTILLA_AVISO_NEGOCIO_CANCELACION, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Se canceló un turno de Corte con Ana del miércoles 21/10 a las 12:30."


def test_aviso_al_negocio_por_movimiento():
    texto = mensaje_aviso_turno(PLANTILLA_AVISO_NEGOCIO_MOVIMIENTO, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Se movió un turno de Corte con Ana: ahora es el miércoles 21/10 a las 12:30."


def test_aviso_al_negocio_por_pedido_de_aprobacion():
    texto = mensaje_aviso_turno(PLANTILLA_AVISO_NEGOCIO_APROBACION, servicio="Corte", profesional="Ana", inicio=INICIO)
    assert texto == "Hay un turno de Corte con Ana, miércoles 21/10 a las 12:30, pendiente de tu aprobación."


def test_aviso_al_negocio_sin_profesional_usa_el_generico():
    texto = mensaje_aviso_turno(PLANTILLA_AVISO_NEGOCIO_RESERVA, servicio="Corte", profesional=None, inicio=INICIO)
    assert texto == "Nueva reserva: Corte con el profesional, miércoles 21/10 a las 12:30."


def test_todas_las_plantillas_de_cliente_y_de_negocio_se_renderizan():
    for plantilla in plantillas_cliente() | plantillas_negocio():
        texto = mensaje_aviso_turno(plantilla, servicio="Corte", profesional="Ana", inicio=INICIO)
        # el aviso de cambio de persona dice quién atiende y cuándo, no el servicio
        esperado = "Ana" if plantilla == "turno_reasignado" else "Corte"
        assert texto is not None and esperado in texto, plantilla


def test_los_conjuntos_de_plantillas_son_disjuntos_y_el_de_cliente_incluye_los_conocidos():
    assert plantillas_conocidas() <= plantillas_cliente()
    assert not plantillas_cliente() & plantillas_negocio()
    assert plantillas_cliente() - plantillas_conocidas() == {
        PLANTILLA_CAMBIO_HORARIO_APROBADO,
        PLANTILLA_CAMBIO_HORARIO_RECHAZADO,
        PLANTILLA_CAMBIO_HORARIO_VENCIDO,
        PLANTILLA_CAMBIO_HORARIO_VENCIDO_CANCELADO,
    }
    assert len(plantillas_negocio()) == 5


def test_plantillas_conocidas_no_incluye_las_de_cambio_de_horario_ni_las_del_negocio():
    assert PLANTILLA_CAMBIO_HORARIO_APROBADO not in plantillas_conocidas()
    assert PLANTILLA_AVISO_NEGOCIO_RESERVA not in plantillas_conocidas()


def test_parametros_e_inicio_del_aviso_aceptan_el_json_como_texto_o_ya_decodificado():
    from turnos_negocio import inicio_del_aviso, parametros_del_aviso

    destino = {"starts_at": INICIO}
    por_texto = {"params": '{"booking_id": "x", "inicio": "2026-10-22T09:00:00+00:00"}'}
    ya_decodificado = {"params": {"inicio": "2026-10-22T09:00:00+00:00"}}
    assert parametros_del_aviso(por_texto)["booking_id"] == "x"
    assert inicio_del_aviso(por_texto, destino) == inicio_del_aviso(ya_decodificado, destino)
    assert inicio_del_aviso(por_texto, destino).day == 22


def test_sin_inicio_valido_el_aviso_usa_el_del_turno():
    from turnos_negocio import inicio_del_aviso, parametros_del_aviso

    destino = {"starts_at": INICIO}
    for params in ("{}", '{"inicio": "no es una fecha"}', "[1]"):
        assert inicio_del_aviso({"params": params}, destino) == INICIO
    assert parametros_del_aviso({"params": "[1]"}) == {}
