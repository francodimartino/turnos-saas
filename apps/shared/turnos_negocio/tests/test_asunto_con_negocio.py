"""El asunto del email lleva el nombre del negocio, saneado: una línea, sin caracteres de control y de largo acotado."""

import pytest

from turnos_negocio import (
    MAX_NOMBRE_NEGOCIO_ASUNTO,
    asunto_aviso_turno,
    asunto_con_negocio,
    nombre_negocio_para_asunto,
    plantillas_cliente,
    plantillas_negocio,
)


def test_el_asunto_lleva_el_nombre_del_negocio():
    assert asunto_con_negocio("Tu turno fue confirmado", "Peluquería Sol") == "Tu turno fue confirmado · Peluquería Sol"


@pytest.mark.parametrize("nombre", [None, "", "   ", "\n\t", "\u202e\u200b"])
def test_sin_nombre_util_el_asunto_queda_como_estaba(nombre):
    assert asunto_con_negocio("Tu turno fue confirmado", nombre) == "Tu turno fue confirmado"


@pytest.mark.parametrize("separador", ["\n", "\r\n", "\r", "\u2028", "\u2029", "\x0b", "\x0c", "\x85", "\x00"])
def test_un_salto_de_linea_o_un_control_no_llega_al_asunto(separador):
    asunto = asunto_con_negocio("Se movió un turno", f"Sol{separador}Bcc: otro@x.test")
    assert asunto == "Se movió un turno · Sol Bcc: otro@x.test"
    assert len(asunto.splitlines()) == 1 and all(c.isprintable() for c in asunto)


def test_los_caracteres_de_formato_invisibles_se_quitan():
    # el reordenamiento bidireccional y el ancho cero no deben poder disfrazar el nombre
    assert nombre_negocio_para_asunto("\u202eSol\u200b") == "Sol"


def test_las_comillas_el_menor_y_el_ampersand_no_rompen_nada_y_no_se_interpretan():
    nombre = 'Sol & "Luna" <script>alert(1)</script>'
    assert asunto_con_negocio("Nueva reserva", nombre) == f"Nueva reserva · {nombre}"


def test_los_emojis_y_los_acentos_se_conservan():
    assert nombre_negocio_para_asunto("Uñas 💅 Ñandú") == "Uñas 💅 Ñandú"


def test_los_espacios_repetidos_se_unen_y_los_de_los_bordes_se_quitan():
    assert nombre_negocio_para_asunto("  Peluquería \t  Sol  ") == "Peluquería Sol"


def test_un_nombre_muy_largo_se_acota_y_termina_en_puntos_suspensivos():
    nombre = nombre_negocio_para_asunto("A" * 5000)
    assert len(nombre) == MAX_NOMBRE_NEGOCIO_ASUNTO and nombre.endswith("…")


def test_un_nombre_justo_en_el_borde_no_se_acota():
    justo = "B" * MAX_NOMBRE_NEGOCIO_ASUNTO
    assert nombre_negocio_para_asunto(justo) == justo
    assert nombre_negocio_para_asunto(justo + "B").endswith("…")


def test_acotar_no_deja_un_espacio_antes_de_los_puntos_suspensivos():
    nombre = nombre_negocio_para_asunto("A" * (MAX_NOMBRE_NEGOCIO_ASUNTO - 2) + " " + "B" * 20)
    assert not nombre.endswith(" …") and len(nombre) <= MAX_NOMBRE_NEGOCIO_ASUNTO


@pytest.mark.parametrize("plantilla", sorted(plantillas_cliente() | plantillas_negocio()))
def test_ningun_asunto_con_negocio_supera_un_largo_razonable(plantilla):
    asunto = asunto_con_negocio(asunto_aviso_turno(plantilla) or "", "N" * 10_000)
    assert len(asunto) <= 200 and "\n" not in asunto
