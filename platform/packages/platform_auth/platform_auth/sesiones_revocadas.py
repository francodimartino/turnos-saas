"""Sesiones cerradas que el backend recuerda hasta que su access token venza.

Un JWT no tiene estado: después de un logout, el access token que ya se emitió seguiría valiendo hasta su `exp`. Al
cerrar una sesión se anota acá su `session_id` (el claim de Supabase) junto con el instante en que vence ese token; el
verificador rechaza (401) cualquier token de una sesión anotada y la entrada se olvida sola cuando el token ya no
habría valido de todos modos.

Es memoria de cada instancia del servicio (como los límites de intentos): con varias réplicas, cada una recuerda solo
los logout que atendió. El refresh token sí queda revocado en Supabase en todos los casos; esto acorta la ventana del
access token ya emitido.
"""

import math
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable

MAX_ENTRADAS_DEFECTO = 10_000


class SesionesRevocadas:
    def __init__(self, *, max_entradas: int = MAX_ENTRADAS_DEFECTO, reloj: Callable[[], float] = time.time):
        if max_entradas < 1:
            raise ValueError("max_entradas tiene que ser al menos 1")
        self._max = max_entradas
        self._reloj = reloj
        self._vencimientos: OrderedDict[uuid.UUID, float] = OrderedDict()

    def __len__(self) -> int:
        return len(self._vencimientos)

    def _purgar(self) -> None:
        ahora = self._reloj()
        for sesion in [s for s, vence in self._vencimientos.items() if vence <= ahora]:
            del self._vencimientos[sesion]

    def revocar(self, session_id: uuid.UUID, expira_en: float) -> None:
        """Anota la sesión hasta `expira_en` (segundos desde la época). Un vencimiento pasado o inválido no se anota."""
        if not math.isfinite(expira_en) or expira_en <= self._reloj():
            return
        if session_id not in self._vencimientos and len(self._vencimientos) >= self._max:
            self._purgar()
            while len(self._vencimientos) >= self._max:
                self._vencimientos.popitem(last=False)  # lleno de vigentes: sale la más vieja
        self._vencimientos[session_id] = max(expira_en, self._vencimientos.get(session_id, 0.0))

    def esta_revocada(self, session_id: uuid.UUID) -> bool:
        vence = self._vencimientos.get(session_id)
        if vence is None:
            return False
        if vence <= self._reloj():
            del self._vencimientos[session_id]
            return False
        return True
