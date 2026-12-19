"""Chequeos estáticos (sin base de datos) de la migración que hace que el vencimiento deje audit_log por negocio.

- Reemplaza solo las dos funciones del job, con la misma firma y sin tocar permisos ni borrar nada.
- Cada turno vencido inserta su fila con el tenant_id de su propio turno, actor `system` y metadata sin datos de la
  persona (solo el motivo).
- La inserción está en la misma sentencia que el cambio (no hay una segunda pasada que pueda perderse).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACION = RAIZ / "supabase" / "migrations" / "20260103004620_vencimiento_audita_por_negocio.sql"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def _funcion(nombre: str) -> str:
    m = re.search(rf"create or replace function public\.{nombre}\(\).*?\$\$;", _sql())
    assert m, nombre
    return m.group(0)


def test_reemplaza_solo_las_dos_funciones_del_job_con_su_firma_y_sin_tocar_permisos_ni_datos():
    sql = _sql()
    assert re.findall(r"create (?:or replace )?function public\.(\w+)", sql) == [
        "expire_pending_bookings",
        "revert_expired_booking_changes",
    ]
    for prohibido in ("drop ", "delete ", "truncate", "grant ", "revoke ", "alter table", "update public.audit_log"):
        assert prohibido not in sql.replace("update public.bookings", ""), prohibido
    for nombre in ("expire_pending_bookings", "revert_expired_booking_changes"):
        f = _funcion(nombre)
        assert "returns table (tenant_id uuid, booking_id uuid, outbox_id uuid)" in f
        assert "security definer set search_path = ''" in f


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
    for m in re.finditer(r"jsonb_build_object\('motivo', '([a-z_]+)'\)", _sql()):
        assert m.group(1) in {"pending_expirado", "cambio_horario_expirado"}
    audit = re.findall(r"insert into public\.audit_log.*?from vencidos v", _sql())
    assert len(audit) == 2
    for a in audit:
        assert not re.search(r"end_customer|email|telefono|identificador|canal|params", a)
