"""Chequeos estáticos (sin base de datos) de la migración que hace que la limpieza de Calendar pruebe el id
determinístico de los turnos sin id de evento guardado.

- Número fijo, único y posterior a las ya mergeadas.
- Reemplaza solo la función de lógica (misma firma): no agrega funciones, así que no cambia privilegios ni la lista de
  funciones que cruzan negocios (la pública conserva su capacidad declarada).
- El id que calcula la base es el mismo que `id_evento_de_turno`: el id del turno sin guiones, en minúsculas.
- No toca datos.
"""

import re
import uuid
from pathlib import Path

from turnos_negocio.calendario import id_evento_de_turno

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103004900"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_y_es_unico():
    assert MIGRACION.exists()
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(NUMERO) == 1
    assert "20260103004890" in numeros and NUMERO > "20260103004890"


def test_reemplaza_solo_la_funcion_de_logica_con_su_firma():
    sql = _sql()
    assert re.findall(r"create (?:or replace )?function ([\w.]+)\(([^)]*)\)", sql) == [
        ("public.calendar_scrub_targets_core", "p_tenant_id uuid, p_end_customer_id uuid, p_actor_type text")
    ]
    assert "create or replace function public.calendar_scrub_targets_core" in sql


def test_no_cambia_privilegios_ni_toca_datos():
    sql = _sql()
    for prohibido in ("grant ", "revoke ", "delete ", "truncate", "drop ", "alter ", "update ", "insert "):
        assert prohibido not in sql, prohibido


def test_el_id_determinístico_es_el_id_del_turno_sin_guiones():
    assert re.search(r"coalesce\( ?b\.google_calendar_event_id, replace\(b\.id::text, '-', ''\)\)", _sql())
    turno = uuid.UUID("12345678-1234-5678-1234-567812345678")
    assert id_evento_de_turno(turno) == str(turno).replace("-", "") == turno.hex


def test_el_turno_pendiente_no_se_prueba_y_no_hay_duplicados():
    sql = _sql()
    assert "b.status <> 'pending'" in sql or "b.status in (" in sql
    assert "select distinct" in sql
