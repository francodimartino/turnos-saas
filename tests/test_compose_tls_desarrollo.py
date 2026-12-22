"""El compose local reenvía la excepción de TLS de desarrollo a todo servicio que se conecta a la base."""

from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
VARIABLE = "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO"


def _servicios_con_base() -> dict[str, dict]:
    compose = yaml.safe_load((RAIZ / "local" / "docker-compose.yml").read_text(encoding="utf-8"))
    return {
        nombre: servicio["environment"]
        for nombre, servicio in compose["services"].items()
        # `SETUP_DATABASE_URL` es del script de alta (conexión del dueño), no de un servicio que valide TLS.
        if any(
            clave.endswith("_DATABASE_URL") and not clave.startswith("SETUP_")
            for clave in servicio.get("environment") or {}
        )
    }


def test_hay_servicios_con_base_en_el_compose():
    assert {"bot", "dashboard-backend", "admin-backend", "job-vencimiento", "job-purga"} <= set(_servicios_con_base())


def test_cada_servicio_con_base_reenvia_la_excepcion_de_desarrollo():
    for nombre, entorno in _servicios_con_base().items():
        assert entorno.get(VARIABLE) == "${" + VARIABLE + "}", nombre
