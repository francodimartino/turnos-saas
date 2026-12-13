"""Chequeo estático de la migración que deja a la web de reservas escribir en `audit_log`.

El único privilegio nuevo es el EXECUTE de `write_audit_log` (que deriva el actor de `session_user` y el tenant del
contexto): nada sobre `audit_log` ni sobre `audit_log_append`. La comparación contra la base real (con el rol real) está
en `supabase/tests/turnos_81_*` y en la prueba de integración de la web.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004510_web_reservas_escribe_audit_log.sql"
FIRMA = "public.write_audit_log(text, text, uuid, jsonb, uuid)"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_unico_grant_es_el_execute_de_write_audit_log_para_la_web():
    assert re.findall(r"grant [^;]+;", _sql()) == [f"grant execute on function {FIRMA} to web_reservas;"]


def test_no_toca_nada_mas():
    sql = _sql()
    assert "revoke" not in sql and "create " not in sql and "alter " not in sql
    assert "audit_log_append" not in sql and "on public.audit_log" not in sql
    assert "with grant option" not in sql


def test_la_funcion_existe_antes_y_deriva_el_actor_de_la_sesion():
    creadora = next(
        m for m in sorted(MIGRACIONES.glob("*.sql")) if "function public.write_audit_log(" in m.read_text("utf-8")
    )
    assert creadora.name.split("_")[0] < MIGRACION.name.split("_")[0]
    texto = creadora.read_text(encoding="utf-8")
    assert "public.audit_actor_type(session_user)" in texto
    mapeo = next(
        m for m in sorted(MIGRACIONES.glob("*.sql")) if "when 'web_reservas' then 'web'" in m.read_text("utf-8")
    )
    assert mapeo.name.split("_")[0] < MIGRACION.name.split("_")[0]


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
