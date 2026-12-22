"""Los esquemas que revisa el pgTAP de privilegios de anon/authenticated son los que la API de Supabase expone.

La fuente es `[api] schemas` de `supabase/config.toml`. El pgTAP no puede leer ese archivo, así que repite la lista:
este test falla si difiere. También exige que `docs/deploy.md` indique qué debe verse en el panel de Supabase.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PGTAP = RAIZ / "supabase" / "tests" / "turnos_92_anon_authenticated_sin_privilegios.sql"


def _esquemas_de_config() -> set[str]:
    # Sin tomllib (el Python local es 3.10): se lee la lista de `[api] schemas` con una regex.
    texto = (RAIZ / "supabase" / "config.toml").read_text(encoding="utf-8")
    api = re.search(r"^\[api\]\s*$(.*?)(?=^\[|\Z)", texto, re.S | re.M)
    assert api is not None, "config.toml no tiene la sección [api]"
    lista = re.search(r"^schemas\s*=\s*\[(.*?)\]", api.group(1), re.S | re.M)
    assert lista is not None, "[api] no declara schemas"
    return set(re.findall(r'"([a-z_]+)"', lista.group(1)))


def _esquemas_del_pgtap() -> set[str]:
    texto = PGTAP.read_text(encoding="utf-8")
    bloque = re.search(r"insert into esquemas_expuestos values (.*?);", texto, re.S)
    assert bloque is not None, "el pgTAP no declara los esquemas expuestos"
    return set(re.findall(r"\('([a-z_]+)'\)", bloque.group(1)))


def test_el_pgtap_revisa_los_esquemas_de_config_toml() -> None:
    assert _esquemas_del_pgtap() == _esquemas_de_config()


def test_el_deploy_documenta_los_esquemas_expuestos() -> None:
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "Exposed schemas" in deploy
    for esquema in _esquemas_de_config():
        assert f"`{esquema}`" in deploy
