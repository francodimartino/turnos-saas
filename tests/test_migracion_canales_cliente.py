"""Chequeos estáticos de la migración de canales del cliente.

- La anonimización y la purga borran los canales (el identificador de Telegram no puede sobrevivir al olvido).
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
MIGRACION_ANONIMIZAR = RAIZ / "supabase" / "migrations" / "20260103003500_anonimizar_canales_cliente.sql"


def test_anonimizar_y_purgar_borran_los_canales():
    sql = re.sub(r"\s+", " ", MIGRACION_ANONIMIZAR.read_text(encoding="utf-8").lower())
    assert "delete from public.canales_cliente cc where cc.end_customer_id = p_id and cc.tenant_id = v_tenant_id" in sql
    assert "delete from public.canales_cliente cc where cc.tenant_id = p_tenant_id" in sql
