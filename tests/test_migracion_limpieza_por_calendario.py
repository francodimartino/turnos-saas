"""La limpieza de eventos distingue el calendario y su índice cubre lo que filtra (el comportamiento, en pgTAP)."""

import re
from pathlib import Path

import pytest

SQL = (
    Path(__file__).resolve().parent.parent / "supabase/migrations/20260103005720_limpieza_de_calendar_por_conexion.sql"
).read_text(encoding="utf-8")


def _funcion(nombre):
    return re.search(rf"function public\.{nombre}\(.*?\n\$\$;", SQL, re.S).group(0)


def _acciones(texto):
    return set(re.findall(r"'(calendar_scrub_\w+)'", texto))


def test_el_indice_cubre_todas_las_acciones_que_filtra_la_cola():
    indice = re.search(r"create index if not exists audit_log_calendar_scrub5_idx.*?;", SQL, re.S).group(0)
    filtro = re.search(r"where a\.action in \((.*?)\)", _funcion("calendar_scrubs_pending_core"), re.S).group(1)

    assert "(tenant_id, (metadata ->> 'event_id'))" in indice
    assert _acciones(indice) == _acciones(filtro) and len(_acciones(filtro)) == 5


def test_la_cola_separa_por_conexion_y_las_funciones_la_reciben():
    cola = _funcion("calendar_scrubs_pending_core")
    assert "group by p.tenant_id, p.event_id, p.integration_id" in cola
    assert "ok.integration_id = f.integration_id" in cola
    assert "p_integration_id" in _funcion("record_calendar_scrub_result")


def test_antes_de_borrar_un_id_vigente_en_otra_persona_el_turno_pasa_a_otro():
    regla = _funcion("calendar_scrub_debe_limpiarse")
    assert "v_evento = p_event_id and v_estado = 'confirmed' and v_futuro" in regla
    assert "set google_calendar_event_id" in regla and "encolar_aviso_negocio" in regla


def test_el_retiro_cierra_lo_que_toma_y_lo_que_se_anota_mientras_dura():
    assert "e.retiro_id = new.id and e.event_id = c.event_id" in _funcion("calendar_retiro_toma_limpiezas")
    assert "after update of estado on public.calendar_retiros" in SQL


def test_las_funciones_definer_fijan_search_path():
    for definicion in re.findall(r"create (?:or replace )?function .*?\n\$\$;", SQL, re.S):
        assert "set search_path = ''" in definicion


def test_el_indice_nuevo_reemplaza_al_anterior():
    assert "drop index if exists public.audit_log_calendar_scrub4_idx;" in SQL


@pytest.mark.parametrize(
    ("funcion", "capacidad"),
    [
        ("record_calendar_scrub_result", "purga"),
        ("discard_calendar_scrub", "plataforma"),
        ("calendar_scrub_debe_limpiarse", "purga"),
    ],
)
def test_las_funciones_que_cruzan_negocios_conservan_su_capacidad(funcion, capacidad):
    cabecera = re.search(rf"function public\.{funcion}\(.*?as \$\$", SQL, re.S).group(0)
    assert f"set application_name = 'cruza_negocios:{capacidad}'" in cabecera


def test_descartar_sigue_registrando_quien_lo_hizo():
    assert "'platform_admin', v_actor_id, 'calendar_scrub_discarded'" in SQL
    assert "current_setting('app.current_actor_id', true)" in SQL


def test_la_baja_no_da_por_hecha_la_limpieza_de_otra_conexion():
    cuerpo = _funcion("calendar_retiro_toma_limpiezas")
    assert "ti.professional_id is distinct from new.professional_id" in cuerpo


def test_cambiar_el_id_vigente_comprueba_que_siga_siendo_el_mismo():
    cuerpo = _funcion("calendar_scrub_debe_limpiarse")
    assert "and b.google_calendar_event_id = p_event_id and b.professional_id = v_profesional" in cuerpo


def test_la_baja_repone_el_evento_que_el_turno_sigue_guardando():
    cuerpo = _funcion("marcar_evento_retirado")
    assert "b.google_calendar_event_id = p_evento_id" in cuerpo and "encolar_aviso_negocio" in cuerpo
