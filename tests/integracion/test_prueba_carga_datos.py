"""El SQL de la prueba de carga (`scripts/prueba_carga_datos.py`) contra el esquema real.

Todo corre dentro de una transacción que se revierte: no deja filas ni cambios de esquema.
"""

import importlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import asyncpg
import httpx
import pytest

pytestmark = pytest.mark.integracion

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

SQL_TURNO = (
    "insert into public.bookings (tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
    "values ($1, $2, $3, $4, tstzrange($5, $6), 'confirmed')"
)


@pytest.fixture
def datos(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("prueba_carga_datos")


@pytest.fixture
async def base(db_superuser):
    transaccion = db_superuser.transaction()
    await transaccion.start()
    try:
        yield db_superuser
    finally:
        await transaccion.rollback()


async def _sembrar(datos, conn):
    async def auth(request: httpx.Request) -> httpx.Response:
        # En lugar del Auth local (no siempre está levantado): la cuenta se crea directo en su tabla.
        cuenta = uuid.uuid4()
        await conn.execute(
            "insert into auth.users (id, email) values ($1, $2)", cuenta, json.loads(request.content)["email"]
        )
        return httpx.Response(200, json={"id": str(cuenta)})

    async with httpx.AsyncClient(base_url="http://127.0.0.1:1", transport=httpx.MockTransport(auth)) as http:
        return await datos._sembrar_negocio(conn, http, secrets.token_hex(3), 1, 2, "2030-01-01")


async def test_siembra_un_negocio_completo(datos, base):
    negocio = await _sembrar(datos, base)
    tenant = negocio.tenant_id
    assert await base.fetchval("select count(*) from public.sesiones_web where tenant_id = $1", tenant) == 2
    assert await base.fetchval("select count(*) from public.end_customers where tenant_id = $1", tenant) == 2
    assert await base.fetchval("select count(*) from public.availability_rules where tenant_id = $1", tenant) == 7
    assert await base.fetchval("select count(*) from public.professional_services where tenant_id = $1", tenant) == 1
    permisos = await base.fetch(
        "select permission_key from public.tenant_user_permissions where tenant_id = $1", tenant
    )
    assert {p["permission_key"] for p in permisos} == set(datos.PERMISOS_DEL_EQUIPO)


async def test_sin_el_negocio_de_demo_la_traba_se_niega(datos, base):
    if await base.fetchval(datos.SQL_HAY_DEMO, datos.local_demo.SLUG) is not None:
        pytest.skip("esta base tiene el negocio de demo")
    with pytest.raises(datos.ErrorCarga):
        await datos.exigir_base_de_demo(base)


async def test_cuenta_los_turnos_superpuestos(datos, base):
    negocio = await _sembrar(datos, base)
    inicio = datetime.now(timezone.utc) + timedelta(days=2)  # noqa: UP017 - también corre con Python 3.10

    async def turno(ficha: int, desde: datetime) -> None:
        await base.execute(
            SQL_TURNO,
            negocio.tenant_id,
            uuid.UUID(negocio.fichas[ficha]),
            uuid.UUID(negocio.servicio_id),
            uuid.UUID(negocio.profesional_id),
            desde,
            desde + timedelta(minutes=30),
        )

    async def superpuestos() -> int:
        return await base.fetchval(datos.SQL_SUPERPUESTOS, [negocio.tenant_id])

    await turno(0, inicio)
    await turno(1, inicio + timedelta(minutes=30))  # contiguos
    assert await superpuestos() == 0

    # La base impide la superposición: el comando nunca debería contar ninguna.
    with pytest.raises(asyncpg.ExclusionViolationError):
        async with base.transaction():
            await turno(1, inicio)

    # Sin esa restricción (se repone al revertir la transacción), la consulta tiene que verla.
    await base.execute("alter table public.bookings drop constraint bookings_sin_doble_booking")
    await turno(1, inicio)
    assert await superpuestos() == 1
