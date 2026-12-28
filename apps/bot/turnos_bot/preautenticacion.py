"""Lo que el webhook decide en memoria, antes de gastar una conexión de la base en alguien que aún no se autenticó.

El `webhook_key` va en la URL (no es secreto) y el secreto del webhook está cifrado en la base, así que autenticar un
pedido cuesta varias idas y vueltas. Sin un filtro previo, cualquiera en internet podría ocupar el pool del bot, que
es de todos los negocios. Este filtro deja pasar a la base solo lo que no se puede descartar sin ella, y con un tope:

1. El secreto de la cabecera tiene que tener la forma que Telegram admite y que el panel guarda (de 64 a 256
   caracteres `A-Za-z0-9_-`). Sin cabecera, o con otra forma, es un rechazo inmediato.
2. La resolución `webhook_key` -> (negocio, integración) se recuerda un minuto, y un `webhook_key` que no existe, 30
   segundos. Para resolver hay dos presupuestos separados (ráfaga y recarga por segundo): uno para las claves que
   nunca se vieron (donde pega una inundación de claves al azar) y otro para las que ya se resolvieron alguna vez
   (los negocios reales). Pasado el presupuesto, el pedido recibe el mismo 401 que una clave inexistente (un 503 lo
   distinguiría); Telegram reintenta cualquier respuesta que no sea 2xx.
   Por clave hay una sola resolución en vuelo: los pedidos concurrentes esperan la misma respuesta.
3. De cada clave conocida se guarda, sin vencimiento propio, una huella (HMAC con una clave del proceso) del secreto
   vigente: el webhook la actualiza con el secreto que lee de la base en CADA lectura, coincida o no el que mandó el
   pedido (`registrar_secreto_vigente`). Un secreto distinto de la huella va a la base, pero a lo sumo
   `INTENTOS_SECRETO_POR_CLAVE` veces por minuto y por clave; el que coincide con la huella no gasta intentos ni se
   frena aunque la resolución haya vencido. La lectura del secreto de una clave es de una sola en vuelo (la hace el
   primer pedido que no coincide con la huella, que paga un intento): los demás pedidos que tampoco coinciden
   (`Accion.ESPERAR`) esperan sin gastar intentos a que termine y se evalúan de nuevo con la huella ya actualizada.
   Así, tras un deploy o una rotación, una ráfaga de updates legítimos concurrentes pasa entera (el primero lee y deja
   la huella; los otros ya coinciden), y las lecturas por secretos incorrectos siguen acotadas por
   `INTENTOS_SECRETO_POR_CLAVE`, porque cada una paga su intento antes de leer. Si la lectura no llega a obtener el
   secreto (base caída, pool agotado, pedido cancelado) el intento se devuelve, y cada lector cierra solo su propia
   lectura. Los intentos fallidos no bloquean al secreto correcto. Único hueco: si el atacante dejó agotado el
   presupuesto justo antes de una rotación del secreto,
   el secreto nuevo espera hasta que se abra la ventana siguiente (a lo sumo `VENTANA_INTENTOS_SEG`) y Telegram
   reintenta; el primer intento de esa ventana actualiza la huella.

La clave inexistente, el secreto incorrecto y el presupuesto de resoluciones agotado responden lo mismo (401, mismo
cuerpo): desde afuera no se distingue una clave válida de una inválida, ni siquiera bajo una inundación de claves al
azar. Todo vive en el proceso; nada se guarda en la base ni se registra.
"""

import asyncio
import hashlib
import hmac
import os
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum

from turnos_bot import eventos

VIGENCIA_CLAVE_SEG = 60.0
VIGENCIA_NEGATIVA_SEG = 30.0
RAFAGA_RESOLUCIONES = 40
RESOLUCIONES_POR_SEG = 10.0
RAFAGA_CONOCIDAS = 40
CONOCIDAS_POR_SEG = 10.0
INTENTOS_SECRETO_POR_CLAVE = 5
VENTANA_INTENTOS_SEG = 60.0
MAXIMO_ENTRADAS = 10_000
LARGO_MAXIMO_CLAVE = 64

# Forma del secreto del webhook: la que admite Telegram (A-Za-z0-9_-) con el largo que el panel exige guardar.
_SECRETO_VALIDO = re.compile(r"[A-Za-z0-9_-]{64,256}", re.ASCII)
# Forma del `webhook_key` (un uuid con guiones): cualquier otra cosa no puede existir y nunca llega al pool; un NUL o un
# byte inválido en la consulta es un error de Postgres, no una clave desconocida.
_CLAVE_VALIDA = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)

Resolucion = tuple[uuid.UUID, uuid.UUID]  # (tenant_id, integration_id)


class PresupuestoAgotado(Exception):
    """No quedan resoluciones en el presupuesto de esta clase de claves: el pedido recibe el mismo 401 que una clave
    inexistente."""


class Accion(Enum):
    RECHAZAR = "rechazar"  # 401 sin tocar la base
    RESOLVER = "resolver"  # hay que preguntarle a la base quién es esta clave (con `resolver`)
    CONTINUAR = "continuar"  # la clave es conocida: sigue el flujo normal (que verifica el secreto contra la base)
    ESPERAR = "esperar"  # otro pedido está leyendo el secreto vigente de esta clave: esperar y evaluar de nuevo


@dataclass(frozen=True)
class Veredicto:
    accion: Accion
    motivo: str | None = None
    resuelto: Resolucion | None = None
    cobrado: bool = False  # la clave ya era conocida y `evaluar` le cobró el intento a este pedido
    espera: "asyncio.Future[None] | None" = None  # con `ESPERAR`: se completa cuando termina la lectura en vuelo
    lector: "Lectura | None" = None  # este pedido lee el secreto vigente: tiene que cerrarla con `liberar_lectura`


@dataclass(eq=False)
class Lectura:
    """La lectura del secreto vigente de una clave que hace un pedido. Cada lector cierra solo la suya."""

    espera: "asyncio.Future[None]"  # lo que esperan los demás pedidos de la clave
    ventana: float  # `inicio_ventana` de la clave cuando se cobró el intento (para devolverlo en el mismo período)
    cerrada: bool = False


@dataclass
class _Entrada:
    vence: float
    resuelto: Resolucion | None  # `None`: la clave no existe o su negocio no está activo


@dataclass
class _Conocida:
    """Lo que se sabe de una clave que alguna vez resolvió a un negocio. No vence con la caché de la resolución."""

    huella: bytes | None = None
    intentos: int = 0
    inicio_ventana: float = 0.0
    lectura: Lectura | None = None  # la lectura del secreto vigente que está en vuelo


class _Cubo:
    """Presupuesto de resoluciones: una ráfaga que se recarga con el tiempo."""

    def __init__(self, rafaga: int, por_segundo: float, reloj: Callable[[], float]) -> None:
        self._rafaga = float(rafaga)
        self._por_segundo = por_segundo
        self._reloj = reloj
        self._fichas = float(rafaga)
        self._ultima = reloj()

    def tomar(self) -> bool:
        ahora = self._reloj()
        self._fichas = min(self._rafaga, self._fichas + (ahora - self._ultima) * self._por_segundo)
        self._ultima = ahora
        if self._fichas < 1.0:
            return False
        self._fichas -= 1.0
        return True


def _recortar(diccionario: OrderedDict, maximo: int) -> None:
    while len(diccionario) > maximo:
        diccionario.popitem(last=False)


class Preautenticacion:
    def __init__(self, reloj: Callable[[], float] = time.monotonic, maximo_entradas: int = MAXIMO_ENTRADAS) -> None:
        self._reloj = reloj
        self._maximo = maximo_entradas
        self._entradas: OrderedDict[str, _Entrada] = OrderedDict()
        self._conocidas: OrderedDict[str, _Conocida] = OrderedDict()
        self._en_vuelo: dict[str, asyncio.Future[Resolucion | None]] = {}
        self._clave_huella = os.urandom(32)
        self._cubo_nuevas = _Cubo(RAFAGA_RESOLUCIONES, RESOLUCIONES_POR_SEG, reloj)
        self._cubo_conocidas = _Cubo(RAFAGA_CONOCIDAS, CONOCIDAS_POR_SEG, reloj)

    def cantidad_de_entradas(self) -> int:
        return len(self._entradas)

    def evaluar(self, webhook_key: str, secreto: str | None) -> Veredicto:
        """Qué hacer con un pedido antes de tocar la base."""
        if secreto is None or not _SECRETO_VALIDO.fullmatch(secreto):
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_SECRET_INVALIDO)
        if not _CLAVE_VALIDA.fullmatch(webhook_key):
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_CLAVE_DESCONOCIDA)
        entrada = self._buscar(webhook_key)
        if entrada is not None and entrada.resuelto is None:
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_CLAVE_DESCONOCIDA)
        conocida = self._conocidas.get(webhook_key)
        if conocida is not None:
            self._conocidas.move_to_end(webhook_key)
            rechazo, lector = self._admitir_conocida(conocida, secreto)
            if rechazo is not None:
                return rechazo
        else:
            lector = None
        if entrada is None:
            return Veredicto(Accion.RESOLVER, cobrado=conocida is not None, lector=lector)
        return Veredicto(Accion.CONTINUAR, resuelto=entrada.resuelto, cobrado=True, lector=lector)

    def admitir_tras_resolver(self, webhook_key: str, secreto: str) -> Veredicto:
        """Cobra el intento de secreto a un pedido que esperó la resolución de una clave que no conocíamos.

        Todos los pedidos concurrentes de una clave nueva llegan acá con la misma resolución: sin este cobro, cada uno
        iría a la base. El secreto que coincide con la huella no gasta intentos. Devuelve `CONTINUAR` (con `lector` si
        este pedido abrió la lectura del secreto vigente), `ESPERAR` (hay una lectura en vuelo: esperar y volver a
        `evaluar`) o
        `RECHAZAR`."""
        conocida = self._conocidas.get(webhook_key)
        if conocida is None:
            return Veredicto(Accion.CONTINUAR)
        rechazo, lector = self._admitir_conocida(conocida, secreto)
        return rechazo if rechazo is not None else Veredicto(Accion.CONTINUAR, lector=lector)

    def liberar_lectura(self, webhook_key: str, lectura: Lectura, devolver_intento: bool = False) -> None:
        """Cierra la lectura propia (con o sin éxito) y despierta a los que esperaban; no toca la de otro pedido.

        Con `devolver_intento`, la lectura no llegó a obtener el secreto (base caída, pool agotado, pedido cancelado):
        el intento que se cobró al abrirla se devuelve, para que una falla de la base no le gaste el presupuesto al
        secreto correcto. Solo se devuelve dentro de la misma ventana de intentos. Cerrar dos veces no hace nada."""
        if lectura.cerrada:
            return
        lectura.cerrada = True
        conocida = self._conocidas.get(webhook_key)
        if conocida is not None:
            if conocida.lectura is lectura:
                conocida.lectura = None
            if devolver_intento and conocida.inicio_ventana == lectura.ventana and conocida.intentos > 0:
                conocida.intentos -= 1
        if not lectura.espera.done():
            lectura.espera.set_result(None)

    def _admitir_conocida(self, conocida: _Conocida, secreto: str) -> tuple[Veredicto | None, Lectura | None]:
        """`(rechazo o espera, lectura propia)`: `None` en el primero si el pedido puede seguir hacia la base."""
        if conocida.huella is not None and hmac.compare_digest(self._huella(secreto), conocida.huella):
            return None, None
        if conocida.lectura is not None:
            # Otro pedido está leyendo el secreto vigente: su huella puede hacer legítimo a este, así que no se le
            # cobra ni se lo rechaza hasta que termine.
            return Veredicto(Accion.ESPERAR, espera=conocida.lectura.espera), None
        if not self._gastar_intento(conocida):
            return Veredicto(Accion.RECHAZAR, eventos.MOTIVO_SECRET_INVALIDO), None
        try:
            espera = asyncio.get_running_loop().create_future()
        except RuntimeError:  # fuera de un loop (tests síncronos): sin lectura única en vuelo
            return None, None
        conocida.lectura = Lectura(espera, conocida.inicio_ventana)
        return None, conocida.lectura

    async def resolver(
        self, webhook_key: str, consulta: Callable[[], Awaitable[Resolucion | None]]
    ) -> Resolucion | None:
        """Resuelve la clave con `consulta`, una sola vez en vuelo por clave; los demás pedidos esperan esa respuesta.

        Levanta `PresupuestoAgotado` si no queda presupuesto para esta clase de clave (conocida o nueva).
        Las fallas de la consulta se propagan a todos los que esperaban y no dejan nada guardado."""
        pendiente = self._en_vuelo.get(webhook_key)
        if pendiente is not None:
            return await asyncio.shield(pendiente)
        cubo = self._cubo_conocidas if webhook_key in self._conocidas else self._cubo_nuevas
        if not cubo.tomar():
            raise PresupuestoAgotado
        futuro: asyncio.Future[Resolucion | None] = asyncio.get_running_loop().create_future()
        futuro.add_done_callback(lambda f: f.cancelled() or f.exception())  # sin esperadores, no queda sin leer
        self._en_vuelo[webhook_key] = futuro
        try:
            resuelto = await consulta()
        except BaseException as error:
            if isinstance(error, Exception):
                futuro.set_exception(error)
            else:
                futuro.cancel()
            raise
        else:
            self.registrar_resolucion(webhook_key, resuelto)
            futuro.set_result(resuelto)
            return resuelto
        finally:
            del self._en_vuelo[webhook_key]

    def registrar_resolucion(self, webhook_key: str, resuelto: Resolucion | None) -> None:
        """Recuerda lo que la base respondió para la clave (`None`: no existe o no está activa)."""
        vigencia = VIGENCIA_CLAVE_SEG if resuelto is not None else VIGENCIA_NEGATIVA_SEG
        self._entradas[webhook_key] = _Entrada(vence=self._reloj() + vigencia, resuelto=resuelto)
        self._entradas.move_to_end(webhook_key)
        _recortar(self._entradas, self._maximo)
        if resuelto is not None and webhook_key not in self._conocidas:
            self._conocidas[webhook_key] = _Conocida()
            _recortar(self._conocidas, self._maximo)

    def invalidar(self, webhook_key: str) -> None:
        """El negocio dejó de estar activo: la clave se trata como inexistente hasta que venza la marca negativa."""
        self.registrar_resolucion(webhook_key, None)

    def registrar_secreto_vigente(self, webhook_key: str, secreto: str, lectura: Lectura | None = None) -> None:
        """Guarda la huella del secreto que la base tiene hoy para la clave (coincida o no con el del pedido), para
        reconocer al legítimo sin gastar intentos aunque haya un ataque en curso. Si el pedido tiene una lectura
        propia, la cierra: los que esperaban ya pueden evaluarse con la huella."""
        conocida = self._conocidas.get(webhook_key)
        if conocida is not None:
            conocida.huella = self._huella(secreto)
        if lectura is not None:
            self.liberar_lectura(webhook_key, lectura)

    def _huella(self, secreto: str) -> bytes:
        return hmac.new(self._clave_huella, secreto.encode("utf-8"), hashlib.sha256).digest()

    def _buscar(self, webhook_key: str) -> _Entrada | None:
        entrada = self._entradas.get(webhook_key)
        if entrada is None:
            return None
        if entrada.vence <= self._reloj():
            del self._entradas[webhook_key]
            return None
        return entrada

    def _gastar_intento(self, conocida: _Conocida) -> bool:
        ahora = self._reloj()
        if ahora - conocida.inicio_ventana >= VENTANA_INTENTOS_SEG:
            conocida.inicio_ventana, conocida.intentos = ahora, 0
        if conocida.intentos >= INTENTOS_SECRETO_POR_CLAVE:
            return False
        conocida.intentos += 1
        return True
