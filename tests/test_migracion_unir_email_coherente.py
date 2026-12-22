"""Chequeo estático de la migración que deja coherente el email de la ficha al unir dos fichas (sin base de datos).

El comportamiento (casos de email verificado y sin verificar, aislamiento y roles) está en
`supabase/tests/turnos_88_*` y en `tests/integracion/test_unir_fichas_email.py` (concurrencia, roles reales).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004640_unir_email_coherente.sql"
ANTERIOR = MIGRACIONES / "20260103004600_borrar_canal_viejo_de_end_customers.sql"


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
    assert MIGRACION.name.split("_")[0] == "20260103004640"


def test_solo_recrea_la_funcion_interna_y_no_toca_permisos():
    sql = _sql()
    assert re.findall(r"create or replace function ([\w.]+)\(", sql) == ["public.unir_end_customers_core"]
    assert not re.search(r"\b(grant|revoke|drop)\b", sql)


def test_conserva_lo_que_ya_hacia_la_version_anterior():
    nuevo = _sql()
    anterior = _sql(ANTERIOR)
    anterior = anterior[anterior.index("create or replace function public.unir_end_customers_core") :]
    anterior = anterior[: anterior.index("create or replace function public.release_expired")]
    for fragmento in (
        "perform public.anonymize_end_customer_core(p_absorbida, p_actor_type, p_actor_id);",
        "order by ec.id for update;",
        "errcode = 'uf001'",
        "errcode = 'uf002'",
        "errcode = 'uf003'",
        "errcode = 'uf004'",
        "politica_aceptada_at = case when ec.politica_aceptada_at is null",
        "'customers_merged'",
    ):
        assert fragmento in nuevo
        assert fragmento in anterior


def test_alinea_la_columna_al_canal_verificado_y_traduce_el_choque_a_error_de_dominio():
    sql = _sql()
    assert "verificado_at is not null" in sql
    assert "when unique_violation then" in sql
    assert "using errcode = 'uf003'" in sql
