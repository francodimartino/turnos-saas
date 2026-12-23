"""Limpieza de lo que los tests de integración dejan en el registro del tope general de pedidos de código.

`pedidos_codigo_web_global` no es de ningún negocio, así que el borrado de los negocios de cada test no lo alcanza:
sin esto, los pedidos de un mismo email de pruebas se acumularían entre tests y harían saltar el tope general.
"""

import os

import pytest


@pytest.fixture(autouse=True)
async def _sin_pedidos_globales_de_otros_tests(request, conectar_dsn):
    if "integracion" not in request.keywords or not os.environ.get("DATABASE_URL"):
        yield
        return
    pytest.importorskip("asyncpg")

    async def _vaciar() -> None:
        # la fábrica cierra la conexión al terminar el test; acá se cierra apenas se usa, también ante falla
        conn = await conectar_dsn(os.environ["DATABASE_URL"])
        try:
            await conn.execute("delete from public.pedidos_codigo_web_global")
        finally:
            await conn.close()

    await _vaciar()
    try:
        yield
    finally:
        await _vaciar()
