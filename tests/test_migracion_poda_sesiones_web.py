"""Chequeos estáticos de la migración que suma las sesiones de la web a la poda global.

- Número fijo y único, posterior a la última redefinición anterior de la poda.
- La función conserva su firma (el job y sus permisos no cambian), mantiene todas las podas anteriores y suma la de
  `sesiones_web`: la sesión que dejó de valer hace más de 24 horas, por cualquiera de sus cuatro causas, por lotes.
- Vuelve a fijar la capacidad de la purga y los privilegios.
El comportamiento en la base está en `supabase/tests/turnos_113_poda_sesiones_web.sql`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103005440"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")
ANTERIOR = next(MIGRACIONES.glob("20260103005290_*.sql"))

CABECERA = r"create or replace function public\.podar_datos_web_vencidos\(\) returns table \((.*?)\) language"


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_y_es_unico():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob(f"{NUMERO}_*.sql"))) == 1


def test_la_funcion_mantiene_su_firma_y_security_definer():
    nueva = _sql()
    firma = re.search(CABECERA, nueva)
    anterior = re.search(CABECERA, _sql(ANTERIOR))
    assert firma is not None and anterior is not None
    assert firma.group(1) == anterior.group(1)
    assert "security definer set search_path = ''" in nueva
    assert "drop " not in nueva


def test_conserva_las_podas_anteriores():
    nueva = _sql()
    bloques_anteriores = re.findall(r"delete from public\.\w+ \w using .*? get diagnostics", _sql(ANTERIOR))
    assert len(bloques_anteriores) == 6
    for bloque in bloques_anteriores:
        assert bloque in nueva


def test_suma_la_poda_de_las_sesiones_con_24_horas_de_margen_por_lotes():
    bloque = re.search(r"delete from public\.sesiones_web s using \((.*?)\) l where s\.id = l\.id;", _sql())
    assert bloque is not None
    seleccion = bloque.group(1)
    for condicion in (
        "x.revocada_at < now() - interval '24 hours'",
        "x.expira_at < now() - interval '24 hours'",
        "x.ultimo_uso_at < now() - interval '14 days' - interval '24 hours'",
        "x.created_at < now() - interval '30 days' - interval '24 hours'",
    ):
        assert condicion in seleccion
    assert "limit v_lote for update skip locked" in seleccion


def test_vuelve_a_fijar_la_capacidad_de_la_purga_y_los_privilegios():
    nueva = _sql()
    assert "alter function public.podar_datos_web_vencidos() set application_name = 'cruza_negocios:purga';" in nueva
    assert (
        "revoke all on function public.podar_datos_web_vencidos() from public, anon, authenticated, service_role;"
        in nueva
    )
    assert "grant execute on function public.podar_datos_web_vencidos() to scheduler_job;" in nueva
    assert len(re.findall(r"grant ", nueva)) == 1
