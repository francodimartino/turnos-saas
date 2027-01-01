"""Retirar un calendario les da a los turnos un id de evento nuevo, en un solo lugar (ARCHITECTURE.md §7.1).

El comportamiento lo prueban pgTAP y la integración del enviador en el CI; esto mira, sin base, la definición vigente de
las funciones.
"""

import re
from pathlib import Path

MIGRACIONES = Path(__file__).resolve().parent.parent / "supabase/migrations"


def _vigente(nombre: str) -> str:
    """El cuerpo de la última definición de la función entre todas las migraciones, sin comentarios."""
    patron = re.compile(rf"create (?:or replace )?function public\.{nombre}\(.*?\n\$\$;", re.DOTALL)
    definiciones = [d for ruta in sorted(MIGRACIONES.glob("*.sql")) for d in patron.findall(ruta.read_text("utf-8"))]
    return re.sub(r"--[^\n]*", "", definiciones[-1])


def test_el_retiro_renueva_el_id_al_vaciar_el_guardado():
    cuerpo = _vigente("iniciar_retiro_calendar")
    vaciado = cuerpo[cuerpo.index("update public.bookings") :]
    assert "set google_calendar_event_id = null" in vaciado and "calendar_id_traspaso =" in vaciado
    # después de anotar en el retiro los ids anteriores
    assert cuerpo.index("insert into public.calendar_retiro_eventos") < cuerpo.index("update public.bookings")


def test_nadie_mas_lo_renueva_al_guardar_la_conexion():
    assert "update public.bookings" not in _vigente("store_professional_integration")


def test_el_retiro_no_suma_despues_los_ids_nuevos():
    assert "b.calendar_id_traspaso" not in _vigente("calendar_retiro_toma_limpiezas")


def test_los_ids_que_un_retiro_no_pudo_borrar_se_guardan_y_anonimizar_los_alcanza():
    assert "delete from public.calendar_retiro_eventos" not in _vigente("cerrar_retiro_calendar")
    assert "from public.calendar_retiro_eventos" in _vigente("calendar_scrub_targets_core")
