"""Protecciones de la migración del retiro de Google Calendar en la baja (sin base).

El comportamiento se prueba en `supabase/tests/turnos_126_retiro_calendar.sql` y en
`apps/enviador/enviador_app/tests/test_retiro_calendario_integracion.py`; acá se fija que cada protección siga escrita.
"""

import re
from pathlib import Path

import pytest

MIGRACIONES = Path(__file__).resolve().parents[1] / "supabase" / "migrations"


CAMBIO_DE_CUENTA = "20260103005730_retiro_de_calendar_al_cambiar_de_cuenta.sql"


def _sql(nombre: str = "20260103005650_retiro_de_calendar_en_la_baja.sql") -> str:
    texto = (MIGRACIONES / nombre).read_text(encoding="utf-8")
    sin_comentarios = "\n".join(x.split("--")[0] for x in texto.splitlines())
    return re.sub(r"\s+", " ", sin_comentarios)


def _funcion(nombre: str, sql: str | None = None) -> str:
    cuerpo = re.search(rf"function public\.{nombre}\(.*?\bas \$\$(.*?)\$\$;", sql or _sql())
    assert cuerpo, f"no se crea {nombre}"
    return cuerpo.group(1)


# (función, fragmento que la protege)
PROTECCIONES = [
    ("iniciar_retiro_calendar", "delete from public.tenant_integrations"),
    ("iniciar_retiro_calendar", "pg_advisory_xact_lock"),
    ("iniciar_retiro_calendar", "now() + interval '2 minutes', now() + interval '24 hours'"),
    ("iniciar_retiro_calendar", "and pg_catalog.lower(b.time_range) > now() and (b.google_calendar_event_id"),
    ("iniciar_retiro_calendar", "set google_calendar_event_id = null"),
    (
        "iniciar_retiro_calendar",
        "and b.professional_id = p_professional_id and pg_catalog.lower(b.time_range) > now() and b.google",
    ),
    ("bookings_evento_tras_retiro", "delete from public.calendar_retiro_eventos e"),
    ("bookings_evento_tras_retiro", "elsif pg_catalog.lower(new.time_range) > now() then"),
    ("bookings_evento_tras_retiro", "insert into public.calendar_retiro_eventos"),
    ("reclamar_retiro_calendar", "r.proximo_intento_at <= now()"),
    ("reclamar_retiro_calendar", "for update skip locked"),
    (
        "reclamar_retiro_calendar",
        "set intentos = r.intentos + 1, proximo_intento_at = now() + pg_catalog.make_interval",
    ),
    ("reclamar_retiro_calendar", "v_fila.intentos + 1 >= 10 or now() >= v_fila.vence_at"),
    ("eventos_retiro_calendar", "r.intentos = p_intentos"),
    ("eventos_retiro_calendar", "r.tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"),
    ("marcar_evento_retirado", "r.intentos = p_intentos"),
    ("marcar_evento_retirado", "r.tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"),
    ("retiro_calendar_permiso_en_uso", "return true;"),
    ("retiro_calendar_permiso_en_uso", "ti.professional_id = v_retiro.professional_id"),
    ("retiro_calendar_permiso_en_uso", "from public.calendar_retiro_eventos e"),
    ("retiro_calendar_permiso_en_uso", "on i.tenant_id = p.tenant_id and i.professional_id = p.id"),
    ("reprogramar_retiro_calendar", "r.intentos = p_intentos"),
    ("cerrar_retiro_calendar", "r.intentos = p_intentos and r.estado = 'pendiente' and r.tenant_id = v_ctx"),
    ("cerrar_retiro_calendar", "delete from vault.secrets"),
    ("cerrar_retiro_calendar", "eventos_sin_borrar = v_quedan"),
    ("tenant_integrations_exige_cuenta_activa", "if v_activa is false then raise exception"),
    ("tenant_integrations_exige_cuenta_activa", "for share of u"),
    ("borrar_retiros_calendar_de_tenant_purgado", "delete from public.calendar_retiros"),
    ("calendar_retiros_borrar_secret", "delete from vault.secrets"),
    ("cuenta_tiene_calendar_conectado", "from public.calendar_retiros r where r.cuenta = v_actor"),
]

DISPARADORES = [
    "after update of is_active on public.professionals",
    "after update of is_active on public.tenant_users",
    "after update of google_calendar_event_id on public.bookings",
    "before insert on public.tenant_integrations",
    "after delete on public.calendar_retiros",
    "after update of status on public.tenants",
    "drop trigger professionals_baja_secret_calendar on public.professionals",
    "grant select (tenant_id, professional_id, estado, eventos_sin_borrar, creado_at, cerrado_at) "
    "on public.calendar_retiros to dashboard_service",
    "revoke all on public.calendar_retiros from public, anon, authenticated, service_role",
    "revoke all on public.calendar_retiro_eventos from public, anon, authenticated, service_role",
    "alter table public.calendar_retiros force row level security",
    "alter table public.calendar_retiro_eventos force row level security",
]


@pytest.mark.parametrize(("funcion", "fragmento"), PROTECCIONES)
def test_la_funcion_conserva_su_proteccion(funcion, fragmento):
    assert fragmento in _funcion(funcion)


@pytest.mark.parametrize("fragmento", DISPARADORES)
def test_la_migracion_conserva_disparadores_y_privilegios(fragmento):
    assert fragmento in _sql()


def test_las_funciones_no_quedan_ejecutables_por_cualquiera():
    sql = _sql()
    creadas = set(re.findall(r"create function public\.(\w+)\(", sql))
    revocadas = " ".join(re.findall(r"revoke all on function (.*?) from public, anon", sql))
    assert creadas <= set(re.findall(r"public\.(\w+)\(", revocadas))


# La migración que suma el cambio de cuenta del perfil, quién hizo la conexión y la revocación fallida.
PROTECCIONES_DEL_CAMBIO = [
    ("tenant_integrations_exige_cuenta_activa", "if v_activa is false then raise exception"),
    ("tenant_integrations_exige_cuenta_activa", "for share of u"),
    ("tenant_integrations_exige_cuenta_activa", "u.auth_user_id = v_actor for share;"),
    ("tenant_integrations_exige_cuenta_activa", "not v_ficha.is_active"),
    ("tenant_integrations_exige_cuenta_activa", "not v_ficha.is_owner and v_ficha.id is distinct from v_vinculada"),
    ("tenant_integrations_exige_cuenta_activa", "new.conectada_por := v_actor;"),
    ("tenant_integrations_exige_cuenta_activa", "new.conectada_por := null;"),
    ("iniciar_retiro_calendar", "pg_advisory_xact_lock"),
    ("iniciar_retiro_calendar", "v_vinculada := coalesce(p_cuenta, ("),
    ("iniciar_retiro_calendar", "coalesce(v_autor, v_vinculada), v_vinculada, v_secret"),
    ("iniciar_retiro_calendar", "now() + interval '2 minutes', now() + interval '24 hours'"),
    ("iniciar_retiro_calendar", "set google_calendar_event_id = null"),
    ("professionals_cambio_de_cuenta_retira_calendar", "iniciar_retiro_calendar(new.tenant_id, new.id, v_anterior)"),
    ("tenant_users_baja_retira_calendar", "i.tenant_id = new.tenant_id and i.integration_type"),
    ("tenant_users_baja_retira_calendar", "i.conectada_por = new.auth_user_id"),
    ("retiro_calendar_permiso_en_uso", "i.conectada_por = v_ficha.auth_user_id or p.tenant_user_id = v_ficha.id"),
    ("retiro_calendar_permiso_en_uso", "array[v_retiro.cuenta, v_retiro.cuenta_vinculada]"),
    ("retiro_calendar_permiso_en_uso", "r.cuenta = any (v_cuentas) or r.cuenta_vinculada = any (v_cuentas)"),
    ("retiro_calendar_permiso_en_uso", "tu.auth_user_id = any (v_cuentas)"),
    ("retiro_calendar_permiso_en_uso", "v_usa := pg_catalog.cardinality(v_cuentas) = 0 and exists"),
    ("retiro_calendar_permiso_en_uso", "return true;"),
    ("cuenta_tiene_calendar_conectado", "i.conectada_por = v_actor or p.tenant_user_id = v_ficha.id"),
    (
        "cuenta_tiene_calendar_conectado",
        "(r.cuenta = v_actor or r.cuenta_vinculada = v_actor) and r.estado = 'pendiente'",
    ),
    ("cerrar_retiro_calendar", "r.intentos = p_intentos and r.estado = 'pendiente' and r.tenant_id = v_ctx"),
    ("cerrar_retiro_calendar", "delete from vault.secrets"),
    ("cerrar_retiro_calendar", "when p_sin_revocar then 'sin_revocar'"),
    ("cerrar_retiro_calendar", "'google_calendar_revocation_failed'"),
]

DEL_CAMBIO = [
    "after update of tenant_user_id on public.professionals",
    "create trigger professionals_a_cambio_de_cuenta_retira_calendar",
    "before insert or update of secret_id on public.tenant_integrations",
    "grant select (conectada_por) on public.tenant_integrations to dashboard_service",
    "check (estado in ('pendiente', 'completo', 'vencido', 'sin_revocar'))",
    "grant execute on function public.cerrar_retiro_calendar(uuid, integer, boolean) to enviador",
    "revoke all on function public.iniciar_retiro_calendar(uuid, uuid, uuid), "
    "public.professionals_cambio_de_cuenta_retira_calendar(), public.cerrar_retiro_calendar(uuid, integer, boolean) "
    "from public, anon, authenticated, service_role",
]


@pytest.mark.parametrize(("funcion", "fragmento"), PROTECCIONES_DEL_CAMBIO)
def test_el_cambio_de_cuenta_conserva_su_proteccion(funcion, fragmento):
    assert fragmento in _funcion(funcion, _sql(CAMBIO_DE_CUENTA))


@pytest.mark.parametrize("fragmento", DEL_CAMBIO)
def test_la_migracion_del_cambio_conserva_disparadores_y_privilegios(fragmento):
    assert fragmento in _sql(CAMBIO_DE_CUENTA)


@pytest.mark.parametrize(
    "funcion",
    [
        "tenant_integrations_exige_cuenta_activa",
        "iniciar_retiro_calendar",
        "professionals_cambio_de_cuenta_retira_calendar",
        "tenant_users_baja_retira_calendar",
        "retiro_calendar_permiso_en_uso",
        "cuenta_tiene_calendar_conectado",
        "cerrar_retiro_calendar",
    ],
)
def test_las_funciones_del_cambio_fijan_el_search_path(funcion):
    assert re.search(rf"function public\.{funcion}\([^$]*set search_path = ''", _sql(CAMBIO_DE_CUENTA))


# La migración del permiso de ver turnos y del reemplazo de la cuenta de Google redefine funciones de las anteriores.
VER_TURNOS = "20260103005750_calendar_pide_ver_turnos.sql"


@pytest.mark.parametrize(
    ("funcion", "fragmento"),
    [
        ("tenant_integrations_exige_cuenta_activa", "if v_activa is false then raise exception"),
        ("tenant_integrations_exige_cuenta_activa", "for share of u"),
        ("tenant_integrations_exige_cuenta_activa", "u.auth_user_id = v_actor for share;"),
        ("tenant_integrations_exige_cuenta_activa", "not v_ficha.is_active"),
        ("tenant_integrations_exige_cuenta_activa", "new.conectada_por := v_actor;"),
        ("tenant_integrations_exige_cuenta_activa", "new.conectada_por := null;"),
        ("tenant_integrations_exige_cuenta_activa", "tp.permission_key = 'view_bookings'"),
        ("iniciar_retiro_calendar", "pg_advisory_xact_lock"),
        ("iniciar_retiro_calendar", "now() + interval '2 minutes', now() + interval '24 hours'"),
        ("iniciar_retiro_calendar", "set google_calendar_event_id = null"),
        ("store_professional_integration", "pg_advisory_xact_lock"),
        ("store_professional_integration", "perform public.iniciar_retiro_calendar(v_ctx, p_professional_id);"),
        ("store_professional_integration", "and p.is_active for share;"),
        ("store_professional_integration", "audit_log_append"),
        ("bookings_evento_tras_retiro", "is not false"),
        ("retiro_calendar_permiso_en_uso", "return true;"),
        ("retiro_calendar_permiso_en_uso", "v_usa := pg_catalog.cardinality(v_cuentas) = 0 and exists"),
        ("retirar_calendar_sin_permiso", "u.is_active and not u.is_owner"),
    ],
)
def test_las_redefiniciones_del_permiso_conservan_sus_protecciones(funcion, fragmento):
    assert fragmento in _funcion(funcion, _sql(VER_TURNOS).replace("create or replace function", "function"))


def test_la_busqueda_entre_negocios_sigue_declarada():
    assert "set application_name = 'cruza_negocios:resolucion'" in _sql(VER_TURNOS)


def test_las_funciones_nuevas_del_permiso_no_quedan_ejecutables():
    sql = _sql(VER_TURNOS)
    creadas = set(re.findall(r"create function public\.(\w+)\(", sql))
    revocadas = " ".join(re.findall(r"revoke all on function (.*?) from public, anon", sql))
    assert len(creadas) == 3 and creadas <= set(re.findall(r"public\.(\w+)\(", revocadas))
