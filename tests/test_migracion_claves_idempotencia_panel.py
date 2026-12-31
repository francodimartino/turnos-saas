"""Chequeos estáticos (sin base de datos) de la migración de las claves de idempotencia de las altas del panel.

- Número fijo y único, posterior a las ya mergeadas.
- Tabla con RLS forzada por negocio, clave primaria (negocio, usuario, clave), huella en hexadecimal (nunca el pedido),
  estado y respuesta que van juntos, y borrado en cascada con el usuario.
- Privilegios mínimos: solo el rol del panel, y del UPDATE solo estado, respuesta y fecha.
- Las operaciones que acepta la tabla son las que usa el servicio.
Lo que se comporta en la base (aislamiento con roles reales, bordes, concurrencia) está en
`supabase/tests/turnos_107_*` y en `apps/dashboard-backend/dashboard_backend/tests/test_turnos_integracion.py`.
"""

import re
from pathlib import Path

from dashboard_backend import idempotencia

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103005220"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")
TABLA = "public.claves_idempotencia_panel"


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_y_es_unico():
    assert MIGRACION.exists()
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(NUMERO) == 1
    assert "20260103005200" in numeros and NUMERO > "20260103005200"


def test_la_tabla_no_guarda_el_pedido_solo_su_huella_y_la_respuesta():
    cuerpo = re.search(rf"create table {TABLA} \((.*?)\); ", _sql())
    assert cuerpo, "no se crea la tabla"
    columnas = [
        x.split()[0]
        for x in re.split(r", (?![^()]*\))", cuerpo.group(1))
        if not x.startswith(("constraint", "primary"))
    ]
    assert columnas == [
        "tenant_id",
        "auth_user_id",
        "clave",
        "operacion",
        "huella",
        "estado_http",
        "respuesta",
        "toma",
        "created_at",
    ]
    assert "huella text not null check (huella ~ '^[0-9a-f]{64}$')" in cuerpo.group(1)
    assert "primary key (tenant_id, auth_user_id, clave)" in cuerpo.group(1)
    assert "check ((estado_http is null) = (respuesta is null))" in cuerpo.group(1)
    assert "estado_http smallint null check (estado_http between 200 and 299)" in cuerpo.group(1)


def test_las_operaciones_de_la_tabla_son_las_del_servicio():
    # Vale el último `check` de las migraciones: cada operación nueva lo vuelve a crear.
    checks = [
        lista
        for ruta in sorted(MIGRACIONES.glob("*.sql"))
        if "claves_idempotencia_panel" in (texto := ruta.read_text(encoding="utf-8").lower())
        for lista in re.findall(r"operacion in \s*\((.*?)\)", texto, re.S)
    ]
    en_tabla = set(re.findall(r"'(\w+)'", checks[-1]))
    en_servicio = {v for k, v in vars(idempotencia).items() if k.startswith("OPERACION_")}
    assert en_tabla == en_servicio


def test_el_usuario_es_el_de_auth_de_la_sesion_sin_fk_a_tenant_users_y_el_negocio_lleva_fk():
    sql = _sql()
    # La sesión trae el id de Auth, no el de la fila de staff: una FK a tenant_users(id) rechazaría toda alta.
    assert "references public.tenant_users" not in sql
    assert "tenant_id uuid not null references public.tenants (id) on delete cascade" in sql
    assert "toma uuid not null" in sql
    assert f"alter table {TABLA} enable row level security" in sql
    assert f"alter table {TABLA} force row level security" in sql
    politica = re.search(rf"create policy tenant_isolation on {TABLA} using \((.*?)\) with check \((.*?)\);", sql)
    assert politica and politica.group(1) == politica.group(2)
    assert "app.current_tenant_id" in politica.group(1)


def test_solo_el_panel_tiene_privilegios_y_del_update_solo_estado_respuesta_y_fecha():
    sql = _sql()
    assert f"revoke all on {TABLA} from public, anon, authenticated, service_role;" in sql
    assert f"grant select, insert, delete on {TABLA} to dashboard_service;" in sql
    assert f"grant update (estado_http, respuesta, created_at, toma) on {TABLA} to dashboard_service;" in sql
    assert len(re.findall(r"grant ", sql)) == 2


def test_la_purga_del_negocio_borra_sus_claves_fijando_el_contexto():
    sql = _sql()
    assert "create function public.borrar_claves_idempotencia_panel_de_tenant_purgado()" in sql
    assert "security definer set search_path = ''" in sql
    assert "perform set_config('app.current_tenant_id', new.id::text, true)" in sql
    assert "new.status in ('purging', 'purged') and old.status is distinct from new.status" in sql
    assert "revoke all on function public.borrar_claves_idempotencia_panel_de_tenant_purgado() from public" in sql
