"""ARCHITECTURE.md no vuelve a afirmar lo que el código desmiente (Calendar, transacciones, cortes del enviador)."""

import re
from pathlib import Path

ARQUITECTURA = (Path(__file__).resolve().parent.parent / "ARCHITECTURE.md").read_text(encoding="utf-8")

# Rutas del dashboard con transacciones propias (llaman a una API externa): tienen que estar nombradas en §5.4.3.
RUTAS_CON_TRANSACCION_PROPIA = (
    "POST /staff/invitaciones",
    "POST /auth/invitacion/aceptar",
    "POST /contrasena",
    "POST /email",
    "POST /email/confirmar",
    "POST /local/logo",
    "DELETE /local/logo",
)


def _parrafo(inicio: str) -> str:
    i = ARQUITECTURA.index(inicio)
    fin = ARQUITECTURA.find("\n\n", i)
    return ARQUITECTURA[i : fin if fin != -1 else None]


def test_las_excepciones_de_una_transaccion_por_request_estan_completas():
    parrafo = _parrafo("**Request autenticado del dashboard**")
    faltan = [ruta for ruta in RUTAS_CON_TRANSACCION_PROPIA if f"`{ruta}`" not in parrafo]
    assert not faltan, faltan


def test_no_reaparece_que_ninguna_llamada_a_google_toma_una_conexion():
    assert not re.search(r"ninguna llamada a Google se hace con una conexi[oó]n del pool tomada", ARQUITECTURA)
    assert not re.search(r"Llamadas a Google sin transacci[oó]n abierta", ARQUITECTURA)
    parrafo = _parrafo("**Llamadas a Google y conexiones tomadas**")
    for nombre in ("bot", "purga", "Límite conocido"):
        assert nombre in parrafo, nombre


def test_el_corte_por_plazo_distingue_los_canales_que_no_empezaron():
    parrafo = _parrafo("**Topes y cortes del enviador.**")
    assert "no deja rastro" in parrafo
    assert "último reclamo" in parrafo
    assert not re.search(r"cada canal queda `sent` si el proveedor", parrafo)
