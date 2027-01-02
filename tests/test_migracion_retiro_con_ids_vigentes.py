"""El retiro anota todos los ids que puede tener el evento, y la limpieza bloquea el turno antes de leerlo (el
comportamiento lo prueban pgTAP y la prueba de integración en el CI)."""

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


def test_el_retiro_anota_los_ids_vigentes_antes_de_vaciar_el_guardado():
    funcion = _vigente("iniciar_retiro_calendar")
    anota = funcion.index("public.calendar_ids_vigentes(b.id, b.google_calendar_event_id, b.calendar_id_traspaso)")
    assert anota < funcion.index("set google_calendar_event_id = null")


def test_al_cerrar_un_retiro_se_cuentan_turnos_y_no_ids():
    funcion = _vigente("cerrar_retiro_calendar")
    assert "count(distinct q.booking_id)" in funcion
    assert "eventos_sin_borrar = v_quedan" in funcion and "delete from vault.secrets" in funcion


def test_la_limpieza_bloquea_el_turno_en_una_sentencia_y_lo_lee_en_otra():
    funcion = _vigente("calendar_scrub_debe_limpiarse")
    bloqueo = funcion.index("perform 1 from public.bookings b where b.tenant_id = p_tenant_id and b.id = v_booking")
    lectura = funcion.index("select b.status::text")
    assert bloqueo < lectura and "for update of b" not in funcion
    assert "set search_path = ''" in funcion and "public.calendar_ids_vigentes(v_booking" in funcion
