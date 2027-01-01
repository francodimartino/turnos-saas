"""Solicitudes de cambio de email con conexiones reales y simultáneas, con el rol del panel.

Lo que pgTAP no puede probar porque corre en una sola conexión: dos confirmaciones a la vez de la misma solicitud
(solo una la usa), dos pedidos a la vez de un mismo usuario (solo uno queda vigente) y el aislamiento entre dos negocios
con el rol real (no superusuario) y sin contexto de negocio.
"""

import asyncio
import secrets
import uuid

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

INSERTAR = (
    "insert into public.solicitudes_cambio_email (tenant_id, tenant_user_id, email_nuevo, token_hash, expira_at) "
    "values ($1, $2, $3, $4, now() + interval '1 hour')"
)


def _hash() -> str:
    return secrets.token_hex(32)


@pytest.fixture
async def dos_negocios(db_superuser):
    """Dos negocios con un usuario del panel cada uno."""
    sufijo = uuid.uuid4().hex[:8]
    a, b = uuid.uuid4(), uuid.uuid4()
    ua, ub = uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, 'A', $2), ($3, 'B', $4)",
        a,
        f"it-solcambio-a-{sufijo}",
        b,
        f"it-solcambio-b-{sufijo}",
    )
    await db_superuser.execute(
        "insert into public.tenant_users (id, tenant_id, is_owner, is_active) values ($1, $2, false, true), "
        "($3, $4, false, true)",
        ua,
        a,
        ub,
        b,
    )
    try:
        yield {"a": a, "b": b, "ua": ua, "ub": ub}
    finally:
        await db_superuser.execute(
            "delete from public.solicitudes_cambio_email where tenant_id = any($1::uuid[])", [a, b]
        )
        await db_superuser.execute("delete from public.tenant_users where tenant_id = any($1::uuid[])", [a, b])
        await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", [a, b])


async def _con_negocio(conn, tenant):
    """Abre una transacción con el contexto de negocio, como lo hace la capa de acceso a datos."""
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    return tx


async def test_dos_confirmaciones_a_la_vez_solo_una_usa_la_solicitud(
    conectar_como, db_superuser, dos_negocios, esperar_bloqueada
):
    token = _hash()
    await db_superuser.execute(INSERTAR, dos_negocios["a"], dos_negocios["ua"], "nuevo@a.test", token)
    c1 = await conectar_como("dashboard_service")
    c2 = await conectar_como("dashboard_service")
    marcar = "update public.solicitudes_cambio_email set usada_at = now() where token_hash = $1 and usada_at is null"

    tx1 = await _con_negocio(c1, dos_negocios["a"])
    tx2 = await _con_negocio(c2, dos_negocios["a"])
    try:
        primera = await c1.execute(marcar, token)
        segunda = asyncio.ensure_future(c2.execute(marcar, token))  # espera la fila que la primera tiene tomada
        await esperar_bloqueada(db_superuser, c2, segunda)
        await tx1.commit()
        resultado_segunda = await asyncio.wait_for(segunda, timeout=30)
        await tx2.commit()
    except BaseException:
        for conexion, tx in ((c1, tx1), (c2, tx2)):
            if conexion.is_in_transaction():
                await tx.rollback()
        raise
    assert primera == "UPDATE 1"
    assert resultado_segunda == "UPDATE 0"


async def test_dos_pedidos_a_la_vez_del_mismo_usuario_dejan_una_sola_vigente(
    conectar_como, db_superuser, dos_negocios, esperar_bloqueada
):
    c1 = await conectar_como("dashboard_service")
    c2 = await conectar_como("dashboard_service")
    tx1 = await _con_negocio(c1, dos_negocios["a"])
    tx2 = await _con_negocio(c2, dos_negocios["a"])
    try:
        await c1.execute(INSERTAR, dos_negocios["a"], dos_negocios["ua"], "uno@a.test", _hash())
        segunda = asyncio.ensure_future(
            c2.execute(INSERTAR, dos_negocios["a"], dos_negocios["ua"], "dos@a.test", _hash())
        )
        await esperar_bloqueada(db_superuser, c2, segunda)
        await tx1.commit()
        with pytest.raises(asyncpg.UniqueViolationError):
            await asyncio.wait_for(segunda, timeout=30)
        await tx2.rollback()
    except BaseException:
        for conexion, tx in ((c1, tx1), (c2, tx2)):
            if conexion.is_in_transaction():
                await tx.rollback()
        raise
    cantidad = await db_superuser.fetchval(
        "select count(*) from public.solicitudes_cambio_email where tenant_user_id = $1 and usada_at is null",
        dos_negocios["ua"],
    )
    assert cantidad == 1


async def test_un_negocio_no_lee_ni_modifica_lo_del_otro_y_sin_contexto_no_ve_nada(
    conectar_como, db_superuser, dos_negocios
):
    token_b = _hash()
    await db_superuser.execute(INSERTAR, dos_negocios["a"], dos_negocios["ua"], "uno@a.test", _hash())
    await db_superuser.execute(INSERTAR, dos_negocios["b"], dos_negocios["ub"], "uno@b.test", token_b)
    conn = await conectar_como("dashboard_service")

    tx = await _con_negocio(conn, dos_negocios["a"])
    try:
        propias = await conn.fetchval("select count(*) from public.solicitudes_cambio_email")
        ajenas = await conn.fetchval(
            "select count(*) from public.solicitudes_cambio_email where tenant_id = $1", dos_negocios["b"]
        )
        usada_ajena = await conn.execute(
            "update public.solicitudes_cambio_email set usada_at = now() where token_hash = $1", token_b
        )
        borrada_ajena = await conn.execute("delete from public.solicitudes_cambio_email where token_hash = $1", token_b)
    finally:
        await tx.rollback()
    assert (propias, ajenas) == (1, 0)
    assert (usada_ajena, borrada_ajena) == ("UPDATE 0", "DELETE 0")

    sin_contexto = await conn.fetchval("select count(*) from public.solicitudes_cambio_email")
    assert sin_contexto == 0
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.execute(INSERTAR, dos_negocios["a"], dos_negocios["ua"], "dos@a.test", _hash())

    tx = await _con_negocio(conn, dos_negocios["a"])
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(INSERTAR, dos_negocios["b"], dos_negocios["ub"], "dos@b.test", _hash())
    finally:
        await tx.rollback()

    intacta = await db_superuser.fetchval(
        "select count(*) from public.solicitudes_cambio_email where token_hash = $1 and usada_at is null", token_b
    )
    assert intacta == 1
