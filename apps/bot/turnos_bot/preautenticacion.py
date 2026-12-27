"""Lo que el webhook decide en memoria, antes de gastar una conexión de la base en alguien que aún no se autenticó.

El `webhook_key` va en la URL (no es secreto) y el secreto del webhook está cifrado en la base, así que autenticar un
pedido cuesta varias idas y vueltas. Sin un filtro previo, cualquiera en internet podría ocupar el pool del bot, que
es de todos los negocios. Este filtro deja pasar a la base solo lo que no se puede descartar sin ella, y con un tope:

1. El secreto de la cabecera tiene que tener la forma que Telegram admite y que el panel guarda (de 64 a 256
   caracteres `A-Za-z0-9_-`). Sin cabecera, o con otra forma, es un rechazo inmediato.
2. La resolución `webhook_key` -> (negocio, integración) se recuerda un minuto, y un `webhook_key` que no existe, 30
   segundos. Las resoluciones nuevas salen de un presupuesto global (ráfaga y recarga por segundo): pasado el
   presupuesto, el pedido recibe 503 con `Retry-After` y Telegram reintenta más tarde.
3. Para una clave conocida solo se recuerda una huella (HMAC con una clave del proceso) del último secreto que se
   autenticó de verdad. Un secreto distinto va a la base, pero a lo sumo `INTENTOS_SECRETO_POR_CLAVE` veces por
   minuto y por clave (alcanza para una rotación del secreto); el que coincide con la huella no gasta intentos, así
   que atacar una clave con secretos inventados no frena a los updates legítimos de ese negocio.

La clave inexistente y el secreto incorrecto responden lo mismo (401, sin cuerpo): desde afuera no se distingue una
clave válida de una inválida. Todo vive en el proceso; nada se guarda en la base ni se registra.
"""

import hashlib
import hmac
import os
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from turnos_bot import eventos

VIGENCIA_CLAVE_SEG = 60.0
VIGENCIA_NEGATIVA_SEG = 30.0
RAFAGA_RESOLUCIONES = 40
RESOLUCIONES_POR_SEG = 10.0
INTENTOS_SECRETO_POR_CLAVE = 5
VENTANA_INTENTOS_SEG = 60.0
MAXIMO_ENTRADAS = 10_000
LARGO_MAXIMO_CLAVE = 256

# Forma del secreto del webhook: la que admite Telegram (A-Za-z0-9_-) con el largo que el panel exige guardar.
_SECRETO_VALIDO = re.compile(r"[A-Za-z0-9_-]{64,256}", re.ASCII)

Resolucion = tuple[uuid.UUID, uuid.UUID]  # (tenant_id, integration_id)


class Accion(Enum):
    RECHAZAR = "rechazar"  # 401 sin tocar la base
    OCUPADO = "ocupado"  # 503: el presupuesto de resoluciones nuevas está agotado
    RESOLVER = "resolver"  # hay que preguntarle a la base quién es esta clave
    CONTINUAR = "continuar"  # la clave es conocida: sigue el flujo normal (que verifica el secreto contra la base)


@dataclass(frozen=True)
class Veredicto:
    accion: Accion
    motivo: str | None = None
    resuelto: Resolucion | None = None


@dataclass
class _Entrada:
    vence: float
    resuelto: Resolucion | None  # `None`: la clave no existe o su negocio no está activo
    huella: bytes | None = None
    intentos: int = 0
    inicio_ventana: float = 0.0


class Preautenticacion:
    def __init__(self, reloj: Callable[[], float] = time.monotonic, maximo_entradas: int = MAXIMO_ENTRADAS) -> None:
        self._reloj = reloj
        self._maximo = maximo_entradas
        self._entradas: OrderedDict[str, _Entrada] = OrderedDict()
        self._clave_huella = os.urandom(32)
        self._fichas = float(RAFAGA_RESOLUCIONES)
        self._ultima_recarga = reloj()

    def cantidad_de_entradas(self) -> int:
        return len(self._entradas)

    def evaluar(self, webhook_key: str, secreto: str | None) -> Veredicto:
        """Qué hacer con un pedido antes de tocar la base."""
        if secreto is None or not _SECRETO_VALIDO.fullmatch(secreto):
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_SECRET_INVALIDO)
        if len(webhook_key) > LARGO_MAXIMO_CLAVE:
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_CLAVE_DESCONOCIDA)
        entrada = self._buscar(webhook_key)
        if entrada is None:
            if not self._tomar_ficha():
                return Veredicto(Accion.OCUPADO)
            return Veredicto(Accion.RESOLVER)
        if entrada.resuelto is None:
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_CLAVE_DESCONOCIDA)
        if entrada.huella is not None and hmac.compare_digest(self._huella(secreto), entrada.huella):
            return Veredicto(Accion.CONTINUAR, resuelto=entrada.resuelto)
        if not self._gastar_intento(entrada):
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_SECRET_INVALIDO)
        return Veredicto(Accion.CONTINUAR, resuelto=entrada.resuelto)

    def registrar_resolucion(self, webhook_key: str, resuelto: Resolucion | None) -> None:
        """Recuerda lo que la base respondió para la clave (`None`: no existe o no está activa)."""
        ahora = self._reloj()
        vigencia = VIGENCIA_CLAVE_SEG if resuelto is not None else VIGENCIA_NEGATIVA_SEG
        previa = self._entradas.get(webhook_key)
        entrada = _Entrada(vence=ahora + vigencia, resuelto=resuelto)
        if previa is not None and previa.resuelto == resuelto:
            entrada.huella, entrada.intentos, entrada.inicio_ventana = (
                previa.huella,
                previa.intentos,
                previa.inicio_ventana,
            )
        self._entradas[webhook_key] = entrada
        self._entradas.move_to_end(webhook_key)
        while len(self._entradas) > self._maximo:
            self._entradas.popitem(last=False)

    def registrar_autenticado(self, webhook_key: str, secreto: str) -> None:
        """El secreto coincidió con el de la base: queda su huella para reconocerlo sin gastar intentos."""
        entrada = self._entradas.get(webhook_key)
        if entrada is not None and entrada.resuelto is not None:
            entrada.huella = self._huella(secreto)

    def _huella(self, secreto: str) -> bytes:
        return hmac.new(self._clave_huella, secreto.encode("ascii"), hashlib.sha256).digest()

    def _buscar(self, webhook_key: str) -> _Entrada | None:
        entrada = self._entradas.get(webhook_key)
        if entrada is None:
            return None
        if entrada.vence <= self._reloj():
            del self._entradas[webhook_key]
            return None
        return entrada

    def _tomar_ficha(self) -> bool:
        ahora = self._reloj()
        self._fichas = min(
            float(RAFAGA_RESOLUCIONES), self._fichas + (ahora - self._ultima_recarga) * RESOLUCIONES_POR_SEG
        )
        self._ultima_recarga = ahora
        if self._fichas < 1.0:
            return False
        self._fichas -= 1.0
        return True

    def _gastar_intento(self, entrada: _Entrada) -> bool:
        ahora = self._reloj()
        if ahora - entrada.inicio_ventana >= VENTANA_INTENTOS_SEG:
            entrada.inicio_ventana, entrada.intentos = ahora, 0
        if entrada.intentos >= INTENTOS_SECRETO_POR_CLAVE:
            return False
        entrada.intentos += 1
        return True
