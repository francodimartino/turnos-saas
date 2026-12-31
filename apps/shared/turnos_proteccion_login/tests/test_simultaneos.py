"""Tope de pedidos en curso a la vez por clave."""

import pytest

from turnos_proteccion_login import PedidosSimultaneos


def test_admite_hasta_el_maximo_de_una_clave_y_no_mas():
    tope = PedidosSimultaneos(2)
    with tope.lugar("a") as primero, tope.lugar("a") as segundo, tope.lugar("a") as tercero:
        assert (primero, segundo, tercero) == (True, True, False)


def test_el_lugar_se_libera_al_salir_y_un_rechazo_no_lo_consume():
    tope = PedidosSimultaneos(1)
    with tope.lugar("a"):
        with tope.lugar("a") as rechazado:
            assert rechazado is False
        with tope.lugar("a") as sigue_lleno:
            assert sigue_lleno is False
    with tope.lugar("a") as libre:
        assert libre is True


def test_un_pedido_que_falla_tambien_libera_su_lugar():
    tope = PedidosSimultaneos(1)
    with pytest.raises(RuntimeError), tope.lugar("a"):
        raise RuntimeError("falla")
    with tope.lugar("a") as libre:
        assert libre is True


def test_cada_clave_tiene_su_cupo_y_sin_pedidos_en_curso_no_queda_nada_guardado():
    tope = PedidosSimultaneos(1)
    with tope.lugar("a") as a, tope.lugar("b") as b:
        assert (a, b) == (True, True)
        assert tope.cantidad_claves() == 2
    assert tope.cantidad_claves() == 0
