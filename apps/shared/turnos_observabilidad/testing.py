"""Ayudas para probar los eventos de seguridad de un servicio: capturarlos con el formato con que salen por los logs y
comprobar que ninguno lleva un dato personal. Solo para tests."""

import json
import logging
import re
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
