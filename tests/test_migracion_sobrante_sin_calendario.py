"""Un traspaso superado no anota una limpieza para quien no pudo tener el evento (el comportamiento lo prueba pgTAP)."""

import re
from pathlib import Path

MIGRACIONES = Path(__file__).resolve().parent.parent / "supabase/migrations"


def _vigente(nombre):
    definiciones = [
        definicion
        for archivo in sorted(MIGRACIONES.glob("*.sql"))
        for definicion in re.findall(
            rf"create (?:or replace )?function public\.{nombre}\(.*?\n\$\$;", archivo.read_text(encoding="utf-8"), re.S
        )
    ]
    return definiciones[-1]


def test_sin_calendario_al_encolar_ni_despues_no_se_anota_el_de_un_traspaso_superado():
    funcion = _vigente("registrar_sobrante_calendar")
    assert "p_motivo = 'traspaso' and v_integracion is null" in funcion
    assert "c.desconectada_at is null or c.desconectada_at >= v_encolada" in funcion


def test_la_version_vigente_conserva_las_protecciones_de_la_anterior():
    funcion = _vigente("registrar_sobrante_calendar")
    for parte in (
        "set search_path = ''",
        "contexto de tenant requerido",
        "motivo invalido",
        "id de evento invalido",
        "o.template = 'sincronizacion_calendar'",
        "coalesce(p_profesional_id, b.professional_id)",
        "'calendar_scrub_failed'",
        "'integration_id', v_integracion",
    ):
        assert parte in funcion
