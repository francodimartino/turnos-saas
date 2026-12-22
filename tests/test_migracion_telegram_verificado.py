"""Chequeos estáticos (sin base de datos) de la migración que impone en la base que un canal de Telegram solo existe
verificado.

- Número fijo, único y posterior a las migraciones que ya estaban mergeadas.
- La regla es una restricción CHECK de la propia tabla: vale para todo rol, función y vía de escritura.
- No borra ni modifica datos: si hubiera filas de Telegram sin verificar, se detiene con un error explícito.
- No agrega ni redefine funciones (no toca la lista de funciones con SECURITY DEFINER).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACIONES = RAIZ / "supabase" / "migrations"
NUMERO = "20260103004850"
MIGRACION = next(MIGRACIONES.glob(f"{NUMERO}_*.sql"), MIGRACIONES / f"{NUMERO}_no_existe.sql")


def _sql() -> str:
    lineas = [x for x in MIGRACION.read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("--")]
    return re.sub(r"\s+", " ", " ".join(lineas)).strip().lower()


def test_lleva_el_numero_fijo_y_es_posterior_a_las_ya_mergeadas():
    assert MIGRACION.exists()
    numeros = [m.name.split("_")[0] for m in MIGRACIONES.glob("*.sql")]
    assert numeros.count(NUMERO) == 1
    for anterior in ("20260103004800", "20260103004810", "20260103004820", "20260103004830"):
        assert anterior in numeros and anterior < NUMERO
    assert "20260103004670" not in numeros


def test_agrega_un_check_sobre_canales_cliente_para_telegram():
    sql = _sql()
    assert re.search(
        r"alter table public\.canales_cliente add constraint canales_cliente_telegram_verificado "
        r"check \(canal <> 'telegram' or verificado_at is not null\)",
        sql,
    )


def test_no_borra_ni_modifica_datos_y_corta_si_hay_filas_sin_verificar():
    sql = _sql()
    for prohibido in ("delete ", "truncate", "drop table", "drop column", "update ", "insert "):
        assert prohibido not in sql, prohibido
    assert re.search(r"cc\.canal = 'telegram' and cc\.verificado_at is null", sql)
    assert "raise exception" in sql


def test_no_agrega_ni_redefine_funciones():
    assert "create function" not in _sql() and "create or replace function" not in _sql()
