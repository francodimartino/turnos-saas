"""Ayudas para probar los eventos de seguridad de un servicio: capturarlos con el formato con que salen por los logs y
comprobar que ninguno lleva un dato personal ni un valor que no debe filtrarse. Solo para tests."""

import datetime
import json
import logging
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from .eventos_seguridad import CAMPOS_DEL_EVENTO
from .logs import FormateadorJson

LOGGER_EVENTOS = "turnos_observabilidad.seguridad"

_EMAIL = re.compile(r"[^\s\"@]+@[^\s\"@]+\.[^\s\"@]+")
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])")
_TELEFONO = re.compile(r"\+?\d[\d\s().-]{8,}\d")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_ID_HEXADECIMAL = re.compile(r"[0-9a-f]{32,}")
_MARCA_DE_TIEMPO = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}[0-9:.+Z-]*")


class _Captura(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.registros: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.registros.append(record)


class EventosCapturados:
    """Los eventos emitidos mientras dura la captura, ya con el formato JSON de los logs."""

    def __init__(self, captura: _Captura) -> None:
        self._captura = captura
        self._formato = FormateadorJson()

    def todos(self) -> list[dict]:
        return [json.loads(self._formato.format(r)) for r in self._captura.registros]

    def de(self, tipo: str) -> list[dict]:
        return [e for e in self.todos() if e.get("evento") == tipo]

    def tipos(self) -> list[str]:
        return [e["evento"] for e in self.todos()]


@contextmanager
def capturar_eventos() -> Iterator[EventosCapturados]:
    captura = _Captura()
    registro = logging.getLogger(LOGGER_EVENTOS)
    nivel = registro.level
    registro.setLevel(logging.DEBUG)
    registro.addHandler(captura)
    try:
        yield EventosCapturados(captura)
    finally:
        registro.removeHandler(captura)
        registro.setLevel(nivel)


def sin_datos_personales(evento: dict, *crudos: str) -> None:
    """Falla si el evento lleva un email, un teléfono o una IP (o alguno de los `crudos` que el test conoce)."""
    texto = json.dumps({k: v for k, v in evento.items() if k != "timestamp"})
    sin_datos_personales_en(texto, *crudos)
    if not set(CAMPOS_DEL_EVENTO) <= set(evento):
        raise AssertionError(f"faltan campos en {texto}")


def sin_datos_personales_en(texto: str, *crudos: str) -> None:
    """Falla si el texto (una alerta, por ejemplo) lleva un email, un teléfono o una IP, o alguno de los `crudos`."""
    texto = _UUID.sub("uuid", texto)
    for patron in (_EMAIL, _IPV4, _IPV6, _TELEFONO):
        if patron.search(texto):
            raise AssertionError(f"{patron.pattern} en {texto}")
    for crudo in crudos:
        if crudo.lower() in texto.lower():
            raise AssertionError(f"{crudo} en {texto}")


def apariciones(valor: str, *datos) -> list[str]:
    """Textos y claves de `datos` que contienen `valor`, para comprobar que un número no se filtró.

    No mira identificadores (UUID y hashes hexadecimales) ni marcas de tiempo: son aleatorios y pueden traer
    cualquier racha de dígitos. Los textos con JSON se recorren campo por campo."""
    encontrados: list[str] = []

    def recorrer(dato):
        if isinstance(dato, dict):
            for par in dato.items():
                recorrer(par)
        elif isinstance(dato, (list, tuple, set)):
            for item in dato:
                recorrer(item)
        elif (anidado := _como_json(dato)) is not None:
            recorrer(anidado)
        elif not isinstance(dato, (uuid.UUID, datetime.date)) and valor in str(dato) and not _es_aleatorio(str(dato)):
            encontrados.append(str(dato))

    recorrer(datos)
    return encontrados


def _como_json(dato):
    if not isinstance(dato, str) or dato[:1] not in ("{", "["):
        return None
    try:
        return json.loads(dato)
    except json.JSONDecodeError:
        return None


def _es_aleatorio(texto: str) -> bool:
    if _ID_HEXADECIMAL.fullmatch(texto) or _MARCA_DE_TIEMPO.fullmatch(texto):
        return True
    try:
        uuid.UUID(texto)
    except ValueError:
        return False
    return True
