"""Copia el sistema de diseño (`src/compartido/ui`) del panel del negocio a los otros dos frontends.

    python scripts/sincronizar_ui.py             # reescribe las copias
    python scripts/sincronizar_ui.py --verificar # solo compara; sale con 1 si difieren

Los tres frontends se construyen y despliegan por separado, cada uno desde su carpeta, así que no hay un paquete
compartido: la fuente es `apps/dashboard-frontend` y las demás son copias exactas. Un test de pytest
(`tests/test_ui_sincronizada.py`) falla si difieren. Después de copiar hay que regenerar la plantilla del admin
(`python scripts/sincronizar_admin_frontend.py`).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Script hermano: `scripts/` está en el path al correr este archivo.
from sincronizar_admin_frontend import diferencias, sincronizar  # type: ignore[import-not-found]

RAIZ = Path(__file__).resolve().parent.parent
FUENTE = Path("apps/dashboard-frontend/src/compartido/ui")
COPIAS = (Path("apps/web-frontend/src/compartido/ui"), Path("apps/admin-frontend/src/compartido/ui"))
COMANDO = "python scripts/sincronizar_ui.py"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Copia el sistema de diseño a los otros frontends.")
    ap.add_argument("--verificar", action="store_true", help="no escribe: sale con 1 si alguna copia difiere")
    args = ap.parse_args(argv)
    fuente = RAIZ / FUENTE
    if args.verificar:
        problemas = [f"{c.as_posix()}: {p}" for c in COPIAS for p in diferencias(fuente, RAIZ / c)]
        for p in problemas:
            print(p)
        if problemas:
            print(f"Las copias no coinciden con la fuente. Resincronizá con: {COMANDO}")
            return 1
        print("Las copias coinciden con la fuente.")
        return 0
    for copia in COPIAS:
        sincronizar(fuente, RAIZ / copia)
        print(f"{copia.as_posix()} sincronizada desde {FUENTE.as_posix()}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
