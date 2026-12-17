"""Esperas que no se sueltan: cierres que tienen que terminar aunque cancelen otra vez al que espera."""

import asyncio
from typing import Any


async def esperar_hasta_el_final(tarea: "asyncio.Future[Any]") -> None:
    """Espera a que `tarea` termine, sin cancelarla, aunque cancelen al que espera una o más veces.

    `asyncio.shield` protege a la tarea de la primera cancelación, pero una segunda, mientras se espera su cierre, corta
    la espera y deja el cierre corriendo suelto (nadie lo espera: el resto del código sigue leyendo o cerrando la fila
    antes de que esa escritura termine). Acá cada cancelación se anota y se vuelve a esperar; al terminar la tarea,
    si hubo alguna, se vuelve a lanzar `CancelledError` para que el corte siga su camino. El resultado o el error de la
    tarea lo lee quien llama.
    """
    cancelado = False
    while not tarea.done():
        try:
            await asyncio.wait({tarea})
        except asyncio.CancelledError:
            cancelado = True
    if cancelado:
        raise asyncio.CancelledError
