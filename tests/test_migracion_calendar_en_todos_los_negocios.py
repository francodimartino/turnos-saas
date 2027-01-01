"""El permiso de una cuenta de Google se mira en todos los negocios, los candados se toman siempre en el mismo orden y
descartar una limpieza es por conexión (el comportamiento, en pgTAP)."""

import re
from pathlib import Path

MIGRACIONES = Path(__file__).resolve().parent.parent / "supabase/migrations"
VER_TURNOS = "20260103005750_calendar_pide_ver_turnos.sql"
DESCONEXION = "20260103005770_calendar_cuenta_de_google_y_descarte_por_conexion.sql"


def _funcion(migracion: str, nombre: str) -> str:
    sql = (MIGRACIONES / migracion).read_text(encoding="utf-8")
    definicion = re.search(rf"function public\.{nombre}\(.*?\n\$\$;", sql, re.S).group(0)
    sin_comentarios = "\n".join(x for x in definicion.splitlines() if not x.lstrip().startswith("--"))
    return re.sub(r"\s+", " ", sin_comentarios)


def test_el_retiro_busca_la_cuenta_de_google_sin_acotarla_a_un_negocio():
    cuerpo = _funcion(VER_TURNOS, "retiro_calendar_permiso_en_uso")
    consulta = "select 1 from public.tenant_integrations i where i.integration_type = 'google_calendar'"
    assert f"{consulta} and i.config ->> 'cuenta_google' = v_retiro.cuenta_google" in cuerpo


def test_la_desconexion_a_mano_busca_en_todos_los_negocios_y_declara_que_los_cruza():
    cuerpo = _funcion(DESCONEXION, "calendar_cuenta_google_en_uso")
    assert "set application_name = 'cruza_negocios:resolucion'" in cuerpo
    assert "returns boolean" in cuerpo
    assert "i.tenant_id = v_ctx" not in cuerpo and "r.tenant_id = v_ctx" not in cuerpo
    assert "contexto de tenant requerido" in cuerpo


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
