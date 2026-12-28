"""La política de contraseñas del panel: el largo y las cuatro clases, y los bordes."""

import pytest

from turnos_sesion.contrasenas import LARGO_MAXIMO_BYTES, LARGO_MINIMO_CONTRASENA, cumple_la_politica

BASE = "Aa1!"


def _de_largo(n: int) -> str:
    return BASE + "x" * (n - len(BASE))


def test_el_borde_del_largo_minimo():
    assert cumple_la_politica(_de_largo(LARGO_MINIMO_CONTRASENA))
    assert not cumple_la_politica(_de_largo(LARGO_MINIMO_CONTRASENA - 1))


def test_el_borde_del_largo_maximo_cuenta_bytes_no_caracteres():
    assert cumple_la_politica(_de_largo(LARGO_MAXIMO_BYTES))
    assert not cumple_la_politica(_de_largo(LARGO_MAXIMO_BYTES + 1))
    assert not cumple_la_politica(BASE + "ñ" * 40)  # 44 caracteres pero 84 bytes


@pytest.mark.parametrize(
    "contrasena",
    ["", " " * 20, "abcdefghijkl1!", "ABCDEFGHIJKL1!", "Abcdefghijkl!!", "Abcdefghijkl12", "A" * 5 + "a" * 5 + "1" * 5],
)
def test_falta_una_clase_de_caracteres_o_no_hay_nada(contrasena):
    assert not cumple_la_politica(contrasena)


@pytest.mark.parametrize(
    "contrasena",
    [
        "Aa1 aaaaaaaaa",  # el espacio no es un símbolo de Supabase
        "Ññ1!aaaaaaaa",  # una mayúscula no ASCII no cuenta como mayúscula
        "aA1ñ" * 4,  # la ñ no es un símbolo
        "Abcdefghijk٣!",  # un dígito no ASCII no cuenta como número
    ],
)
def test_solo_cuentan_los_conjuntos_de_supabase(contrasena):
    assert not cumple_la_politica(contrasena)


@pytest.mark.parametrize("simbolo", list("!@#$%^&*()_+-=[]{};'\\:\"|<>?,./`~"))
def test_cada_simbolo_de_la_lista_de_supabase_cuenta(simbolo):
    assert cumple_la_politica("Abcdefghijk1" + simbolo)


def test_ascii_y_otros_caracteres_pueden_acompanar_a_las_cuatro_clases():
    assert cumple_la_politica("Abcdefghijk1!ñ é")
