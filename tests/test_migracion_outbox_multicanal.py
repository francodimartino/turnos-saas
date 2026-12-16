"""Chequeos estáticos (sin base de datos) de la migración del outbox multicanal.

- Solo depende de migraciones anteriores a su numeración (canales_cliente, avisos_negocio_config).
- Es aditiva: no borra columnas ni tablas.
- Las funciones son SECURITY DEFINER con search_path vacío y EXECUTE acotado; la interna no tiene ninguno.
- Conserva las columnas que ya existían (las usan las migraciones posteriores).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004000_outbox_multicanal.sql"
NUMERO = MIGRACION.name.split("_")[0]

EXECUTE_ESPERADO = {
    "resolve_outbox_delivery(uuid)": "scheduler_job",
    "registrar_entrega_outbox(uuid, text, text, text)": "scheduler_job",
    "encolar_aviso_negocio(text, jsonb, integer)": "bot_service, dashboard_service, scheduler_job",
    "reclamar_avisos_telegram(integer, integer, integer)": "scheduler_job",
}


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_solo_depende_de_migraciones_anteriores():
    sql = _sql()
    for tabla in ("canales_cliente", "avisos_negocio_config"):
        assert f"public.{tabla}" in sql
        creadoras = [
            m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql") if f"create table public.{tabla} " in _sql(m)
        ]
        assert creadoras and all(n < NUMERO for n in creadoras), tabla


def test_es_aditiva():
    sql = _sql()
    assert "drop table" not in sql
    assert "drop column" not in sql
    assert "truncate" not in sql
    assert re.findall(r"drop constraint (\w+)", sql) == ["notification_outbox_channel_check"]
    assert re.findall(r"alter column (\w+) drop not null", sql) == ["end_customer_id", "channel"]


def test_funciones_definer_con_search_path_y_execute_acotado():
    sql = _sql()
    for firma, roles in EXECUTE_ESPERADO.items():
        assert f"revoke all on function public.{firma} from public, anon, authenticated, service_role" in sql
        grants = re.findall(rf"grant execute on function public\.{re.escape(firma)} to ([^;]+)", sql)
        assert grants == [roles], firma
    interna = "outbox_destinatarios(uuid, uuid)"
    assert f"revoke all on function public.{interna} from public, anon, authenticated, service_role" in sql
    assert f"grant execute on function public.{interna}" not in sql
    assert sql.count("security definer set search_path = ''") >= 5


def test_el_check_de_plantillas_y_destino():
    sql = _sql()
    assert "constraint notification_outbox_destino_check check (destino in ('cliente', 'negocio'))" in sql
    assert "notification_outbox_plantilla_check" in sql
    for plantilla in (
        "aviso_negocio_reserva",
        "aviso_negocio_cancelacion",
        "aviso_negocio_movimiento",
        "aviso_negocio_aprobacion",
        "cambio_horario_aprobado",
        "cambio_horario_rechazado",
        "cambio_horario_vencido",
        "sincronizacion_calendar",
    ):
        assert f"'{plantilla}'" in sql, plantilla


def test_no_toca_el_reclamo_ni_el_cierre():
    sql = _sql()
    assert "function public.claim_notification_outbox" not in sql
    assert "function public.complete_notification_outbox" not in sql
    assert "function public.enqueue_notification(" not in sql


def test_el_aviso_al_negocio_exige_booking_id():
    sql = _sql()
    assert "(p_params ->> 'booking_id') is null" in sql
    assert "el aviso al negocio exige params.booking_id" in sql


def test_el_reclamo_del_job_solo_toma_avisos_del_cliente_con_un_unico_canal_verificado_telegram():
    sql = _sql()
    cuerpo = sql[sql.index("create function public.reclamar_avisos_telegram") :]
    assert "for update of q skip locked" in cuerpo
    assert cuerpo.count("q.destino = 'cliente'") == 1 and cuerpo.count("o.destino = 'cliente'") == 2
    assert cuerpo.count("cc.canal = 'telegram' and cc.verificado_at is not null") == 3
    assert cuerpo.count("and cc.verificado_at is not null) = 1") == 3  # único canal verificado


def test_unir_fichas_ya_no_descarta_avisos_por_su_canal_de_origen():
    unir = MIGRACIONES / "20260103004460_unir_avisos_multicanal.sql"
    original = MIGRACIONES / "20260103004400_unir_end_customers.sql"
    assert unir.name.split("_")[0] > original.name.split("_")[0]
    assert unir.name.split("_")[0] > "20260103004450"
    nuevo = _sql(unir)
    assert "create or replace function public.unir_end_customers_core(" in nuevo
    assert "canal_sin_identificador" not in nuevo and "'failed'" not in nuevo
    assert "update public.notification_outbox o set end_customer_id = p_principal" in nuevo
    assert "canal_sin_identificador" in _sql(original)  # la versión anterior sí lo hacía: por eso se reemplaza


def test_el_reclamo_cierra_sent_la_fila_con_telegram_ya_entregado_antes_de_reclamar_o_ir_a_failed():
    sql = _sql()
    cuerpo = sql[sql.index("create function public.reclamar_avisos_telegram") :]
    cierre = cuerpo.index("set status = 'sent'")
    dead_letter = cuerpo.index("set status = 'failed'")
    reclamo = cuerpo.index("return query")
    assert cierre < dead_letter < reclamo  # se cierra antes de poder reclamarla o mandarla a failed
    sentencia = cuerpo[cierre:dead_letter]
    assert "(o.entregas -> ('cc:' || cc.id::text)) ->> 'estado', '') = 'sent'" in sentencia
    assert "cc.canal = 'telegram'" in sentencia and "o.status = 'pending'" in sentencia


def test_unir_fichas_conserva_la_aceptacion_de_la_politica_y_no_pierde_lo_anterior():
    nueva = MIGRACIONES / "20260103004540_unir_conserva_politica.sql"
    anterior = MIGRACIONES / "20260103004460_unir_avisos_multicanal.sql"
    assert nueva.name.split("_")[0] > anterior.name.split("_")[0]
    sql_nuevo, sql_anterior = _sql(nueva), _sql(anterior)
    assert "politica_version = case when ec.politica_aceptada_at is null" in sql_nuevo
    assert "politica_aceptada_at = case when ec.politica_aceptada_at is null" in sql_nuevo
    assert "drop " not in sql_nuevo and "grant " not in sql_nuevo
    # el cuerpo es el vigente de la migración anterior: solo cambia el traspaso de la política
    quitar = re.compile(r"extra_data = v_a.extra_data \|\| ec.extra_data(?:, politica_version = case .*? end)? where")
    assert quitar.sub("extra_data = v_a.extra_data || ec.extra_data where", sql_nuevo) != sql_nuevo
    comun = sql_anterior[sql_anterior.index("create or replace function") :]
    nuevo = sql_nuevo[sql_nuevo.index("create or replace function") :]
    assert nuevo.replace(
        quitar.search(nuevo).group(0), "extra_data = v_a.extra_data || ec.extra_data where"
    ) == comun
