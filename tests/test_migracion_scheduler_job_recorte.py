"""Chequeos estáticos (sin base de datos) de la migración que recorta las funciones de scheduler_job.

- Solo revoca EXECUTE a scheduler_job: no borra nada y no toca a otros roles.
- Revoca exactamente las funciones que el rol tenía y el job de vencimiento no llama.
- Cada función que el job llama sigue concedida a scheduler_job en alguna migración anterior y no se revoca.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004520_scheduler_job_recorte_de_funciones.sql"
JOB = RAIZ / "apps" / "jobs" / "jobs_vencimiento" / "proceso.py"

REVOCADAS = {
    "find_integration(text, uuid)",
    "get_integration_secret(uuid)",
    "record_notification_attempt(uuid, text, text, text, integer, text, uuid)",
    "enqueue_notification(uuid, text, text, jsonb, integer)",
    "complete_notification_outbox(uuid, text, text, integer)",
    "claim_notification_outbox(integer, integer, integer)",
    "resolve_outbox_delivery(uuid)",
    "registrar_entrega_outbox(uuid, text, text, text)",
    "encolar_aviso_negocio(text, jsonb, integer)",
    "reclamar_avisos_telegram(integer, integer, integer)",
}
CONSERVADAS = {
    "tenants_con_vencimientos",
    "expire_pending_bookings",
    "revert_expired_booking_changes",
    "prune_bot_sessions",
    "prune_notification_outbox",
    "podar_datos_web_vencidos",
    "podar_lista_espera_vencida",
    "podar_enlaces_turno_vencidos",
    "podar_envios_manuales_vencidos",
    "podar_pedidos_codigo_web_global",
}


def _sql(ruta: Path) -> str:
    lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_su_numero_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(MIGRACION.name.split("_")[0]) == 1


def test_solo_revoca_execute_a_scheduler_job():
    sentencias = [s.strip() for s in _sql(MIGRACION).split(";") if s.strip()]
    assert len(sentencias) == len(REVOCADAS)
    revocadas = set()
    for s in sentencias:
        m = re.fullmatch(r"revoke execute on function public\.(.+) from scheduler_job", s)
        assert m, s
        revocadas.add(m.group(1))
    assert revocadas == REVOCADAS


def test_no_borra_ni_toca_a_otros_roles():
    sql = _sql(MIGRACION)
    for prohibido in ("drop ", "delete ", "truncate", "alter ", "create ", "grant "):
        assert prohibido not in sql, prohibido
    for rol in ("bot_service", "dashboard_service", "platform_admin", "purge_job", "enviador", "web_reservas"):
        assert rol not in sql, rol


def test_el_job_llama_solo_lo_que_conserva():
    codigo = JOB.read_text(encoding="utf-8")
    llamadas = set(re.findall(r"public\.(\w+)\(", codigo))
    assert llamadas == CONSERVADAS
    sql = _sql(MIGRACION)
    for fn in CONSERVADAS:
        assert fn not in sql, fn


def test_las_revocadas_estaban_concedidas_a_scheduler_job_antes():
    previas = " ".join(_sql(m) for m in sorted(MIGRACIONES.glob("*.sql")) if m.name < MIGRACION.name)
    for firma in REVOCADAS:
        nombre = firma.split("(")[0]
        patron = rf"grant execute on function public\.{nombre}\([^)]*\)(?: to [^;]*?)?[ ,]*(?:to )?[^;]*scheduler_job"
        assert re.search(patron, previas), nombre
