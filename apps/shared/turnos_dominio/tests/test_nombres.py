"""Limpieza de un nombre de persona: la comparten la web de reservas y el bot."""

import pytest

from turnos_dominio.nombres import NombreNoValido, limpiar_nombre


@pytest.mark.parametrize(
    "nombre",
    [
        "Ana Prueba",
        "José Núñez",
        "Sinéad O'Connor",
        "D’Angelo",
        "Anne-Marie",
        "María de los Ángeles",
        "Владимир",
        "Γιώργος",
        "محمد",
        "דוד",
        "王伟",
        "김민준",
        "प्रिया",
        "Nguyễn Thị Hương",
    ],
)
def test_los_nombres_legitimos_se_conservan(nombre):
    assert limpiar_nombre(nombre) == nombre


def test_se_normaliza_a_nfc_y_se_recorta():
    assert limpiar_nombre("  Jose\u0301  ") == "José"


def test_sin_texto_devuelve_none():
    assert limpiar_nombre(None) is None


@pytest.mark.parametrize(
    "nombre",
    [
        "",
        "   ",
        "123",
        "...",
        "\U0001f600",
        "\u200b\u200b",
        "An\u200ba",
        "\u202eanA",
        "Ana\u202c",
        "\u2066Ana\u2069",
        "Ana\u200f",
        "\ufeffAna",
        "Ana\x00",
        "Ana\u2028Prueba",
        "\u3164",
        "\u2800Ana",
        "Ana\ufe0f",
        "a\u0301\u0301\u0301\u0301\u0301",
    ],
)
def test_lo_invisible_lo_que_invierte_el_texto_y_lo_sin_letras_se_rechaza(nombre):
    with pytest.raises(NombreNoValido):
        limpiar_nombre(nombre)
