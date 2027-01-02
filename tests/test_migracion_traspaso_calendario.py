"""La migración del traspaso de turnos conserva sus protecciones (el comportamiento lo prueba pgTAP en el CI)."""

import re
from pathlib import Path

SQL = (
    Path(__file__).resolve().parent.parent
    / "supabase/migrations/20260103005690_traspaso_sin_evento_huerfano_y_con_tope.sql"
).read_text(encoding="utf-8")


def _funcion(nombre):
    return re.search(rf"function public\.{nombre}\(.*?\n\$\$;", SQL, re.S).group(0)


def test_la_limpieza_no_se_da_por_resuelta_con_el_turno_a_nombre_de_otra_persona():
    regla = _funcion("calendar_scrub_debe_limpiarse")
    assert "v_dueno <> v_profesional" in regla
    assert "v_evento is distinct from p_event_id" in regla
    assert "'calendar_scrub_pending'" in regla


def test_el_id_se_guarda_solo_para_la_persona_en_cuyo_calendario_se_creo():
    assert "b.professional_id = p_profesional_id" in _funcion("guardar_evento_calendar")


def test_lo_anotado_cuenta_como_pendiente_y_pasa_al_retiro():
    assert _funcion("calendar_scrubs_pending_core").count("'calendar_scrub_pending'") == 2
    assert "insert into public.calendar_retiro_eventos" in _funcion("calendar_retiro_toma_limpiezas")
    assert "after insert on public.calendar_retiros" in SQL and "initially deferred" in SQL


def test_el_dia_del_tope_es_el_de_argentina_y_las_funciones_definer_fijan_search_path():
    assert "America/Argentina/Buenos_Aires" in _funcion("traspasos_de_hoy")
    for definicion in re.findall(r"create (?:or replace )?function .*?\n\$\$;", SQL, re.S):
        assert "set search_path = ''" in definicion
