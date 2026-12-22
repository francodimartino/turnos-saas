"""Chequeos estáticos (sin base de datos) de la migración que cancela el turno cuando vence un cambio de horario
pendiente y el horario original ya pasó.

- Parte de la versión por negocio de la función (la que audita) y conserva firma, retorno y privilegios.
- Cancela solo si el original ya pasó (`lower(time_range) <= now()`), en la misma sentencia que limpia el cambio.
- Encola el aviso a la persona con su plantilla, el aviso al negocio y la sincronización de Calendar, en la misma
  sentencia; las plantillas nuevas entran al CHECK de la tabla sin quitar ninguna.
- Es posterior a la migración que la antecede, y no borra datos.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004830_cambio_vencido_original_pasado.sql"
ANTERIOR = MIGRACIONES / "20260103004810_vencimiento_por_negocio_y_auditado.sql"


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def _funcion() -> str:
    m = re.search(
        r"create or replace function public\.revert_expired_booking_changes\(p_tenant_id uuid\).*?\$\$;", _sql()
    )
    assert m
    return m.group(0)


def test_su_numero_es_unico_y_posterior_a_la_version_que_reemplaza():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count("20260103004830") == 1
    assert MIGRACION.name.split("_")[0] > ANTERIOR.name.split("_")[0]
    posteriores = [n for n in numeros if n > MIGRACION.name.split("_")[0]]
    # Solo cuenta redefinirla: una migración posterior puede nombrarla (p. ej. para fijarle una configuración).
    redefinicion = re.compile(
        r"(create|drop) (or replace )?function (if exists )?public\.revert_expired_booking_changes\b"
    )
    assert all(not redefinicion.search(_sql(next(MIGRACIONES.glob(f"{n}_*.sql")))) for n in posteriores), (
        "una migración posterior pisaría esta función"
    )


def test_no_borra_datos_y_solo_cambia_la_funcion_y_el_check_de_plantillas():
    sql = _sql()
    for prohibido in ("delete ", "truncate", "drop table", "drop column", "update public.audit_log"):
        assert prohibido not in sql, prohibido
    assert re.findall(r"drop constraint (\w+)", sql) == ["notification_outbox_plantilla_check"]
    assert re.findall(r"create (?:or replace )?function public\.(\w+)", sql) == ["revert_expired_booking_changes"]


def test_conserva_firma_privilegios_y_definer_con_search_path_vacio():
    sql = _sql()
    f = _funcion()
    assert "returns table (tenant_id uuid, booking_id uuid, outbox_id uuid)" in f
    assert "security definer set search_path = ''" in f
    revoke = "revoke all on function public.revert_expired_booking_changes(uuid)"
    assert f"{revoke} from public, anon, authenticated, service_role;" in sql
    assert sql.count("grant execute on function public.revert_expired_booking_changes(uuid) to scheduler_job;") == 1
    assert len(re.findall(r"grant ", sql)) == 1


def test_procesa_solo_el_negocio_recibido_y_bloquea_las_filas_en_orden():
    f = _funcion()
    assert "where x.tenant_id = p_tenant_id and x.status = 'confirmed' and x.cambio_pendiente_expira_at <= now()" in f
    assert "order by x.id for update" in f
    assert "and b.tenant_id = p_tenant_id" in f


def test_cancela_solo_si_el_original_ya_paso_y_limpia_el_cambio_en_la_misma_sentencia():
    f = _funcion()
    assert "lower(x.time_range) <= now() as cancelar" in f
    assert "set status = case when v.cancelar then 'cancelled' else b.status end" in f
    for columna in ("starts_at_propuesto", "ends_at_propuesto", "cambio_pendiente_expira_at"):
        assert f"{columna} = null" in f


def test_encola_los_tres_eventos_del_cancelado_en_la_misma_sentencia():
    f = _funcion()
    assert "'cambio_horario_vencido_cancelado'" in f and "'cambio_horario_vencido'" in f
    assert "'aviso_negocio_cambio_vencido_cancelado'" in f
    assert "'sincronizacion_calendar'" in f
    assert "insert into public.notification_outbox" in f
    assert f.count("insert into public.notification_outbox") == 3


def test_audita_con_motivo_distinto_y_sin_datos_de_la_persona():
    f = _funcion()
    m = re.search(r"auditados as \( insert into public\.audit_log \((.*?)\) select (.*?) from vencidos v \)", f)
    assert m and m.group(1) == "tenant_id, actor_type, action, entity, entity_id, metadata"
    assert "'system', 'booking_change_expired', 'bookings', v.id" in m.group(2)
    assert "'cambio_horario_expirado_original_pasado'" in m.group(2) and "'cambio_horario_expirado'" in m.group(2)
    assert not re.search(r"end_customer|email|telefono|identificador|canal|params", m.group(2))


def test_el_check_de_plantillas_agrega_las_dos_nuevas_sin_quitar_ninguna_existente():
    sql = _sql()
    check = re.search(r"add constraint notification_outbox_plantilla_check check \((.*?)\); ", sql + " ")
    assert check
    for plantilla in (
        "turno_vencido", "turno_confirmado", "turno_rechazado", "turno_cancelado", "turno_movido",
        "reserva_confirmada", "reserva_pendiente", "cambio_horario_aprobado", "cambio_horario_rechazado",
        "cambio_horario_vencido", "aviso_negocio_reserva", "aviso_negocio_cancelacion",
        "aviso_negocio_movimiento", "aviso_negocio_aprobacion", "sincronizacion_calendar",
        "cambio_horario_vencido_cancelado", "aviso_negocio_cambio_vencido_cancelado",
    ):  # fmt: skip
        assert f"'{plantilla}'" in check.group(1), plantilla
