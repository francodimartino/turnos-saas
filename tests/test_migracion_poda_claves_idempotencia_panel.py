"""Chequeos estáticos de la migración que suma las claves de idempotencia del panel a la poda global.

- Número fijo y único, posterior a la migración de la tabla.
- La función conserva su firma (el job de vencimiento y sus permisos no cambian), reemplaza a la anterior sin perder
  ninguna de sus podas y poda la tabla nueva a las 24 horas, por lotes.
- Vuelve a fijar la capacidad de la purga y los privilegios, que un `create or replace` no conserva por sí solo.
El comportamiento en la base está en `supabase/tests/turnos_107_*` y en los tests de integración del dashboard-backend.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103005230"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")
ANTERIOR = next(MIGRACIONES.glob("20260103005180_*.sql"))


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_es_unico_y_es_posterior_a_la_tabla():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob(f"{NUMERO}_*.sql"))) == 1
    assert NUMERO > "20260103005220"


def test_la_funcion_mantiene_su_firma_y_security_definer():
    nueva = _sql()
    firma = re.search(
        r"create or replace function public\.podar_datos_web_vencidos\(\) returns table \((.*?)\) language", nueva
    )
    anterior = re.search(
        r"create function public\.podar_datos_web_vencidos\(\) returns table \((.*?)\) language", _sql(ANTERIOR)
    )
    assert firma is not None and anterior is not None
    assert firma.group(1) == anterior.group(1)
    assert "security definer set search_path = ''" in nueva


def test_conserva_las_podas_anteriores_y_suma_la_de_las_claves_del_panel_a_las_24_horas_por_lotes():
    nueva = _sql()
    for tabla in (
        "codigos_web",
        "reservas_web_ip",
        "fallos_codigo_web",
        "claves_reserva_web",
        "solicitudes_cambio_email",
    ):
        assert f"delete from public.{tabla} " in nueva
    bloque = re.search(
        r"delete from public\.claves_idempotencia_panel k using \((.*?)\) l where (.*?) get diagnostics", nueva
    )
    assert bloque is not None
    assert "x.created_at < now() - interval '24 hours'" in bloque.group(1)
    assert "limit v_lote for update skip locked" in bloque.group(1)
    assert all(c in bloque.group(2) for c in ("tenant_id", "auth_user_id", "clave"))
    assert "v_claves := v_claves + v_borradas" in nueva


def test_vuelve_a_fijar_la_capacidad_de_la_purga_y_los_privilegios():
    nueva = _sql()
    assert "alter function public.podar_datos_web_vencidos() set application_name = 'cruza_negocios:purga';" in nueva
    assert (
        "revoke all on function public.podar_datos_web_vencidos() from public, anon, authenticated, service_role;"
        in nueva
    )
    assert "grant execute on function public.podar_datos_web_vencidos() to scheduler_job;" in nueva
    assert len(re.findall(r"grant ", nueva)) == 1
