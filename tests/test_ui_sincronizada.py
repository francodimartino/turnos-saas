"""El sistema de diseño (`src/compartido/ui`) es el mismo en el panel del negocio y en la web de reservas: la fuente es
el panel y `scripts/sincronizar_ui.py` genera la copia. Si difieren, el CI falla."""

import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _cargar():
    sys.path.insert(0, str(RAIZ / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location("sincronizar_ui", RAIZ / "scripts" / "sincronizar_ui.py")
        assert spec is not None and spec.loader is not None
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo
    finally:
        sys.path.remove(str(RAIZ / "scripts"))


sync = _cargar()


def test_las_copias_coinciden_con_la_fuente():
    assert (RAIZ / sync.FUENTE / "tokens.css").is_file()
    for copia in sync.COPIAS:
        problemas = sync.diferencias(RAIZ / sync.FUENTE, RAIZ / copia)
        assert problemas == [], f"Resincronizá con: {sync.COMANDO}\n" + "\n".join(problemas)


def test_detecta_una_copia_distinta_y_la_repara(tmp_path, monkeypatch, capsys):
    (tmp_path / "fuente").mkdir()
    (tmp_path / "fuente" / "a.css").write_text("a", encoding="utf-8")
    monkeypatch.setattr(sync, "RAIZ", tmp_path)
    monkeypatch.setattr(sync, "FUENTE", Path("fuente"))
    monkeypatch.setattr(sync, "COPIAS", (Path("copia"),))
    assert sync.main(["--verificar"]) == 1
    assert sync.COMANDO in capsys.readouterr().out
    assert sync.main([]) == 0
    assert sync.main(["--verificar"]) == 0
