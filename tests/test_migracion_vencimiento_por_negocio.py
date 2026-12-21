"""Chequeos estáticos (sin base de datos) de la migración que hace que el vencimiento trabaje con un negocio por vez
y deje audit_log por negocio.

- Quita las funciones que vencían a todos los negocios juntos y deja las que reciben el negocio, más la que lista los
  negocios con algo para vencer; solo scheduler_job las ejecuta.
- Cada función procesa únicamente las filas del negocio recibido.
- Cada turno vencido inserta su fila con el tenant_id de su propio turno, actor `system` y metadata sin datos de la
  persona (solo el motivo), en la misma sentencia que el cambio (no hay una segunda pasada que pueda perderse).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACION = RAIZ / "supabase" / "migrations" / "20260103004810_vencimiento_por_negocio_y_auditado.sql"
FUNCIONES = ("expire_pending_bookings", "revert_expired_booking_changes")


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def _funcion(nombre: str) -> str:
    m = re.search(rf"create function public\.{nombre}\(p_tenant_id uuid\).*?\$\$;", _sql())
    assert m, nombre
    return m.group(0)


def test_su_numero_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACION.parent.glob("*.sql")]
    assert numeros.count(MIGRACION.name.split("_")[0]) == 1


def test_reemplaza_las_funciones_del_job_sin_parametro_y_no_borra_datos():
    sql = _sql()
    assert re.findall(r"drop function public\.(\w+)\(\)", sql) == list(FUNCIONES)
    assert re.findall(r"create function public\.(\w+)\(", sql) == ["tenants_con_vencimientos", *FUNCIONES]
    for prohibido in ("delete ", "truncate", "alter table", "drop table", "update public.audit_log"):
        assert prohibido not in sql, prohibido


def test_solo_scheduler_job_ejecuta_las_tres_funciones_y_son_definer_con_search_path_vacio():
    sql = _sql()
    for firma in (
        "tenants_con_vencimientos()",
        "expire_pending_bookings(uuid)",
        "revert_expired_booking_changes(uuid)",
    ):
        assert f"revoke all on function public.{firma} from public, anon, authenticated, service_role;" in sql, firma
        assert f"grant execute on function public.{firma} to scheduler_job;" in sql, firma
    assert len(re.findall(r"grant ", sql)) == 3
    assert len(re.findall(r"security definer set search_path = ''", sql)) == 3


def test_cada_funcion_procesa_solo_las_filas_del_negocio_recibido():
    assert "where b.tenant_id = p_tenant_id and b.status = 'pending' and b.pending_expires_at <= now()" in _funcion(
        "expire_pending_bookings"
    )
    assert (
        "where x.tenant_id = p_tenant_id and x.status = 'confirmed' and x.cambio_pendiente_expira_at <= now()"
        in _funcion("revert_expired_booking_changes")
    )


def test_el_listado_de_negocios_devuelve_solo_ids_con_las_mismas_condiciones_de_vencimiento():
    m = re.search(r"create function public\.tenants_con_vencimientos\(\) returns table \((.*?)\).*?\$\$;", _sql())
    assert m and m.group(1) == "tenant_id uuid"
    cuerpo = m.group(0)
    assert "b.status = 'pending' and b.pending_expires_at <= now()" in cuerpo
    assert "b.status = 'confirmed' and b.cambio_pendiente_expira_at <= now()" in cuerpo


def test_cada_vencimiento_inserta_su_audit_log_con_el_tenant_de_su_turno_en_la_misma_sentencia():
    for nombre, accion in (
        ("expire_pending_bookings", "booking_expired"),
        ("revert_expired_booking_changes", "booking_change_expired"),
    ):
        f = _funcion(nombre)
        m = re.search(r"auditados as \( insert into public\.audit_log \((.*?)\) select (.*?) from vencidos v \)", f)
        assert m, nombre
        assert m.group(1) == "tenant_id, actor_type, action, entity, entity_id, metadata"
        assert m.group(2).startswith(
            f"v.tenant_id, 'system', '{accion}', 'bookings', v.id, jsonb_build_object('motivo',"
        )


def test_la_metadata_de_la_auditoria_lleva_solo_el_motivo_sin_datos_de_la_persona():
    audit = re.findall(r"insert into public\.audit_log.*?from vencidos v", _sql())
    assert len(audit) == 2
    for a in audit:
        assert not re.search(r"end_customer|email|telefono|identificador|canal|params", a)
    for m in re.finditer(r"jsonb_build_object\('motivo', '([a-z_]+)'\)", _sql()):
        assert m.group(1) in {"pending_expirado", "cambio_horario_expirado"}
