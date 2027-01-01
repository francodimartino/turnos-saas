"""El permiso de una cuenta de Google se mira en todos los negocios, los candados se toman siempre en el mismo orden y
descartar una limpieza es por conexión (el comportamiento, en pgTAP)."""

import re
from pathlib import Path

MIGRACIONES = Path(__file__).resolve().parent.parent / "supabase/migrations"
VER_TURNOS = "20260103005750_calendar_pide_ver_turnos.sql"
DESCONEXION = "20260103005770_calendar_descarte_por_conexion.sql"
EN_COLA = "20260103005780_calendar_revocacion_en_cola.sql"


def _funcion(migracion: str, nombre: str) -> str:
    sql = (MIGRACIONES / migracion).read_text(encoding="utf-8")
    definicion = re.search(rf"function public\.{nombre}\(.*?\n\$\$;", sql, re.S).group(0)
    sin_comentarios = "\n".join(x for x in definicion.splitlines() if not x.lstrip().startswith("--"))
    return re.sub(r"\s+", " ", sin_comentarios)


def test_el_retiro_busca_la_cuenta_de_google_sin_acotarla_a_un_negocio():
    cuerpo = _funcion(VER_TURNOS, "retiro_calendar_permiso_en_uso")
    consulta = "select 1 from public.tenant_integrations i where i.integration_type = 'google_calendar'"
    assert f"{consulta} and i.config ->> 'cuenta_google' = v_retiro.cuenta_google" in cuerpo


def test_guardar_la_conexion_toma_las_pertenencias_antes_que_el_candado_del_calendario():
    """El mismo orden que quitar permisos o dar de baja: primero `tenant_users`, después el candado consultivo."""
    cuerpo = _funcion(VER_TURNOS, "store_professional_integration")
    pertenencias = cuerpo.index("from public.tenant_users u")
    assert "for share" in cuerpo[pertenencias : cuerpo.index("pg_advisory_xact_lock")]


def test_descartar_recibe_la_conexion_y_solo_la_ejecuta_la_administracion():
    sql = (MIGRACIONES / DESCONEXION).read_text(encoding="utf-8")
    cuerpo = _funcion(DESCONEXION, "discard_calendar_scrub")
    assert "p_integration_id uuid default null, p_por_conexion boolean default false" in cuerpo
    assert "set application_name = 'cruza_negocios:plataforma'" in cuerpo and "set search_path = ''" in cuerpo
    assert "'platform_admin', v_actor_id, 'calendar_scrub_discarded'" in cuerpo
    assert "drop function public.discard_calendar_scrub(uuid, text, text);" in sql
    assert "grant execute on function public.discard_calendar_scrub(uuid, text, text, uuid, boolean)" in sql


def test_la_cola_cierra_un_descarte_por_conexion_solo_en_su_conexion():
    cuerpo = _funcion(DESCONEXION, "calendar_scrubs_pending_core")
    assert "f.integration_id is not distinct from ok.integration_id" in cuerpo
    assert "ok.incluye_sin_conexion and f.integration_id is null" in cuerpo
    assert "group by p.tenant_id, p.event_id, p.integration_id" in cuerpo


def test_desconectar_a_mano_borra_la_conexion_y_anota_el_retiro_en_la_misma_funcion():
    cuerpo = _funcion(EN_COLA, "desconectar_calendar_en_cola")
    assert "security definer" in cuerpo and "set search_path = ''" in cuerpo
    assert "contexto de tenant requerido" in cuerpo and "ti.tenant_id = v_ctx" in cuerpo
    assert cuerpo.index("delete from public.tenant_integrations") < cuerpo.index("insert into public.calendar_retiros")
    # la credencial pasa a la cola: ni se borra de Vault acá ni se suman eventos
    assert "vault." not in cuerpo and "calendar_retiro_eventos" not in cuerpo and "bookings" not in cuerpo
    sql = (MIGRACIONES / EN_COLA).read_text(encoding="utf-8")
    assert (
        "revoke all on function public.desconectar_calendar_en_cola(uuid) from public, anon, authenticated, "
        "service_role;" in sql
    )
    assert "grant execute on function public.desconectar_calendar_en_cola(uuid) to dashboard_service;" in sql


def test_un_retiro_sin_eventos_no_los_recibe_ni_toca_las_limpiezas():
    sql = (MIGRACIONES / EN_COLA).read_text(encoding="utf-8")
    assert "for each row when (not new.sin_eventos)" in sql
    assert "new.estado <> 'pendiente' and not new.sin_eventos)" in sql
    assert "and not r.sin_eventos" in _funcion(EN_COLA, "bookings_evento_tras_retiro")


def test_al_ejecutar_el_retiro_se_vuelve_a_mirar_si_el_permiso_sigue_en_uso():
    cuerpo = _funcion(EN_COLA, "retiro_calendar_permiso_en_uso")
    assert "set application_name = 'cruza_negocios:resolucion'" in cuerpo and "set search_path = ''" in cuerpo
    assert "i.config ->> 'cuenta_google' = v_retiro.cuenta_google" in cuerpo
    assert "v_retiro.sin_eventos" in cuerpo
    assert "(v_retiro.cuenta_google = ti.config ->> 'cuenta_google') is not false" in cuerpo


def test_el_panel_no_tiene_funciones_para_preguntar_por_una_cuenta_de_google():
    sql = "".join(m.read_text(encoding="utf-8") for m in MIGRACIONES.glob("*.sql"))
    assert "calendar_cuenta_google_de" not in sql and "calendar_cuenta_google_en_uso" not in sql
