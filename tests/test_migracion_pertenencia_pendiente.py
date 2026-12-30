"""Chequeos estáticos (sin base de datos) de la migración que deja sin efectos a las pertenencias sin aceptar.

- Lleva el número fijo indicado y es aditiva: solo redefine funciones, sin tocar datos, columnas ni tablas.
- Las cuatro funciones conservan su forma y piden `aceptada_at` para contar a una persona.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NOMBRE = "20260103005480_pertenencia_pendiente_sin_efectos.sql"
MIGRACION = MIGRACIONES / NOMBRE


def _sql(ruta: Path = MIGRACION) -> str:
    lineas = [x.split("--", 1)[0] for x in ruta.read_text(encoding="utf-8").splitlines()]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def _cuerpo(funcion: str) -> str:
    sql = _sql()
    inicio = sql.index(f"create or replace function public.{funcion}(")
    abre = sql.index("$$", inicio)
    return sql[inicio : sql.index("$$", abre + 2)]


def test_lleva_el_numero_indicado_y_nadie_mas_lo_usa():
    assert MIGRACION.exists()
    assert len(list(MIGRACIONES.glob("20260103005480_*.sql"))) == 1


def test_solo_redefine_funciones():
    sql = _sql()
    for prohibido in ("drop ", "truncate", "delete from", "alter table", "update public.", "insert into", "grant "):
        assert prohibido not in sql
    assert re.findall(r"create or replace function public\.(\w+)", sql) == [
        "tenant_users_proteger_ultimo_owner",
        "avisos_negocio_destinatarios_email",
        "avisos_negocio_verificar_tenant",
        "outbox_destinatarios",
    ]


def test_el_ultimo_owner_no_cuenta_pertenencias_sin_aceptar():
    cuerpo = _cuerpo("tenant_users_proteger_ultimo_owner")
    assert "old.is_owner and old.is_active and old.aceptada_at is not null" in cuerpo
    assert "tu.is_owner and tu.is_active and tu.aceptada_at is not null" in cuerpo
    assert "set search_path = ''" in cuerpo


def test_los_avisos_no_cuentan_pertenencias_sin_aceptar():
    for funcion in ("avisos_negocio_destinatarios_email", "avisos_negocio_verificar_tenant", "outbox_destinatarios"):
        cuerpo = _cuerpo(funcion)
        assert "tu.aceptada_at is not null" in cuerpo, funcion
        assert "security definer" in cuerpo and "set search_path = ''" in cuerpo, funcion


def test_destinatarios_del_outbox_es_la_version_anterior_mas_la_aceptacion():
    anterior = _sql(MIGRACIONES / "20260103004930_origen_del_aviso.sql")
    inicio = anterior.index("create or replace function public.outbox_destinatarios(")
    abre = anterior.index("$$", inicio)
    original = anterior[inicio : anterior.index("$$", abre + 2)]
    assert _cuerpo("outbox_destinatarios").replace(" and tu.aceptada_at is not null", "") == original


def test_los_datos_existentes_ya_tienen_aceptacion():
    """La migración que creó la columna la completó en todas las filas que había: nadie pierde avisos ni el owner."""
    sql = _sql(MIGRACIONES / "20260103005400_multi_negocio_tenant_users.sql")
    assert "update public.tenant_users set aceptada_at = created_at where aceptada_at is null" in sql
