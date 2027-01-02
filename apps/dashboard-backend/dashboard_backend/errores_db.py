"""Traducción de errores de Postgres a respuestas HTTP con mensaje claro (ARCHITECTURE.md §1.7.7, §7.1).

Los `check`, FKs compuestas y triggers de la base son la validación de verdad de duraciones, precios, ventanas
horarias, rangos y `booking_approval_timeout_hours`: este módulo no los duplica, los traduce. Un dato inválido nunca
debe terminar en 500.

  check_violation (23514)             -> 422 `valor_invalido`
  foreign_key_violation (23503)       -> 422 `referencia_invalida` al escribir; 409 `en_uso` al borrar
  unique_violation (23505)            -> 409 `duplicado`
  exclusion_violation (23P01)         -> 409 `horario_ocupado` (doble reserva del profesional, §7.1)
  deadlock_detected (40P01), serialization_failure (40001) -> se reintenta la transacción (`reintentar_transaccion`);
                                      si se agota, 409 `horario_ocupado` (o `conflicto_concurrente` donde no se
                                      disputa un horario: los cambios que retiran un Google Calendar)
  not_null_violation (23502), clase 22 (datos fuera de rango/formato) -> 422 `valor_invalido`

Cualquier otro error de Postgres (permisos, tabla inexistente...) no se traduce: es un fallo del servicio, no del
dato, y tiene que verse como 500 y llegar a Sentry. El texto original de Postgres no se devuelve (nombra tablas y
restricciones internas), salvo el de los triggers propios, que son mensajes ya redactados para el usuario
(check_violation sin nombre de restricción).

Única excepción: la base no disponible. Una conexión que se corta o no se puede abrir (clase 08), falta de recursos
(53), apagado o cancelación del servidor (57), error de entrada/salida (58), un error de interfaz del cliente o de red
(`InterfaceError`, `OSError`) no son un bug ni un dato inválido: reintentar en unos segundos puede funcionar. Esos
errores, en cualquier punto de cualquier endpoint, responden 503 `servicio_no_disponible` (manejador de `crear_app`),
con `Retry-After`, sin el texto de la base ni promesas sobre el estado del dato. Si la falla ocurre al confirmar la
transacción (COMMIT), la respuesta es 503 `resultado_incierto`: puede haberse guardado o no, y el mensaje pide revisar
antes de repetir. El COMMIT se hace antes de enviar la respuesta (las dependencias de transacción tienen
`scope="function"`), así que el panel nunca recibe un 200 de algo que no se guardó. Un deadlock (40P01) o un fallo de
serialización (40001) deshacen la transacción entera: 409 `conflicto_concurrente`, reintentable, también en el COMMIT.
`ClientConfigurationError` (un bug del cliente) no cuenta como falla del servicio. Para no perder visibilidad, el
manejador los manda a Sentry (`capture_exception`) y al log de error: siguen llegando como cualquier otra falla.
Los errores de dato y de restricción nunca van por ahí: se traducen arriba (4xx) y el resto de los errores de
Postgres siguen siendo 500.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Iterator
from contextlib import AbstractAsyncContextManager, contextmanager
from typing import TypeVar

from asyncpg.exceptions import (
    ClientConfigurationError,
    DeadlockDetectedError,
    InterfaceError,
    PostgresError,
    SerializationError,
)
from fastapi import HTTPException
from turnos_http import error_http

_MENSAJES_CHECK = {
    "services_duration_minutes_check": "La duración del servicio debe ser mayor a 0 minutos.",
    "services_price_check": "El precio no puede ser negativo.",
    "services_deposit_amount_check": "La seña no puede ser negativa.",
    "services_article_check": "El artículo del servicio tiene que ser un, una, unos o unas.",
    "availability_rules_check": "La hora de fin debe ser posterior a la hora de inicio.",
    "availability_rules_day_of_week_check": "El día de la semana debe estar entre 0 (domingo) y 6 (sábado).",
    "availability_blocks_time_range_check": "El bloqueo debe durar más de cero: el inicio debe ser anterior al fin.",
}
_MENSAJE_CHECK_GENERICO = "Un valor no cumple las reglas de datos del sistema."
_MENSAJES_UNICO = {
    "professionals_tenant_user_id_key": "Esa cuenta de staff ya está vinculada a otro profesional.",
}
_MENSAJE_UNICO_GENERICO = "Ya existe un registro con esos datos."
_MENSAJE_REFERENCIA = "El profesional, servicio o cuenta de staff indicado no existe en este local."
_MENSAJE_EN_USO = "El registro está en uso por otros datos (por ejemplo, turnos): desactivalo en lugar de borrarlo."
_MENSAJE_DATOS = "Un valor está fuera de rango o tiene un formato inválido."
_MENSAJE_HORARIO_OCUPADO = "Ese horario se superpone con otro turno del profesional. Elegí otro horario."
_MENSAJE_RANGO_INVERTIDO = "El inicio debe ser anterior al fin."


INTENTOS_POR_DEFECTO = 3
ESPERA_BASE_SEGUNDOS = 0.05

_log = logging.getLogger("dashboard_backend.errores_db")
T = TypeVar("T")
Tx = TypeVar("Tx")


CODIGO_SERVICIO_NO_DISPONIBLE = "servicio_no_disponible"
MENSAJE_SERVICIO_NO_DISPONIBLE = "El servicio no está disponible en este momento. Reintentá en unos segundos."
# La falla ocurrió al confirmar la transacción (COMMIT): puede haberse guardado o no.
CODIGO_RESULTADO_INCIERTO = "resultado_incierto"
MENSAJE_RESULTADO_INCIERTO = "No se pudo confirmar si el cambio se guardó. Revisá el dato antes de volver a intentarlo."
# Deadlock o conflicto de serialización: Postgres deshizo la transacción y repetirla puede funcionar.
CODIGO_CONFLICTO_CONCURRENTE = "conflicto_concurrente"
MENSAJE_CONFLICTO_CONCURRENTE = "Otro cambio se cruzó con este y no se guardó. Reintentá."
CLASES_DE_CONFLICTO_DE_CONCURRENCIA = ("40001", "40P01")


class ErrorResultadoIncierto(Exception):
    """Falló el COMMIT de la transacción de un endpoint: no se sabe si el cambio quedó guardado."""


# Clases de SQLSTATE que son una falla del servicio y no del dato: conexión, recursos, apagado y entrada/salida.
CLASES_DE_FALLA_DEL_SERVICIO = ("08", "53", "57", "58")
# Clases de excepción que el manejador de la app mira; `es_falla_del_servicio` decide cuáles de ellas son 503.
ERRORES_BASE_NO_DISPONIBLE: tuple[type[Exception], ...] = (PostgresError, InterfaceError, OSError)


def es_falla_del_servicio(error: BaseException) -> bool:
    """True si `error` es la base (o la red hasta ella) no disponible: reintentar puede funcionar."""
    if isinstance(error, PostgresError):
        return (getattr(error, "sqlstate", None) or "")[:2] in CLASES_DE_FALLA_DEL_SERVICIO
    if isinstance(error, ClientConfigurationError):
        return False  # un error de programación o de configuración del cliente: es un bug, y tiene que ser 500
    return isinstance(error, InterfaceError | OSError)


def es_conflicto_de_concurrencia(error: BaseException) -> bool:
    """True para deadlock (40P01) y fallo de serialización (40001): la base deshizo la transacción entera."""
    return isinstance(error, PostgresError) and getattr(error, "sqlstate", None) in CLASES_DE_CONFLICTO_DE_CONCURRENCIA


def horario_ocupado() -> HTTPException:
    """409 `horario_ocupado`: el horario pedido se superpone con otro turno del profesional."""
    return error_http(409, "horario_ocupado", _MENSAJE_HORARIO_OCUPADO)


def _traducir(error: PostgresError, en_borrado: bool) -> HTTPException | None:
    estado_sql = getattr(error, "sqlstate", None) or ""
    nombre = getattr(error, "constraint_name", None)
    if estado_sql == "23514":
        if nombre is None:
            # Trigger propio: su mensaje ya está redactado para quien usa el dashboard.
            return error_http(422, "valor_invalido", str(error) or _MENSAJE_CHECK_GENERICO)
        return error_http(422, "valor_invalido", _MENSAJES_CHECK.get(nombre, _MENSAJE_CHECK_GENERICO))
    if estado_sql == "23503":
        if en_borrado:
            return error_http(409, "en_uso", _MENSAJE_EN_USO)
        return error_http(422, "referencia_invalida", _MENSAJE_REFERENCIA)
    if estado_sql == "23505":
        return error_http(409, "duplicado", _MENSAJES_UNICO.get(nombre or "", _MENSAJE_UNICO_GENERICO))
    if estado_sql == "23P01":
        return horario_ocupado()
    if estado_sql == "23502":
        return error_http(422, "valor_invalido", "Falta un dato obligatorio.")
    if estado_sql.startswith("22"):
        if "range lower bound" in str(error):
            return error_http(422, "valor_invalido", _MENSAJE_RANGO_INVERTIDO)
        return error_http(422, "valor_invalido", _MENSAJE_DATOS)
    return None


@contextmanager
def traducir_errores_db(*, en_borrado: bool = False) -> Iterator[None]:
    """Envuelve las sentencias de un endpoint: los errores de datos de Postgres salen como 4xx con mensaje."""
    try:
        yield
    except PostgresError as e:
        traducido = _traducir(e, en_borrado)
        if traducido is None:
            raise
        # La transacción del endpoint queda abortada: la excepción la hace terminar en ROLLBACK.
        raise traducido from None


async def reintentar_transaccion(
    operacion: Callable[[], Awaitable[T]],
    *,
    intentos: int = INTENTOS_POR_DEFECTO,
    espera: Callable[[float], Awaitable[None]] = asyncio.sleep,
    al_agotar: Callable[[], Exception] | None = horario_ocupado,
) -> T:
    """Corre una transacción completa y la repite si Postgres la abortó por deadlock (40P01) o serialización (40001).

    `operacion` debe abrir su propia transacción (cada intento arranca de cero, con ROLLBACK del anterior) y no
    producir efectos fuera de ella. Con la espera corta con jitter, dos pedidos que chocaron no vuelven a chocar
    en lockstep. Si se agotan los intentos se lanza `al_agotar()`: por defecto, 409 `horario_ocupado` (el pedido
    compitió por el mismo horario con otro que ganó). Con `al_agotar=None` sube el error de la base, que la app responde
    409 `conflicto_concurrente`: para lo que no es un horario.
    """
    for intento in range(1, intentos + 1):
        try:
            return await operacion()
        except (DeadlockDetectedError, SerializationError) as e:
            _log.warning("transaccion_reintentada", extra={"sqlstate": e.sqlstate, "intento": intento})
            if intento == intentos:
                if al_agotar is None:
                    raise
                raise al_agotar() from None
            await espera(ESPERA_BASE_SEGUNDOS * intento * (1 + random.random()))  # noqa: S311 (jitter, no cripto)
    raise AssertionError("inalcanzable: intentos debe ser >= 1")


async def repetir_si_la_base_corta(
    abrir: Callable[[], AbstractAsyncContextManager[Tx]], operacion: Callable[[Tx], Awaitable[T]]
) -> T:
    """`operacion` en una transacción de `abrir`, entera otra vez si la base la corta por deadlock o serialización.

    Para los cambios que retiran un Google Calendar, que pueden cruzarse con otra operación sobre el mismo calendario.
    Agotados los intentos responde 409 `conflicto_concurrente`: nunca un éxito sin el cambio hecho.
    """

    async def intento() -> T:
        async with abrir() as tx:
            return await operacion(tx)

    return await reintentar_transaccion(intento, al_agotar=None)
