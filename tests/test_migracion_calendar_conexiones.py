"""Chequeos estáticos (sin base de datos) de la migración que registra de forma permanente que un profesional tuvo
conexión de Calendar, y de su uso en la limpieza de eventos.

- Número fijo y único, posterior a las ya mergeadas.
- Tabla `calendar_conexiones` con RLS, FORCE y la policy de aislamiento; sin columnas de secretos ni de Google.
- Disparadores sobre `tenant_integrations` (alta y baja de Calendar) con una función SECURITY DEFINER de search_path
  vacío y sin EXECUTE para ningún rol; backfill de las conexiones que ya existen.
- `calendar_scrub_targets_core` conserva su firma, no agrega funciones públicas y lee el registro.
- La tabla la lee la purga, así que lleva la policy del dueño para la capacidad `purga`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103004920"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_y_es_unico():
    assert MIGRACION.exists()
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(NUMERO) == 1
    assert "20260103004910" in numeros and NUMERO > "20260103004910"


def test_la_tabla_guarda_solo_ids_y_fechas():
    sql = _sql()
    cuerpo = re.search(r"create table public\.calendar_conexiones \((.*?)\); ", sql)
    assert cuerpo, "no se crea public.calendar_conexiones"
    columnas = [
        c.split()[0] for c in re.split(r", (?![^()]*\))", cuerpo.group(1)) if not c.startswith(("primary", "foreign"))
    ]
    assert columnas == ["tenant_id", "professional_id", "primera_conexion_at", "ultima_conexion_at", "desconectada_at"]
    for prohibida in ("secret", "token", "refresh", "email", "config"):
        assert prohibida not in cuerpo.group(1)


def test_la_tabla_tiene_rls_force_y_policy_de_aislamiento_sin_grants():
    sql = _sql()
    assert "alter table public.calendar_conexiones enable row level security" in sql
    assert "alter table public.calendar_conexiones force row level security" in sql
    assert re.search(
        r"create policy tenant_isolation on public\.calendar_conexiones using \( ?tenant_id = "
        r"nullif\(current_setting\('app\.current_tenant_id', true\), ''\)::uuid ?\)",
        sql,
    )
    assert "revoke all on public.calendar_conexiones from public, anon, authenticated, service_role" in sql
    assert not re.search(r"grant [a-z, ]+ on (table )?public\.calendar_conexiones", sql)


def test_la_purga_abre_la_tabla_solo_al_dueno_con_su_capacidad():
    sql = _sql()
    assert "create policy dueno_cruza_negocios on public.calendar_conexiones" in sql
    assert "{cruza_negocios:purga}" in sql
    assert "pg_has_role(current_user" in sql


def test_la_funcion_de_registro_es_definer_con_search_path_vacio_y_sin_execute():
    sql = _sql()
    funcion = re.search(r"create (?:or replace )?function public\.calendar_conexiones_registrar\(\) (.*?) \$\$; ", sql)
    assert funcion, "no se crea la función de registro"
    assert "returns trigger" in funcion.group(1)
    assert "security definer" in funcion.group(1)
    assert "set search_path = ''" in funcion.group(1)
    assert "revoke all on function public.calendar_conexiones_registrar() from public" in sql
    assert "application_name" not in funcion.group(1)  # no cruza negocios: fija el contexto del negocio de la fila


def test_hay_un_disparador_al_conectar_y_otro_al_desconectar_solo_para_calendar_de_un_profesional():
    sql = _sql()
    alta = re.search(r"create trigger \w+ after insert on public\.tenant_integrations (.*?) execute function", sql)
    baja = re.search(r"create trigger \w+ after delete on public\.tenant_integrations (.*?) execute function", sql)
    assert alta and baja
    for disparador, fila in ((alta, "new"), (baja, "old")):
        assert "for each row" in disparador.group(1)
        assert f"{fila}.integration_type = 'google_calendar'" in disparador.group(1)
        assert f"{fila}.professional_id is not null" in disparador.group(1)


def test_el_registro_marca_la_desconexion_y_la_reconexion_sin_duplicar():
    sql = _sql()
    assert "on conflict (tenant_id, professional_id) do update" in sql
    assert "desconectada_at = null" in sql
    assert "desconectada_at = now()" in sql


def test_el_backfill_registra_las_conexiones_que_ya_existen_sin_duplicar():
    sql = _sql()
    assert re.search(
        r"insert into public\.calendar_conexiones \([^)]*\) select [^;]*from public\.tenant_integrations [^;]*"
        r"integration_type = 'google_calendar'[^;]*professional_id is not null[^;]*on conflict[^;]*do nothing",
        sql,
    )


def test_la_funcion_de_limpieza_conserva_la_firma_y_lee_el_registro():
    sql = _sql()
    assert re.findall(r"create (?:or replace )?function ([\w.]+)\(([^)]*)\)", sql)[-1] == (
        "public.calendar_scrub_targets_core",
        "p_tenant_id uuid, p_end_customer_id uuid, p_actor_type text",
    )
    assert "create or replace function public.calendar_scrub_targets_core" in sql
    cuerpo = sql.split("create or replace function public.calendar_scrub_targets_core")[1]
    assert "public.calendar_conexiones" in cuerpo
    assert "returns table (integration_id uuid, google_calendar_event_id text)" in cuerpo
    assert "security definer" not in cuerpo  # la función de lógica sigue siendo de invocador
    assert "select distinct" in cuerpo


def test_un_id_de_evento_guardado_prueba_que_hubo_conexion():
    cuerpo = _sql().split("create or replace function public.calendar_scrub_targets_core")[1]
    assert "google_calendar_event_id is not null" in cuerpo or "guardado is not null" in cuerpo


def test_no_se_agregan_funciones_publicas_ni_se_tocan_otras_tablas():
    sql = _sql()
    assert set(re.findall(r"create (?:or replace )?function ([\w.]+)\(", sql)) == {
        "public.calendar_conexiones_registrar",
        "public.calendar_scrub_targets_core",
    }
    for prohibido in ("drop table", "drop function", "truncate", "alter table public.tenant_integrations"):
        assert prohibido not in sql
