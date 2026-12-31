"""Protecciones de la migración del retiro de Google Calendar en la baja (sin base).

El comportamiento se prueba en `supabase/tests/turnos_126_retiro_calendar.sql` y en
`apps/enviador/enviador_app/tests/test_retiro_calendario_integracion.py`; acá se fija que cada protección siga escrita.
"""

import re
from pathlib import Path

import pytest

MIGRACIONES = Path(__file__).resolve().parents[1] / "supabase" / "migrations"


def _sql() -> str:
    texto = (MIGRACIONES / "20260103005650_retiro_de_calendar_en_la_baja.sql").read_text(encoding="utf-8")
    sin_comentarios = "\n".join(x.split("--")[0] for x in texto.splitlines())
    return re.sub(r"\s+", " ", sin_comentarios)


def _funcion(nombre: str) -> str:
    cuerpo = re.search(rf"function public\.{nombre}\(.*?\bas \$\$(.*?)\$\$;", _sql())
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
