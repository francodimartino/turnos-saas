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
    assert "public.calendar_eventos_en_retiros(" in _vigente("calendar_scrub_targets_core")
    assert "from public.calendar_retiro_eventos" in _vigente("calendar_eventos_en_retiros")


def test_un_retiro_no_se_alcanza_con_otra_cuenta_de_google():
    # Con otra cuenta conectada Google contesta que el evento no existe: sin conexión, queda pendiente y a la vista.
    cuerpo = _vigente("calendar_eventos_en_retiros")
    assert "(ti.config ->> 'cuenta_google' = r.cuenta_google) is not false" in cuerpo


def test_anonimizar_anota_lo_que_los_retiros_no_borraron():
    # El único paso común al panel, el bot, la web y la purga es la anonimización en la base.
    cuerpo = _vigente("anonymize_end_customer_core")
    anotado = "perform public.calendar_anotar_sin_borrar(v_tenant_id, p_id)"
    assert cuerpo.index("update public.end_customers") < cuerpo.index(anotado)
    # y si el retiro todavía estaba pendiente, al cerrarse
    cierre = _vigente("cerrar_retiro_calendar")
    assert cierre.index("update public.calendar_retiros") < cierre.index("public.calendar_anotar_sin_borrar(")
    anotar = _vigente("calendar_anotar_sin_borrar")
    assert "'calendar_scrub_pending'" in anotar and "'booking_id', x.booking_id" in anotar
    assert "x.estado <> 'pendiente'" in anotar and "ec.deleted_at is not null" in anotar


def test_el_evento_de_un_turno_pasado_no_se_busca_en_otra_cuenta():
    assert "public.calendar_conexion_del_turno(" in _vigente("calendar_scrub_targets_core")
    assert "public.calendar_conexion_del_evento(" in _vigente("calendar_scrubs_pending_core")
    cuerpo = _vigente("calendar_conexion_del_turno")
    assert "r.creado_at >= p_inicio" in cuerpo and "= r.cuenta_google" not in cuerpo


def test_la_purga_no_deja_anotaciones():
    assert "t.status in ('purging', 'purged')" in _vigente("calendar_anotar_sin_borrar")


def test_lo_que_quedo_en_una_cuenta_anterior_no_lo_cierra_lo_hecho_en_la_actual():
    cola = _vigente("calendar_scrubs_pending_core")
    assert "when f.motivo = 'cuenta_anterior'" in cola
    assert "ok.integration_id is null or ok.incluye_sin_conexion" in cola
    for nombre in ("record_calendar_scrub_result", "discard_calendar_scrub", "calendar_cerrar_limpiados_core"):
        assert "public.calendar_conexion_del_evento(" in _vigente(nombre), nombre


def test_el_descarte_lee_los_retiros_del_negocio_pedido():
    cuerpo = _vigente("discard_calendar_scrub")
    assert cuerpo.index("set_config('app.current_tenant_id'") < cuerpo.index("calendar_scrubs_pending_core(")


def test_cerrar_limpiezas_exige_el_negocio():
    assert "if p_tenant_id is null" in _vigente("calendar_cerrar_limpiados_core")
