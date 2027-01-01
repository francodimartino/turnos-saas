"""Chequeos estáticos (sin base de datos) de la migración que exige ver turnos para recibir los avisos del negocio.

- Los avisos al negocio llevan datos del turno: además del owner, solo los recibe quien aprueba y ve turnos, tenga o no
  una fila propia de configuración.
- Ningún negocio queda sin destinatarios: donde quedaría en cero, sus owners vuelven al default.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
MIGRACION = MIGRACIONES / "20260103005630_avisos_negocio_exigen_ver_turnos.sql"
FUNCIONES = ["avisos_negocio_destinatarios_email", "outbox_destinatarios"]


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x.split("--", 1)[0] for x in ruta.read_text(encoding="utf-8").splitlines()]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def _cuerpo(sql: str, funcion: str) -> str:
    inicio = sql.index(f"create or replace function public.{funcion}(")
    abre = sql.index("$$", inicio)
    return sql[inicio : sql.index("$$", abre + 2)]


def _permiso(clave: str) -> str:
    return (
        "exists ( select 1 from public.tenant_user_permissions p "
        f"where p.tenant_user_id = tu.id and p.permission_key = '{clave}')"
    )


REGLA = f"and (tu.is_owner or ( {_permiso('approve_bookings')} and {_permiso('view_bookings')}))"


def test_lleva_el_numero_reservado_y_nadie_mas_lo_usa():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob("20260103005630_*.sql"))) == 1


def test_solo_redefine_las_dos_funciones_de_destinatarios():
    sql = _sql()
    for prohibido in ("drop ", "truncate", "alter table", "update public.", "insert into", "grant "):
        assert prohibido not in sql
    assert re.findall(r"create or replace function public\.(\w+)", sql) == FUNCIONES


def test_las_dos_funciones_exigen_los_dos_permisos_salvo_al_owner():
    for funcion in FUNCIONES:
        cuerpo = _cuerpo(_sql(), funcion)
        assert REGLA in cuerpo, funcion
        # La fila propia apaga o deja, nunca suma a quien no cumple la regla.
        assert "and coalesce(c.recibe_avisos and c.canal_email, true)" in cuerpo, funcion
        assert "security definer" in cuerpo and "set search_path = ''" in cuerpo, funcion
        assert "tu.is_active" in cuerpo and "tu.aceptada_at is not null" in cuerpo, funcion


def test_los_destinatarios_del_outbox_solo_cambian_en_la_regla_del_negocio():
    anterior = _cuerpo(_sql(MIGRACIONES / "20260103005480_pertenencia_pendiente_sin_efectos.sql"), FUNCIONES[1])
    nuevo = _cuerpo(_sql(), FUNCIONES[1])
    inicio_anterior = anterior.index("and case when c.tenant_user_id is null")
    fin_anterior = anterior.index(" end", anterior.index("else c.recibe_avisos")) + len(" end")
    condicion = f"{REGLA} and coalesce(c.recibe_avisos and c.canal_email, true)"
    assert nuevo == anterior[:inicio_anterior] + condicion + anterior[fin_anterior:]


def test_ningun_negocio_queda_sin_destinatarios():
    sql = _sql()
    reparacion = sql[sql.index("delete from public.avisos_negocio_config") :].split(";", 1)[0]
    assert "tu.is_owner and tu.is_active and tu.aceptada_at is not null" in reparacion
    assert "public.avisos_negocio_destinatarios_email(c.tenant_id) < 1" in reparacion
    assert sql.count("delete from") == 1
    # Repara con la regla nueva ya definida.
    assert sql.index("delete from public.avisos_negocio_config") > sql.index("function public.outbox_destinatarios(")
