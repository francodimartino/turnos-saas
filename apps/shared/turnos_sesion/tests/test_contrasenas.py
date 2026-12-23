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


def test_un_espacio_cuenta_como_simbolo_y_las_clases_pueden_ser_unicode():
    assert cumple_la_politica("Abcdefghijk 1")
    assert cumple_la_politica("Ñandú-Ñandú-9a")
