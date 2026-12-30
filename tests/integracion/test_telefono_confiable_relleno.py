"""El relleno de `telefono_confiable` sobre las fichas que ya existían, ejecutado tal como está en la migración.

La base de prueba ya tiene la migración aplicada, así que el test, dentro de una transacción que siempre se deshace,
carga fichas sin marca con su constancia en `audit_log` y corre la sentencia tomada del archivo.
"""

import json
import re
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

MIGRACION = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "20260103005530_telefono_confiable.sql"

PANEL_TELEFONO = ("staff", "customer_created", ["name", "phone"])
PANEL_EDICION_TELEFONO = ("staff", "customer_updated", ["phone"])
PANEL_SOLO_NOMBRE = ("staff", "customer_updated", ["name"])
WEB_RESERVA = ("web", "web_ficha_completada", ["telefono"])
WEB_EDICION = ("web", "web_datos_editados", ["phone"])
WEB_SOLO_NOMBRE = ("web", "web_ficha_completada", ["nombre"])

# (constancias de la ficha, anonimizada, queda confiable)
CASOS = {
    "alta del panel": ([PANEL_TELEFONO], False, True),
    "edición del teléfono en el panel": ([PANEL_EDICION_TELEFONO], False, True),
    "panel, y la web escribió solo el nombre": ([PANEL_TELEFONO, WEB_SOLO_NOMBRE], False, True),
    "panel y teléfono escrito al reservar": ([PANEL_TELEFONO, WEB_RESERVA], False, False),
    "panel y teléfono editado en la web": ([PANEL_TELEFONO, WEB_EDICION], False, False),
    "solo la web": ([WEB_RESERVA], False, False),
    "sin auditoría": ([], False, False),
    "panel sin tocar el teléfono": ([PANEL_SOLO_NOMBRE], False, False),
    "ficha anonimizada": ([PANEL_TELEFONO], True, False),
}


def _relleno() -> str:
    """La sentencia tal cual está en la migración, no una copia escrita acá."""
    m = re.search(
        r"^update public\.end_customers ec\s+set telefono_confiable = true.*?;",
        MIGRACION.read_text(encoding="utf-8"),
        re.M | re.S,
    )
    assert m, "no se encontró el relleno de telefono_confiable en la migración"
    return m.group(0)


async def test_el_relleno_marca_solo_los_telefonos_que_cargo_el_panel_y_la_web_nunca_escribio(db_superuser):
    tx = db_superuser.transaction()
    await tx.start()
    try:
        tenant = uuid.uuid4()
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, 'Relleno', $2)",
            tenant,
            f"it-tel-{tenant.hex[:8]}",
        )
        fichas = {}
        for numero, (caso, (constancias, anonimizada, _)) in enumerate(CASOS.items()):
            ficha = uuid.uuid4()
            fichas[caso] = ficha
            await db_superuser.execute(
                "insert into public.end_customers (id, tenant_id, phone, deleted_at) "
                "values ($1, $2, $3, case when $4::boolean then now() end)",
                ficha,
                tenant,
                f"+54911000553{numero:02d}",
                anonimizada,
            )
            for actor, accion, campos in constancias:
                await db_superuser.execute(
                    "select public.audit_log_append($1, $2, $3, $4, 'end_customers', $3, $5::jsonb)",
                    tenant,
                    actor,
                    ficha,
                    accion,
                    json.dumps({"campos": campos}),
                )
        consulta = "select id, telefono_confiable from public.end_customers where tenant_id = $1"
        assert not any(f["telefono_confiable"] for f in await db_superuser.fetch(consulta, tenant))

        await db_superuser.execute(_relleno())

        marcas = {f["id"]: f["telefono_confiable"] for f in await db_superuser.fetch(consulta, tenant)}
        assert {caso: marcas[ficha] for caso, ficha in fichas.items()} == {
            caso: esperado for caso, (_, _, esperado) in CASOS.items()
        }
    finally:
        await tx.rollback()
