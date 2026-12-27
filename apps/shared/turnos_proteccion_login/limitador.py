"""Limitador de intentos en memoria, de ventana deslizante, con tope de claves.

Cuenta intentos por clave (un email, una IP): con límite N, el intento N+1 dentro de la ventana se rechaza y se
informa cuántos segundos faltan para que el intento más viejo salga de la ventana. Los intentos rechazados no
cuentan. El estado vive en el proceso: con varias instancias cada una cuenta por separado (aceptable para la
escala del piloto). Nunca se loguea la clave (puede ser un email o una IP).

Configuración por variables de entorno (`limites_desde_entorno`), con estos valores por defecto:

- `LOGIN_LIMITE_IP`: intentos por IP dentro de la ventana. Por defecto 20.
- `LOGIN_LIMITE_EMAIL`: intentos por email dentro de la ventana. Por defecto 5.
- `LOGIN_VENTANA_SEG`: tamaño de la ventana en segundos. Por defecto 900 (15 minutos).

Un valor no numérico o menor que 1 se ignora y se usa el valor por defecto.
"""

import logging
import os
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

LIMITE_IP_DEFECTO = 20
LIMITE_EMAIL_DEFECTO = 5
VENTANA_SEG_DEFECTO = 900
MAX_CLAVES_DEFECTO = 10_000


@dataclass(frozen=True)
class ResultadoIntento:
    permitido: bool
    espera_seg: float = 0.0


@dataclass(frozen=True)
class LimitesLogin:
    por_ip: int
    por_email: int
    ventana_seg: int


def _entero_env(nombre: str, defecto: int) -> int:
    try:
        valor = int(os.environ.get(nombre, ""))
    except ValueError:
        return defecto
    return valor if valor >= 1 else defecto


def limites_desde_entorno() -> LimitesLogin:
    return LimitesLogin(
        por_ip=_entero_env("LOGIN_LIMITE_IP", LIMITE_IP_DEFECTO),
        por_email=_entero_env("LOGIN_LIMITE_EMAIL", LIMITE_EMAIL_DEFECTO),
        ventana_seg=_entero_env("LOGIN_VENTANA_SEG", VENTANA_SEG_DEFECTO),
    )


class LimitadorIntentos:
    def __init__(
        self,
        limite: int,
        ventana_seg: float,
        max_claves: int = MAX_CLAVES_DEFECTO,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limite = limite
        self._ventana = ventana_seg
        self._max_claves = max_claves
        self._reloj = reloj
        self._intentos: OrderedDict[str, deque[float]] = OrderedDict()

    def cantidad_claves(self) -> int:
        return len(self._intentos)

    def consultar(self, clave: str) -> ResultadoIntento:
        """Dice si `clave` está bloqueada ahora, sin registrar nada (para contar solo los fallos con `intentar`)."""
        ahora = self._reloj()
        marcas = self._intentos.get(clave)
        if marcas is None:
            return ResultadoIntento(True)
        while marcas and ahora - marcas[0] >= self._ventana:
            marcas.popleft()
        if not marcas:
            del self._intentos[clave]
            return ResultadoIntento(True)
        if len(marcas) >= self._limite:
            return ResultadoIntento(False, self._ventana - (ahora - marcas[0]))
        return ResultadoIntento(True)

    def intentar(self, clave: str) -> ResultadoIntento:
        """Registra un intento de `clave` si entra en el límite; si no, lo rechaza sin registrarlo."""
        ahora = self._reloj()
        marcas = self._intentos.get(clave)
        if marcas is not None:
            while marcas and ahora - marcas[0] >= self._ventana:
                marcas.popleft()
            if not marcas:
                del self._intentos[clave]
                marcas = None
        if marcas is not None and len(marcas) >= self._limite:
            self._intentos.move_to_end(clave)
            logger.debug("login_limite_excedido")
            return ResultadoIntento(False, self._ventana - (ahora - marcas[0]))
        if marcas is None:
            if not self._hacer_lugar(ahora):
                # Todas las claves vivas están bloqueadas: no se abre el límite, se rechaza la clave nueva hasta que
                # la bloqueada más vieja venza.
                return ResultadoIntento(False, self._espera_hasta_un_lugar(ahora))
            marcas = self._intentos[clave] = deque()
        marcas.append(ahora)
        self._intentos.move_to_end(clave)
        return ResultadoIntento(True)

    def liberar(self, clave: str) -> None:
        """Devuelve el último intento registrado de `clave` (un intento que salió bien no debe gastar el tope)."""
        marcas = self._intentos.get(clave)
        if marcas is None:
            return
        if marcas:
            marcas.pop()
        if not marcas:
            del self._intentos[clave]

    def _bloqueada(self, marcas: deque[float], ahora: float) -> bool:
        return len(marcas) >= self._limite and ahora - marcas[0] < self._ventana

    def _espera_hasta_un_lugar(self, ahora: float) -> float:
        restos = [self._ventana - (ahora - m[0]) for m in self._intentos.values() if m]
        return max(0.0, min(restos)) if restos else 0.0

    def _hacer_lugar(self, ahora: float) -> bool:
        """Libera un lugar para una clave nueva sin tocar las bloqueadas (inundar el limitador con claves basura no
        debe desbloquear a nadie). Devuelve `False` si todas están bloqueadas: se rechaza la clave nueva."""
        if len(self._intentos) < self._max_claves:
            return True
        for k in [k for k, m in self._intentos.items() if not m or ahora - m[-1] >= self._ventana]:
            del self._intentos[k]
        while len(self._intentos) >= self._max_claves:
            sacar = next((k for k, m in self._intentos.items() if not self._bloqueada(m, ahora)), None)
            if sacar is None:
                logger.warning("limitador_lleno_de_bloqueos")
                return False
            del self._intentos[sacar]
        return True


class RitmoPorClave:
    """Un turno cada `demora_seg` por clave, sin rechazar a nadie mientras la cola sea corta.

    `reservar` devuelve cuántos segundos hay que esperar para el turno de la clave (0 si está libre) y lo toma; los
    pedidos concurrentes de una misma clave quedan en fila, así que la demora no se esquiva con paralelismo. Si la
    fila ya pide más de `espera_max_seg` (o no hay lugar para otra clave), devuelve `None`: el llamador rechaza.
    """

    def __init__(
        self,
        demora_seg: float,
        espera_max_seg: float,
        max_claves: int = MAX_CLAVES_DEFECTO,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._demora = demora_seg
        self._espera_max = espera_max_seg
        self._max_claves = max_claves
        self._reloj = reloj
        self.espera_max_seg = espera_max_seg
        self._proximo: dict[str, float] = {}

    def reservar(self, clave: str) -> float | None:
        ahora = self._reloj()
        turno = max(ahora, self._proximo.get(clave, ahora))
        if turno - ahora > self._espera_max:
            return None
        if clave not in self._proximo and len(self._proximo) >= self._max_claves:
            for k in [k for k, t in self._proximo.items() if t <= ahora]:
                del self._proximo[k]
            if len(self._proximo) >= self._max_claves:
                return None
        self._proximo[clave] = turno + self._demora
        return turno - ahora
