"""Copia al resto de los frontends lo que comparten con el panel del negocio: el sistema de diseño (`src/compartido/ui`,
a la web de reservas) y el cambio de contraseña (`src/compartido/contrasena`, al panel de administración).

    python scripts/sincronizar_ui.py             # reescribe las copias
    python scripts/sincronizar_ui.py --verificar # solo compara; sale con 1 si difieren

Los frontends se construyen y despliegan por separado, cada uno desde su carpeta, así que no hay un paquete
compartido: la fuente es `apps/dashboard-frontend` y las demás son copias exactas. Un test de pytest
(`tests/test_ui_sincronizada.py`) falla si difieren. El frontend de administración tiene su propio sistema de diseño:
de `contrasena/` recibe las reglas y el estado del formulario, sin componentes. Después de cambiar esa carpeta también
hay que regenerar su plantilla (`scripts/sincronizar_admin_frontend.py`).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Script hermano: `scripts/` está en el path al correr este archivo.
from sincronizar_admin_frontend import diferencias, sincronizar  # type: ignore[import-not-found]

RAIZ = Path(__file__).resolve().parent.parent
PANEL = Path("apps/dashboard-frontend/src/compartido")
# (fuente, copia)
PARES = (
    (PANEL / "ui", Path("apps/web-frontend/src/compartido/ui")),
    (PANEL / "contrasena", Path("apps/admin-frontend/src/compartido/contrasena")),
)
COMANDO = "python scripts/sincronizar_ui.py"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Copia lo compartido del panel del negocio a los otros frontends.")
    ap.add_argument("--verificar", action="store_true", help="no escribe: sale con 1 si alguna copia difiere")
    args = ap.parse_args(argv)
    if args.verificar:
        problemas = [f"{c.as_posix()}: {p}" for f, c in PARES for p in diferencias(RAIZ / f, RAIZ / c)]
        for p in problemas:
            print(p)
        if problemas:
            print(f"Las copias no coinciden con la fuente. Resincronizá con: {COMANDO}")
            return 1
        print("Las copias coinciden con la fuente.")
        return 0
    for fuente, copia in PARES:
        sincronizar(RAIZ / fuente, RAIZ / copia)
        print(f"{copia.as_posix()} sincronizada desde {fuente.as_posix()}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
