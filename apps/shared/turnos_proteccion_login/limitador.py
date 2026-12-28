"""Limitador de intentos en memoria, de ventana deslizante, con tope de claves.

Cuenta intentos por clave (un email, una IP): con límite N, el intento N+1 dentro de la ventana se rechaza y se
informa cuántos segundos faltan para que el intento más viejo salga de la ventana. Los intentos rechazados no
cuentan. El estado vive en el proceso: con varias instancias cada una cuenta por separado (aceptable para la
escala del piloto). Nunca se loguea la clave (puede ser un email o una IP).

Con el tope de claves lleno el limitador no desaloja claves bloqueadas (inundarlo con claves basura no debe
desbloquear a nadie): si todas las vivas están bloqueadas, la clave nueva se rechaza (falla cerrada) y el resultado
trae `lleno=True`. Así el llamador puede distinguir "esta clave agotó su tope" de "no hay lugar" y degradar a otro
freno, para que el limitador lleno no se vuelva un bloqueo global del login: `/auth/login`, `/auth/mfa/verificar` y
`/auth/refrescar` degradan el tope por IP o por (email, IP) y siguen valiendo los topes por cuenta.

Otras piezas del módulo: `RitmoPorClave` pone en fila los intentos de una clave (un turno cada pocos segundos, sin
rechazar mientras la fila sea corta) y `ClavesConocidas` recuerda las claves que ya autenticaron bien, el carril que
no hace fila.

Configuración por variables de entorno (`limites_desde_entorno`), con estos valores por defecto:

- `LOGIN_LIMITE_IP`: intentos por IP dentro de la ventana. Por defecto 20.
- `LOGIN_LIMITE_EMAIL`: intentos fallidos por par (email, IP) dentro de la ventana. Por defecto 5. Fija además el
  tope de códigos TOTP por usuario y el umbral de la fuerza bruta distribuida (4 veces este valor, sumando los
  fallos del email desde cualquier IP).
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
VIDA_CONOCIDAS_SEG_DEFECTO = 30 * 24 * 3600


@dataclass(frozen=True)
class ResultadoIntento:
    permitido: bool
    espera_seg: float = 0.0
    # `True` si se rechazó porque no hay lugar para una clave nueva (todas las vivas están bloqueadas), no porque
    # esta clave haya agotado su tope: el llamador decide si degrada a otro freno en vez de rechazar a todos.
    lleno: bool = False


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
                return ResultadoIntento(False, self._espera_hasta_un_lugar(ahora), lleno=True)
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


class ClavesConocidas:
    """Claves que ya probaron algo difícil de falsificar (un login con la contraseña correcta), durante `vida_seg`.

    Sirve de carril aparte para el dueño de una cuenta: quien ya entró desde una clave (email e IP) no hace fila detrás
    de una fuerza bruta distribuida. Cada clave guarda una `huella` de la credencial con la que entró y `contiene` solo
    permite saber si el pedido trae esa misma huella (`contiene`). Solo `agregar`
    tras una credencial verificada: un atacante no puede meter claves. Tiene tope de claves; al llenarse sale la más
    vieja. El estado vive en el proceso (se pierde al reiniciar).
    """

    def __init__(
        self,
        vida_seg: float = VIDA_CONOCIDAS_SEG_DEFECTO,
        max_claves: int = MAX_CLAVES_DEFECTO,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._vida = vida_seg
        self._max_claves = max_claves
        self._reloj = reloj
        self._vence: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def agregar(self, clave: str, huella: str = "") -> None:
        self._vence[clave] = (self._reloj() + self._vida, huella)
        self._vence.move_to_end(clave)
        while len(self._vence) > self._max_claves:
            self._vence.popitem(last=False)

    def huella_de(self, clave: str) -> str | None:
        """La huella con la que `clave` entró, o `None` si no es conocida (o venció)."""
        entrada = self._vence.get(clave)
        if entrada is None:
            return None
        if self._reloj() >= entrada[0]:
            del self._vence[clave]
            return None
        return entrada[1]

    def contiene(self, clave: str, huella: str = "") -> bool:
        return self.huella_de(clave) == huella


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
