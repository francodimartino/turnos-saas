"""Los tests de integración no apagan triggers con `alter table ... disable trigger`.

Ese comando pide un candado de tabla que espera a toda transacción ajena que haya tocado la tabla (y frena a las que
llegan después): colgó el CI. Para limpiar sin el trigger se usa `set local session_replication_role = replica` dentro
de una transacción, y se vuelve a `origin` antes de borrar filas con claves foráneas, para que las cascadas sigan.
"""

import re
from pathlib import Path

CARPETA = Path(__file__).resolve().parent / "integracion"

# archivo -> motivo por el que el test necesita de verdad el ALTER (vacío: ninguno lo necesita hoy)
PERMITIDOS: dict[str, str] = {}

PATRON = re.compile(r"\bdisable\s+trigger\b", re.IGNORECASE)


def test_ningun_test_de_integracion_usa_disable_trigger():
    infractores = [
        f"{archivo.name}:{numero}"
        for archivo in sorted(CARPETA.glob("*.py"))
        if archivo.name not in PERMITIDOS
        for numero, linea in enumerate(archivo.read_text(encoding="utf-8").splitlines(), start=1)
        if PATRON.search(linea)
    ]
    assert not infractores, (
        "usar `set local session_replication_role = replica` en vez de `disable trigger`: " + ", ".join(infractores)
    )
