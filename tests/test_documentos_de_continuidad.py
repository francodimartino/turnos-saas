"""El runbook, `ARCHITECTURE.md` y `AGENTS.md` cubren los casos que se necesitan cuando algo sale mal."""

from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TITULO_SIN_RESPALDO = "### Sin ningún respaldo utilizable"


def _leer(ruta: str) -> str:
    return (RAIZ / ruta).read_text(encoding="utf-8")


def _seccion_sin_respaldo() -> str:
    runbook = _leer("docs/seguridad/runbook-incidentes.md")
    assert TITULO_SIN_RESPALDO in runbook
    return runbook.split(TITULO_SIN_RESPALDO, 1)[1].split("\n## ", 1)[0]


def test_el_runbook_dice_que_hacer_sin_ningun_respaldo():
    seccion = _seccion_sin_respaldo()
    for parte in ("**Desde dónde se puede reconstruir", "**En qué orden", "**Qué se pierde", "**A quién se avisa"):
        assert parte in seccion, parte
    for fuente in ("supabase/migrations", "setup_proyecto.py", "Google Calendar", "Resend"):
        assert fuente in seccion, fuente


def test_el_runbook_y_la_guia_de_deploy_remiten_al_mismo_procedimiento():
    paso = next(
        x for x in _leer("docs/seguridad/runbook-incidentes.md").splitlines() if x.startswith("| 7 | **Restaurar")
    )
    assert "(#sin-ningún-respaldo-utilizable)" in paso
    guia = _leer("docs/deploy.md").split("\n## Backup externo", 1)[1].split("\n### ", 1)[0]
    assert "seguridad/runbook-incidentes.md#sin-ningún-respaldo-utilizable" in guia


def test_architecture_explica_la_relectura_vacia_de_calendar():
    parrafo = next(
        (x for x in _leer("ARCHITECTURE.md").splitlines() if x.startswith("**Cuando la relectura del turno vuelve")), ""
    )
    for dato in ("leer_turno_calendar", "turno_inexistente", "reclamo_perdido", "registrar_sobrante_calendar"):
        assert dato in parrafo, dato


def test_agents_menciona_la_pieza_compartida_de_fechas():
    assert "`turnos_http.fechas`" in _leer("AGENTS.md")
