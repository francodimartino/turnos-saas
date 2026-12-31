"""Tope de pedidos en curso a la vez por clave."""

import asyncio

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


# --- con espera en la fila ------------------------------------------------------------------------------------------


async def _quien_entra(tope: PedidosSimultaneos, entraron: list, nombre: str, **opciones) -> bool:
    async with tope.lugar_en_fila("a", **opciones) as hay_lugar:
        if hay_lugar:
            entraron.append(nombre)
            await asyncio.sleep(0)
        return hay_lugar


async def _en_fila(tope: PedidosSimultaneos, entraron: list, nombre: str, **opciones) -> asyncio.Task:
    tarea = asyncio.create_task(_quien_entra(tope, entraron, nombre, **opciones))
    await asyncio.sleep(0)
    return tarea


def _sin_nada_retenido(tope: PedidosSimultaneos) -> bool:
    with tope.lugar("a") as libre:
        assert libre is True
    return tope.cantidad_claves() == 0


async def test_la_fila_entrega_el_lugar_en_orden_de_llegada():
    tope, entraron = PedidosSimultaneos(1, espera_seg=30, max_en_fila=5), []
    with tope.lugar("a"):
        tareas = [await _en_fila(tope, entraron, n) for n in ("primero", "segundo", "tercero")]
        assert entraron == []

    assert await asyncio.wait_for(asyncio.gather(*tareas), timeout=8) == [True, True, True]
    assert entraron == ["primero", "segundo", "tercero"]
    assert _sin_nada_retenido(tope)


async def test_el_que_se_cancela_esperando_no_queda_en_la_fila_ni_retiene_un_lugar():
    tope, entraron = PedidosSimultaneos(1, espera_seg=30, max_en_fila=1), []
    with tope.lugar("a"):
        cancelada = await _en_fila(tope, entraron, "cancelada")
        cancelada.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelada
        otra = await _en_fila(tope, entraron, "otra")  # la fila de un solo puesto quedó libre
        assert not otra.done()

    assert await asyncio.wait_for(otra, timeout=8) is True
    assert entraron == ["otra"]
    assert _sin_nada_retenido(tope)


async def test_el_que_se_cancela_justo_al_recibir_el_lugar_se_lo_pasa_al_siguiente():
    tope, entraron = PedidosSimultaneos(1, espera_seg=30, max_en_fila=5), []
    with tope.lugar("a"):
        cancelada = await _en_fila(tope, entraron, "cancelada")
        siguiente = await _en_fila(tope, entraron, "siguiente")
    cancelada.cancel()  # el lugar ya es suyo y todavía no corrió

    with pytest.raises(asyncio.CancelledError):
        await cancelada
    assert await asyncio.wait_for(siguiente, timeout=8) is True
    assert entraron == ["siguiente"]
    assert _sin_nada_retenido(tope)


async def test_sin_lugar_tras_la_espera_no_entra_ni_queda_en_la_fila():
    tope, entraron = PedidosSimultaneos(1, espera_seg=0.01, max_en_fila=5), []
    with tope.lugar("a"):
        tarde = await _en_fila(tope, entraron, "tarde")
        assert await asyncio.wait_for(tarde, timeout=8) is False

    assert entraron == []
    assert _sin_nada_retenido(tope)


async def test_sin_rechazo_espera_mas_que_el_plazo_y_aunque_la_fila_este_llena():
    tope, entraron = PedidosSimultaneos(1, espera_seg=0.01, max_en_fila=0), []
    with tope.lugar("a"):
        obligatoria = await _en_fila(tope, entraron, "obligatoria", sin_rechazo=True)
        await asyncio.sleep(0.05)
        assert not obligatoria.done()

    assert await asyncio.wait_for(obligatoria, timeout=8) is True
    assert _sin_nada_retenido(tope)


async def test_sin_tope_de_fila_entra_en_una_fila_llena_pero_respeta_el_plazo():
    tope, entraron = PedidosSimultaneos(1, espera_seg=0.05, max_en_fila=0), []
    with tope.lugar("a"):
        assert await (await _en_fila(tope, entraron, "rechazada")) is False
        vencida = await _en_fila(tope, entraron, "vencida", sin_tope_de_fila=True)
        assert not vencida.done()
        assert await asyncio.wait_for(vencida, timeout=8) is False
        admitida = await _en_fila(tope, entraron, "admitida", sin_tope_de_fila=True)

    assert await asyncio.wait_for(admitida, timeout=8) is True
    assert entraron == ["admitida"]
    assert _sin_nada_retenido(tope)
