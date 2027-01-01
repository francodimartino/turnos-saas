"""Máximo de pedidos en curso a la vez por clave (una IP), en memoria.

No cuenta pedidos por ventana de tiempo sino los que todavía no terminaron: sirve para que un solo origen no acapare un
recurso chico, como las conexiones a la base. Se consulta antes de tomar el recurso y el lugar se libera al salir del
bloque, también si el pedido falla. `lugar` responde al instante; `lugar_en_fila` espera un rato a que se libere uno,
en orden de llegada y con un máximo de esperas por clave. El estado vive en el proceso y solo guarda las claves con
pedidos en curso.
"""

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager


class PedidosSimultaneos:
    def __init__(self, maximo: int, *, espera_seg: float = 0.0, max_en_fila: int = 0) -> None:
        self._maximo = maximo
        self.espera_seg = espera_seg
        self.max_en_fila = max_en_fila
        self._en_curso: dict[str, int] = {}
        self._filas: dict[str, deque[asyncio.Future]] = {}

    def cantidad_claves(self) -> int:
        return len(self._en_curso.keys() | self._filas.keys())

    def _ocupar(self, clave: str) -> bool:
        actuales = self._en_curso.get(clave, 0)
        if actuales >= self._maximo:
            return False
        self._en_curso[clave] = actuales + 1
        return True

    def _liberar(self, clave: str) -> None:
        """Pasa el lugar al primero de la fila; sin fila, lo devuelve."""
        fila = self._filas.get(clave)
        if fila:
            turno = fila.popleft()
            if not fila:
                del self._filas[clave]
            turno.set_result(None)
            return
        self._en_curso[clave] -= 1
        if not self._en_curso[clave]:
            del self._en_curso[clave]

    def _salir_de_la_fila(self, clave: str, turno: asyncio.Future) -> None:
        fila = self._filas[clave]
        fila.remove(turno)
        if not fila:
            del self._filas[clave]

    async def _esperar(self, clave: str, espera_seg: float | None, sin_tope_de_fila: bool) -> bool:
        fila = self._filas.get(clave)
        if not sin_tope_de_fila and len(fila or ()) >= self.max_en_fila:
            return False
        turno = asyncio.get_running_loop().create_future()
        self._filas.setdefault(clave, deque()).append(turno)
        try:
            await asyncio.wait({turno}, timeout=espera_seg)
        except asyncio.CancelledError:
            if turno.done():
                self._liberar(clave)  # el lugar llegó junto con la cancelación
            else:
                self._salir_de_la_fila(clave, turno)
            raise
        if turno.done():
            return True
        self._salir_de_la_fila(clave, turno)
        return False

    @contextmanager
    def lugar(self, clave: str) -> Iterator[bool]:
        """`True` si la clave tenía un lugar libre (y lo ocupa mientras dure el bloque); `False` si no."""
        if not self._ocupar(clave):
            yield False
            return
        try:
            yield True
        finally:
            self._liberar(clave)

    @asynccontextmanager
    async def lugar_en_fila(
        self, clave: str, *, sin_rechazo: bool = False, sin_tope_de_fila: bool = False
    ) -> AsyncIterator[bool]:
        """Como `lugar`, pero sin lugar libre espera hasta `espera_seg`, si en la fila de la clave quedan menos de
        `max_en_fila` (`sin_tope_de_fila` no mira ese máximo). Con `sin_rechazo` espera lo que haga falta."""
        hay_lugar = self._ocupar(clave) or await self._esperar(
            clave, None if sin_rechazo else self.espera_seg, sin_tope_de_fila or sin_rechazo
        )
        if not hay_lugar:
            yield False
            return
        try:
            yield True
        finally:
            self._liberar(clave)
