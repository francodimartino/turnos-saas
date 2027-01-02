"""Corre toda la suite de pytest repartida en varios procesos a la vez y falla si alguno falla.

Cada proceso recolecta la suite entera y se queda con los archivos de su parte (`--parte`, en `conftest.py`). La salida
de cada uno se muestra junta al terminar, así no se mezclan.

Uso: python .github/scripts/pytest_en_partes.py PARTES [opciones de pytest]
"""

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Menor que el tope del job del CI: un test colgado se corta acá y alcanza a mostrarse lo que corrió.
TOPE_SEG = 420


def correr(partes: int, opciones: list[str], comando: list[str], tope_seg: float = TOPE_SEG) -> int:
    with tempfile.TemporaryDirectory() as carpeta:
        procesos = []
        for parte in range(1, partes + 1):
            salida = Path(carpeta) / f"parte-{parte}.txt"
            with salida.open("wb") as destino:
                proceso = subprocess.Popen(  # noqa: S603 - argumentos propios, sin shell
                    # Sin la caché de pytest: los procesos la escribirían a la vez.
                    [*comando, "--parte", f"{parte}/{partes}", "-p", "no:cacheprovider", *opciones],
                    stdout=destino,
                    stderr=subprocess.STDOUT,
                )
            procesos.append((parte, proceso, salida))

        limite = time.monotonic() + tope_seg
        fallidas = []
        for parte, proceso, salida in procesos:
            try:
                codigo: int | str = proceso.wait(max(0.0, limite - time.monotonic()))
            except subprocess.TimeoutExpired:
                proceso.kill()
                proceso.wait()
                codigo = f"cortada a los {tope_seg:g} s"
            print(f"::group::pytest, parte {parte} de {partes}")
            print(salida.read_text(encoding="utf-8", errors="replace"))
            print("::endgroup::")
            if codigo != 0:
                fallidas.append(f"parte {parte} ({codigo})")

    if fallidas:
        print(f"::error::Fallaron pruebas de Python: {', '.join(fallidas)}. Abrí el grupo de esa parte.")
        return 1
    return 0


def main(argumentos: list[str]) -> int:
    pytest = shutil.which("pytest")
    if pytest is None:
        print("::error::No se encontró pytest.")
        return 1
    return correr(int(argumentos[0]), argumentos[1:], [pytest])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
