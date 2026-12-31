"""Máximo de pedidos en curso a la vez por clave (una IP), en memoria.

No cuenta pedidos por ventana de tiempo sino los que todavía no terminaron: sirve para que un solo origen no acapare un
recurso chico, como las conexiones a la base. Se consulta antes de tomar el recurso y el lugar se libera al salir del
bloque, también si el pedido falla. El estado vive en el proceso y solo guarda las claves con pedidos en curso.
"""

from collections.abc import Iterator
from contextlib import contextmanager


class PedidosSimultaneos:
    def __init__(self, maximo: int) -> None:
        self._maximo = maximo
        self._en_curso: dict[str, int] = {}

    def cantidad_claves(self) -> int:
        return len(self._en_curso)

    @contextmanager
    def lugar(self, clave: str) -> Iterator[bool]:
        """`True` si la clave tenía un lugar libre (y lo ocupa mientras dure el bloque); `False` si no."""
        actuales = self._en_curso.get(clave, 0)
        if actuales >= self._maximo:
            yield False
            return
        self._en_curso[clave] = actuales + 1
        try:
            yield True
        finally:
            self._en_curso[clave] -= 1
            if not self._en_curso[clave]:
                del self._en_curso[clave]
