"""Chequeos estáticos (sin base de datos) de la migración de las solicitudes de cambio de email del panel.

- Número fijo y único, posterior a las ya mergeadas.
- Tabla con RLS forzada por negocio, hash del token (nunca el token), un solo pedido sin usar por usuario (índice único
  parcial), vencimiento acotado y borrado en cascada con el usuario.
- Privilegios mínimos: solo el rol del panel, y de `usada_at` solo el UPDATE.
- Los disparadores impiden reutilizar una solicitud usada o vencida; el de la purga fija el contexto del negocio.
- La poda global suma la tabla con la retención de 24 horas y vuelve a fijar la capacidad y los privilegios.
Lo que se comporta en la base (aislamiento con roles reales, bordes, concurrencia) está en
`supabase/tests/turnos_103_*` y en `tests/integracion/test_solicitudes_cambio_email.py`.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103005180"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")
TABLA = "public.solicitudes_cambio_email"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_y_es_unico():
    assert MIGRACION.exists()
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(NUMERO) == 1
    assert "20260103005030" in numeros and NUMERO > "20260103005030"


def test_la_tabla_guarda_el_hash_del_token_y_nunca_el_token():
    cuerpo = re.search(rf"create table {TABLA} \((.*?)\); ", _sql())
    assert cuerpo, "no se crea la tabla"
    assert "token_hash text not null check (token_hash ~ '^[0-9a-f]{64}$')" in cuerpo.group(1)
    columnas = [x.split()[0] for x in re.split(r", (?![^()]*\))", cuerpo.group(1)) if not x.startswith("constraint")]
    assert columnas == [
        "id",
        "tenant_id",
        "tenant_user_id",
        "email_nuevo",
        "token_hash",
        "created_at",
        "expira_at",
        "usada_at",
    ]
    assert "token text" not in cuerpo.group(1)


def test_el_vencimiento_esta_acotado_y_el_usuario_se_borra_en_cascada():
    sql = _sql()
    assert "expira_at > created_at and expira_at <= created_at + interval '48 hours'" in sql
    assert re.search(
        r"foreign key \(tenant_id, tenant_user_id\) references public\.tenant_users \(tenant_id, id\) "
        r"on delete cascade",
        sql,
    )


def test_hay_un_solo_pedido_sin_usar_por_usuario_y_los_indices_pedidos():
    sql = _sql()
    assert (
        f"create unique index solicitudes_cambio_email_una_vigente_uidx on {TABLA} (tenant_user_id) "
        "where usada_at is null" in sql
    )
    assert f"create unique index solicitudes_cambio_email_token_hash_uidx on {TABLA} (token_hash)" in sql
    assert f"on {TABLA} (tenant_id, tenant_user_id, created_at desc)" in sql
    assert f"on {TABLA} (expira_at)" in sql


def test_rls_forzada_y_aislamiento_por_negocio_con_la_capacidad_de_la_purga_solo_para_el_dueno():
    sql = _sql()
    assert f"alter table {TABLA} enable row level security" in sql
    assert f"alter table {TABLA} force row level security" in sql
    assert re.search(
        rf"create policy tenant_isolation on {TABLA} using \( ?tenant_id = "
        r"nullif\(current_setting\('app\.current_tenant_id', true\), ''\)::uuid ?\)",
        sql,
    )
    assert f"create policy dueno_cruza_negocios on {TABLA}" in sql
    assert "{cruza_negocios:purga}" in sql
    assert "pg_has_role(current_user" in sql


def test_los_privilegios_son_los_minimos_y_solo_para_el_rol_del_panel():
    sql = _sql()
    assert f"revoke all on {TABLA} from public, anon, authenticated, service_role;" in sql
    assert re.findall(r"grant [^;]+;", sql) == [
        f"grant select, insert, delete on {TABLA} to dashboard_service;",
        f"grant update (usada_at) on {TABLA} to dashboard_service;",
        "grant execute on function public.podar_datos_web_vencidos() to scheduler_job;",
    ]
    assert "with grant option" not in sql


def test_los_disparadores_impiden_reutilizar_y_ninguna_funcion_auxiliar_es_ejecutable():
    sql = _sql()
    for nombre in (
        "solicitudes_cambio_email_limpiar_vencidas",
        "solicitudes_cambio_email_validar_uso",
        "borrar_solicitudes_cambio_email_de_tenant_purgado",
    ):
        assert re.search(rf"create function public\.{nombre}\(\) returns trigger", sql), nombre
        assert f"revoke all on function public.{nombre}() from public, anon, authenticated, service_role;" in sql, (
            nombre
        )
    assert "solicitud_cambio_email_usada" in sql
    assert "solicitud_cambio_email_vencida" in sql
    assert "before update on public.solicitudes_cambio_email" in sql
    assert "before insert on public.solicitudes_cambio_email" in sql


def test_la_purga_borra_las_solicitudes_del_negocio_con_su_contexto():
    sql = _sql()
    funcion = re.search(
        r"create function public\.borrar_solicitudes_cambio_email_de_tenant_purgado\(\) (.*?) \$\$; ", sql
    )
    assert funcion
    assert "security definer" in funcion.group(1)
    assert "set search_path = ''" in funcion.group(1)
    assert "delete from public.solicitudes_cambio_email s where s.tenant_id = new.id" in funcion.group(1)
    assert "when (new.status in ('purging', 'purged') and old.status is distinct from new.status)" in sql


def test_la_poda_global_suma_la_tabla_con_24_horas_y_conserva_capacidad_y_privilegios():
    sql = _sql()
    assert "drop function public.podar_datos_web_vencidos();" in sql
    assert "cambios_email integer" in sql
    assert "where x.expira_at < now() - interval '24 hours'" in sql
    assert sql.count("for update skip locked") == 5
    assert "alter function public.podar_datos_web_vencidos() set application_name = 'cruza_negocios:purga';" in sql
    assert (
        "revoke all on function public.podar_datos_web_vencidos() from public, anon, authenticated, service_role;"
        in sql
    )


def test_no_hay_secretos_ni_menciones_externas_en_la_migracion():
    texto = MIGRACION.read_text(encoding="utf-8").lower()
    for prohibida in ("arnes", "arnés", "ola ", "tarea"):
        assert prohibida not in texto, prohibida
    assert "disable trigger" not in texto
