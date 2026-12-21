"""Chequeo estático de la migración de la poda global de los datos efímeros de la web (sin base de datos).

Fija lo que se ve en el texto: la función nueva reemplaza a la anterior sin dejarla huérfana, es SECURITY DEFINER con
`search_path` vacío, borra de a lotes sin esperar filas ajenas (`for update skip locked`), respeta las retenciones
documentadas (una hora y 24 horas) y concede EXECUTE solo al rol del job programado. El comportamiento con los roles
reales está en `supabase/tests/turnos_87_*` y en `tests/integracion/test_poda_global_web.py`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103004630_poda_global_web.sql"
FIRMA = "public.podar_datos_web_vencidos()"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_el_numero_de_la_migracion_es_unico():
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert len(numeros) == len(set(numeros))
    assert MIGRACION.name.split("_")[0] == "20260103004630"


def test_reemplaza_la_poda_anterior_sin_dejar_funciones_huerfanas():
    sql = _sql()
    assert "drop function public.podar_codigos_web_vencidos();" in sql
    assert f"create function {FIRMA}" in sql


def test_la_funcion_es_security_definer_con_search_path_vacio():
    creacion = re.search(r"create function public\.podar_datos_web_vencidos\(\) returns (.*?) as \$\$", _sql())
    assert creacion
    assert "security definer" in creacion.group(1)
    assert "set search_path = ''" in creacion.group(1)


def test_la_unica_concesion_es_el_execute_al_job_programado():
    sql = _sql()
    assert re.findall(r"grant [^;]+;", sql) == [f"grant execute on function {FIRMA} to scheduler_job;"]
    assert f"revoke all on function {FIRMA} from public, anon, authenticated, service_role;" in sql
    assert "with grant option" not in sql


def test_las_retenciones_son_una_hora_y_24_horas_y_cubre_las_cuatro_tablas():
    sql = _sql()
    for tabla in ("codigos_web", "reservas_web_ip", "fallos_codigo_web", "claves_reserva_web"):
        assert f"delete from public.{tabla}" in sql, tabla
    assert sql.count("interval '1 hour'") >= 3
    assert sql.count("interval '24 hours'") >= 1


def test_borra_de_a_lotes_sin_esperar_filas_tomadas_por_otras_transacciones():
    sql = _sql()
    assert sql.count("for update skip locked") == 4
    assert sql.count("limit v_lote") == 4
