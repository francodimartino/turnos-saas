"""Chequeos estáticos (sin base de datos) de la migración que separa el secreto del webhook del token del bot.

- Lleva el número indicado, agrega una columna nullable y trae cómo volver atrás.
- `get_integration_webhook_secret` es definer con search_path vacío y solo `bot_service` la ejecuta.
- `store_tenant_integration` conserva su firma y separa el secreto del webhook; el trigger libera el secret de Vault.
- Está en el allowlist del pgTAP de funciones definer y en el inventario de privilegios; tiene su pgTAP.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103005250_webhook_secret_separado.sql"
FIRMA = "public.get_integration_webhook_secret(uuid)"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_indicado_y_nadie_mas_lo_usa():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob("20260103005250_*.sql"))) == 1


def test_agrega_una_columna_nullable_y_documenta_como_volver_atras():
    sql = _sql()
    assert "add column webhook_secret_id uuid null unique" in sql
    assert "drop table" not in sql and "drop column" not in sql and "truncate" not in sql
    comentarios = "\n".join(
        x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if x.lstrip().startswith("--")
    )
    assert "drop function public.get_integration_webhook_secret(uuid)" in comentarios
    assert "drop column webhook_secret_id" in comentarios


def test_la_lectura_es_definer_con_search_path_vacio_y_solo_bot_service_la_ejecuta():
    sql = _sql()
    inicio = sql.index("create function public.get_integration_webhook_secret(")
    cuerpo = sql[inicio : sql.index(f"revoke all on function {FIRMA}", inicio)]
    assert "security definer" in cuerpo and "set search_path = ''" in cuerpo
    assert "v_ctx is null" in cuerpo and "v_tenant_id <> v_ctx" in cuerpo
    assert f"revoke all on function {FIRMA} from public, anon, authenticated, service_role" in sql
    assert f"grant execute on function {FIRMA} to bot_service;" in sql
    assert sql.count(f"grant execute on function {FIRMA}") == 1


def test_get_integration_secret_no_se_toca_ni_se_le_agregan_roles():
    sql = _sql()
    assert "get_integration_secret" not in sql


def test_store_tenant_integration_conserva_la_firma_y_separa_el_webhook():
    sql = _sql()
    assert (
        "create or replace function public.store_tenant_integration( p_tenant_id uuid, p_integration_type text, "
        "p_config jsonb, p_secret text ) returns uuid"
    ) in sql
    inicio = sql.index("create or replace function public.store_tenant_integration(")
    cuerpo = sql[inicio : sql.index("create function public.tenant_integrations_liberar_webhook_secret")]
    assert "security definer" in cuerpo and "set search_path = ''" in cuerpo
    assert "session_user <> 'platform_admin'" in cuerpo
    assert "(v_json - 'webhook_secret')::text" in cuerpo
    assert "vault.create_secret( v_webhook," in cuerpo


def test_el_trigger_libera_el_secret_del_webhook_al_purgar_y_al_borrar():
    sql = _sql()
    assert "before update of secret_id on public.tenant_integrations" in sql
    assert "after delete on public.tenant_integrations" in sql
    inicio = sql.index("create function public.tenant_integrations_liberar_webhook_secret")
    cuerpo = sql[inicio : sql.index("revoke all on function public.tenant_integrations_liberar_webhook_secret")]
    assert "set search_path = ''" in cuerpo
    assert cuerpo.count("delete from vault.secrets") == 2


def test_migra_los_datos_existentes_sin_perderlos():
    sql = _sql()
    inicio = sql.index("do $$ declare v_fila record;")
    bloque = sql[inicio:]
    # primero se guarda el valor en el secret nuevo; recién después se lo quita del JSON del token
    assert bloque.index("vault.create_secret(") < bloque.index("vault.update_secret(")
    assert "(v_json - 'webhook_secret')::text" in bloque
    assert "delete from" not in bloque


def test_esta_en_el_allowlist_del_pgtap_44_y_en_el_inventario():
    pgtap = (RAIZ / "platform" / "infra" / "pgtap-tests" / "44_funciones_plataforma_grants.sql").read_text(
        encoding="utf-8"
    )
    assert "('get_integration_webhook_secret')" in pgtap
    assert "('get_integration_webhook_secret', 'bot_service')" in pgtap
    assert pgtap.count("'get_integration_webhook_secret',") == 1  # solo bot_service
    inventario = (RAIZ / "supabase" / "inventario_privilegios.txt").read_text(encoding="utf-8").splitlines()
    lineas = [x for x in inventario if "get_integration_webhook_secret" in x]
    assert lineas == ["bot_service | funcion | public.get_integration_webhook_secret(p_integration_id uuid) | EXECUTE"]


def test_tiene_su_pgtap_de_grants_y_aislamiento():
    pgtap = (RAIZ / "supabase" / "tests" / "turnos_107_webhook_secret_separado.sql").read_text(encoding="utf-8")
    for rol in ("dashboard_service", "enviador", "purge_job"):
        assert f"'{rol}'" in pgtap
    assert "get_integration_webhook_secret" in pgtap and "webhook_secret_id" in pgtap
