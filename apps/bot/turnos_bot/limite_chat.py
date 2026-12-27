"""Tope de mensajes por chat: un cliente automatizado no puede saturar el bot, que es uno solo para todos los negocios.

Cada chat de cada negocio puede mandar hasta `MAXIMO_POR_VENTANA` mensajes por `VENTANA_SEG`. Al pasarse, el bot
ignora sus mensajes durante `BLOQUEO_SEG` (sin procesarlos: no se marcan ni llegan a los handlers; la
autenticación del webhook ya ocurrió) y se le avisa una sola vez que espere. Los demás chats
y los demás negocios no se ven afectados. Vive en memoria del proceso y tiene un tope de chats recordados.
"""

import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from enum import Enum

MAXIMO_POR_VENTANA = 30
VENTANA_SEG = 60.0
BLOQUEO_SEG = 60.0
MAXIMO_CHATS = 20_000


class Decision(Enum):
    PERMITIR = "permitir"
    AVISAR = "avisar"  # se ignora este mensaje y es el primero del bloqueo: hay que avisarle al chat
    IGNORAR = "ignorar"


class LimitePorChat:
    def __init__(self, reloj: Callable[[], float] = time.monotonic, maximo_chats: int = MAXIMO_CHATS) -> None:
        self._reloj = reloj
        self._maximo = maximo_chats
        self._chats: OrderedDict[tuple[uuid.UUID, str], tuple[deque[float], float]] = OrderedDict()

    def cantidad_de_chats(self) -> int:
        return len(self._chats)

    def registrar(self, tenant_id: uuid.UUID, chat_id: str) -> Decision:
        ahora = self._reloj()
        clave = (tenant_id, chat_id)
        marcas, bloqueado_hasta = self._chats.get(clave) or (deque(), 0.0)
        self._chats[clave] = (marcas, bloqueado_hasta)
        self._chats.move_to_end(clave)
        while len(self._chats) > self._maximo:
            self._chats.popitem(last=False)
        if ahora < bloqueado_hasta:
            return Decision.IGNORAR
        while marcas and ahora - marcas[0] >= VENTANA_SEG:
            marcas.popleft()
        if len(marcas) >= MAXIMO_POR_VENTANA:
            marcas.clear()
            self._chats[clave] = (marcas, ahora + BLOQUEO_SEG)
            return Decision.AVISAR
        marcas.append(ahora)
        return Decision.PERMITIR
