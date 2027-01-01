"""El aviso de sesión entre pestañas es el mismo en los dos paneles (los frontends no comparten paquete)."""

from __future__ import annotations

from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def test_los_dos_paneles_usan_el_mismo_aviso() -> None:
    for archivo in ("src/api/avisoDeSesion.ts", "src/test/canalFalso.ts"):
        del_negocio, de_admin = (
            (RAIZ / "apps" / app / archivo).read_text(encoding="utf-8")
            for app in ("dashboard-frontend", "admin-frontend")
        )
        assert del_negocio == de_admin, archivo
