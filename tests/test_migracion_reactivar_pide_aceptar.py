"""La migración que exige aceptar de nuevo al reactivar. El comportamiento se prueba en pgTAP (84)."""

from pathlib import Path

RUTA = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "20260103005620_reactivar_pide_aceptar.sql"


def _sql() -> str:
    return " ".join(RUTA.read_text(encoding="utf-8").split()).lower()


def test_reactivar_vuelve_la_pertenencia_a_pendiente_desde_la_base():
    sql = _sql()
    assert "before update of is_active on public.tenant_users" in sql
    assert "when (not old.is_active and new.is_active)" in sql
    assert "new.aceptada_at := null" in sql
    # antes que el de identidad (orden alfabético): así no ve una aceptación que no va a quedar
    assert "create trigger tenant_users_aceptacion_al_reactivar" in sql


def test_un_envio_manual_lo_confirma_solo_quien_acepto():
    assert "tu.is_active and tu.aceptada_at is not null" in _sql()


def test_no_es_destructiva():
    sql = "\n".join(x for x in RUTA.read_text(encoding="utf-8").lower().splitlines() if not x.startswith("--"))
    for prohibido in ("drop ", "truncate", "delete from", "update public."):
        assert prohibido not in sql, prohibido
