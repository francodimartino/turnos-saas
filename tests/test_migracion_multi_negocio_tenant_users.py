"""Chequeos estáticos de la migración que permite la misma cuenta en varios negocios (tenant_users).

- Es de plataforma: idéntica a su plantilla; ordena después de las anteriores y lleva el número fijo.
- Cambia la unicidad de (auth_user_id) a (tenant_id, auth_user_id), agrega display_name y aceptada_at, rellena
  aceptada_at con created_at y crea el índice por cuenta.
- Los grants por columna de las columnas nuevas no tocan a platform_admin_readonly ni a los demás roles.
- El código que da de alta staff usa la clave de conflicto nueva.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
PLANTILLAS = RAIZ / "platform" / "infra" / "rls-policy-templates"
NOMBRE = "20260103005400_multi_negocio_tenant_users.sql"
RETIRO = "20260103005550_retirar_cuenta_tiene_otro_negocio.sql"


def _sql() -> str:
    texto = (MIGRACIONES / NOMBRE).read_text(encoding="utf-8")
    lineas = [x for x in texto.splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado_y_nadie_mas_lo_usa():
    assert (MIGRACIONES / NOMBRE).is_file()
    assert len(list(MIGRACIONES.glob("20260103005400_*.sql"))) == 1


def test_es_identica_a_su_plantilla():
    assert (PLANTILLAS / NOMBRE).read_bytes() == (MIGRACIONES / NOMBRE).read_bytes()


def test_cambia_la_unicidad_a_tenant_y_cuenta():
    sql = _sql()
    assert "drop constraint tenant_users_auth_user_id_key" in sql
    assert re.search(r"add constraint tenant_users_tenant_id_auth_user_id_key unique \(tenant_id, auth_user_id\)", sql)


def test_agrega_las_columnas_con_su_check_y_rellena_aceptada_at():
    sql = _sql()
    assert "add column display_name text null" in sql
    assert "add column aceptada_at timestamptz null" in sql
    assert re.search(r"char_length\(display_name\) between 1 and 120", sql)
    assert "display_name !~ '[[:cntrl:]]'" in sql
    assert "update public.tenant_users set aceptada_at = created_at where aceptada_at is null" in sql


def test_crea_el_indice_por_cuenta():
    assert re.search(r"create index tenant_users_auth_user_id_idx on public\.tenant_users \(auth_user_id\)", _sql())


def test_grants_de_las_columnas_nuevas_solo_para_dashboard_service():
    sql = _sql()
    assert "grant select (display_name, aceptada_at) on public.tenant_users to dashboard_service" in sql
    assert "grant insert (display_name, aceptada_at) on public.tenant_users to dashboard_service" in sql
    assert "grant update (display_name, aceptada_at) on public.tenant_users to dashboard_service" in sql
    # nada para el readonly ni para otros roles, y no se vuelve a abrir el UPDATE recortado
    destinos = re.findall(r"grant (?:select|insert|update) \([^)]*\) on public\.tenant_users to ([a-z_]+)", sql)
    assert set(destinos) == {"dashboard_service"}
    assert "auth_user_id" not in " ".join(re.findall(r"grant update \([^)]*\)", sql))


def test_es_no_destructiva_para_los_datos_y_documenta_como_volver_atras():
    sql = _sql()
    assert "drop table" not in sql and "drop column" not in sql and "truncate" not in sql and "delete from" not in sql
    comentarios = "\n".join(
        x for x in (MIGRACIONES / NOMBRE).read_text(encoding="utf-8").splitlines() if x.lstrip().startswith("--")
    )
    assert "volver atrás" in comentarios.lower()


def test_el_alta_de_staff_usa_la_clave_de_conflicto_nueva():
    codigo = (RAIZ / "platform/packages/platform_auth/platform_auth/invitaciones.py").read_text(encoding="utf-8")
    assert "on conflict (tenant_id, auth_user_id) do nothing" in codigo
    assert "on conflict (auth_user_id)" not in codigo


def test_el_relleno_corre_con_la_capacidad_de_purga_y_la_suelta():
    sql = _sql()
    i = sql.index("update public.tenant_users set aceptada_at")
    assert "select set_config('application_name', 'cruza_negocios:purga', true);" in sql[:i]
    assert "select set_config('application_name', '', true);" in sql[i:]


def test_la_funcion_de_rechazo_transitorio_es_definer_con_capacidad_y_grants_justos():
    sql = _sql()
    inicio = sql.index("create function public.cuenta_tiene_otro_negocio(")
    cuerpo = sql[inicio:]
    assert "security definer" in cuerpo and "set search_path = ''" in cuerpo
    assert "set application_name = 'cruza_negocios:resolucion'" in cuerpo
    assert "pg_catalog.pg_advisory_xact_lock" in cuerpo
    revoke = "revoke all on function public.cuenta_tiene_otro_negocio(uuid, uuid)"
    assert f"{revoke} from public, anon, authenticated, service_role" in cuerpo
    assert (
        "grant execute on function public.cuenta_tiene_otro_negocio(uuid, uuid) to dashboard_service, platform_admin;"
        in cuerpo
    )


def test_una_migracion_posterior_retira_la_funcion_del_rechazo_transitorio():
    """Las altas ya no rechazan una cuenta de otro negocio: la función quedó sin quien la llame."""
    retiro = MIGRACIONES / RETIRO
    assert (PLANTILLAS / RETIRO).read_bytes() == retiro.read_bytes()
    lineas = [x for x in retiro.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    assert [x.strip() for x in lineas if x.strip()] == ["drop function public.cuenta_tiene_otro_negocio(uuid, uuid);"]


def test_la_funcion_retirada_no_queda_en_las_listas_que_cruzan_negocios():
    for ruta in (
        "docs/force-rls.md",
        "supabase/tests/turnos_94_force_rls.sql",
        "supabase/inventario_privilegios.txt",
        "platform/infra/pgtap-tests/44_funciones_plataforma_grants.sql",
    ):
        assert "cuenta_tiene_otro_negocio" not in (RAIZ / ruta).read_text(encoding="utf-8"), ruta
