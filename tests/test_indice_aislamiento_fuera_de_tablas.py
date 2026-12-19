"""El índice de aislamiento fuera de las tablas (`docs/aislamiento-fuera-de-tablas.md`) apunta a pruebas que existen.

Cada fila del documento nombra, entre comillas invertidas, el archivo y la prueba que fija el aislamiento de ese lugar
(`ruta/archivo.py::nombre_de_la_prueba`, o un archivo `.sql` de pgTAP). Si una prueba se renombra o se borra, este test
falla hasta que el índice se corrija. Además exige que estén todos los lugares donde viven datos de un negocio fuera de
las tablas con RLS.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
INDICE = RAIZ / "docs" / "aislamiento-fuera-de-tablas.md"
REFERENCIA = re.compile(r"`([\w./\-]+\.(?:py|sql))(?:::(\w+))?`")
LUGARES = ["Outbox", "Enviador", "Jobs", "Bucket de logos", "Registro de auditoría", "Logs", "Google Calendar"]


def _filas() -> dict[str, str]:
    filas = {}
    for linea in INDICE.read_text(encoding="utf-8").splitlines():
        celdas = [c.strip() for c in linea.strip().strip("|").split("|")]
        if linea.startswith("|") and len(celdas) >= 3 and not set(celdas[0]) <= {"-", " "} and celdas[0] != "Lugar":
            filas[celdas[0]] = linea
    return filas


def test_el_indice_tiene_todos_los_lugares_con_datos_de_negocios_fuera_de_las_tablas():
    assert sorted(_filas()) == sorted(LUGARES)


def test_cada_lugar_referencia_al_menos_una_prueba():
    for lugar, linea in _filas().items():
        assert REFERENCIA.search(linea), f"{lugar}: sin prueba referenciada"


def test_cada_prueba_referenciada_existe():
    referencias = REFERENCIA.findall(INDICE.read_text(encoding="utf-8"))
    assert referencias
    for archivo, prueba in referencias:
        ruta = RAIZ / archivo
        assert ruta.is_file(), f"no existe el archivo {archivo}"
        if prueba:
            texto = ruta.read_text(encoding="utf-8")
            assert re.search(rf"^(async )?def {prueba}\(", texto, re.MULTILINE), f"{archivo} no tiene {prueba}"
