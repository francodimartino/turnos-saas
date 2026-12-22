"""El inventario versionado de privilegios por rol coincide con la base real (Supabase local con las migraciones).

Si falla, un privilegio cambió: revisá el diff (es la lista de lo que ganó o perdió cada rol) y, si el cambio es
intencional, regenerá el archivo con `python scripts/inventario_privilegios.py` y commitealo junto con la migración.
"""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.integracion

RAIZ = Path(__file__).resolve().parent.parent.parent
ARCHIVO = RAIZ / "supabase" / "inventario_privilegios.txt"


def _cargar_generador():
    spec = importlib.util.spec_from_file_location(
        "inventario_privilegios", RAIZ / "scripts" / "inventario_privilegios.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


async def test_el_inventario_versionado_coincide_con_la_base(db_superuser):
    gen = _cargar_generador()
    actual = await gen.generar(db_superuser)
    versionado = ARCHIVO.read_text(encoding="utf-8")
    diferencias = gen.comparar(versionado, actual)
    assert not diferencias, (
        "El inventario de privilegios versionado difiere de la base. Diferencias (- versionado, + base):\n"
        f"{diferencias}\n"
        "Contenido completo generado:\n----- INICIO -----\n"
        f"{actual}----- FIN -----"
    )


async def test_un_privilegio_nuevo_cambia_el_inventario(db_superuser):
    gen = _cargar_generador()
    antes = await gen.generar(db_superuser)
    tx = db_superuser.transaction()
    await tx.start()
    try:
        await db_superuser.execute("grant select on public.tenants to scheduler_job")
        despues = await gen.generar(db_superuser)
    finally:
        await tx.rollback()
    assert "scheduler_job | tabla | public.tenants | SELECT" in gen.comparar(antes, despues)
    assert await gen.generar(db_superuser) == antes


async def test_un_privilegio_heredado_de_un_rol_entra_al_inventario(db_superuser):
    gen = _cargar_generador()
    antes = await gen.generar(db_superuser)
    tx = db_superuser.transaction()
    await tx.start()
    try:
        await db_superuser.execute("create table public.zz_inventario (id integer)")
        await db_superuser.execute("create role zz_inventario_padre nologin")
        await db_superuser.execute("grant select on public.zz_inventario to zz_inventario_padre")
        await db_superuser.execute("grant zz_inventario_padre to enviador with inherit true")
        despues = await gen.generar(db_superuser)
    finally:
        await tx.rollback()
    diferencias = gen.comparar(antes, despues)
    assert "+enviador | miembro_de | zz_inventario_padre |" in diferencias
    assert "+enviador | tabla | public.zz_inventario | SELECT" in diferencias
