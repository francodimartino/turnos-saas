"""Tras una baja que borró los eventos, volver a conectar la misma cuenta y tocar un turno lo deja en el calendario.

De punta a punta con Postgres real: baja, retiro atendido, reactivación, reconexión y turnos movidos, cancelados y
nuevos (ARCHITECTURE.md §7.1). Conectar no carga lo ya agendado.
"""

import uuid
from datetime import timedelta

import pytest

from enviador_app.tests.test_cambio_de_cuenta_integracion import (
    CuentasDeGoogle,
    _conectar,
    _encolar,
    _ids_de_evento,
    _otro_turno,
    _pedidos_pendientes,
    _retirar,
    _sincronizar,
)
from enviador_app.tests.test_integracion import INICIO, negocios  # noqa: F401 - fixture

pytestmark = pytest.mark.integracion


@pytest.fixture
async def atendiendo(negocios, conectar_como, db_superuser):  # noqa: F811
    """Un profesional con cuenta del panel, Calendar conectado y tres turnos futuros ya en su calendario."""
    await db_superuser.execute("delete from public.calendar_retiros")  # el reclamo es de todos los negocios
    d = await negocios(bot=False)
    d["movido"] = await _otro_turno(db_superuser, d, 1)
    d["cancelado"] = await _otro_turno(db_superuser, d, 2)
    d["cuenta"], d["staff"] = uuid.uuid4(), uuid.uuid4()
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", d["cuenta"], f"v-{d['cuenta']}@ejemplo.test"
    )
    await db_superuser.execute(
        "insert into public.tenant_users (id, tenant_id, auth_user_id, aceptada_at) values ($1, $2, $3, now())",
        d["staff"],
        d["tenant"],
        d["cuenta"],
    )
    await db_superuser.execute(
        "update public.professionals set tenant_user_id = $2 where id = $1", d["prof"], d["staff"]
    )
    await _conectar(conectar_como, d, "anterior")
    for turno in (d["booking"], d["movido"], d["cancelado"]):
        await _encolar(db_superuser, d, turno)
    cuentas = CuentasDeGoogle()
    enviador = await conectar_como("enviador")
    await _sincronizar(enviador, cuentas)
    assert len(cuentas.anterior.eventos) == 3
    try:
        yield d, cuentas, enviador
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute(
                "delete from vault.secrets where id in "
                "(select secret_id from public.calendar_retiros where tenant_id = $1)",
                d["tenant"],
            )
            await db_superuser.execute("delete from public.calendar_retiros where tenant_id = $1", d["tenant"])
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("update public.professionals set tenant_user_id = null where id = $1", d["prof"])
            await db_superuser.execute("delete from public.tenant_users where id = $1", d["staff"])
            await db_superuser.execute("delete from auth.users where id = $1", d["cuenta"])


async def _baja_y_vuelta(db, enviador, cuentas, d, conectar_como):
    await db.execute("update public.tenant_users set is_active = false where id = $1", d["staff"])
    await _retirar(db, enviador, cuentas, d)
    assert cuentas.anterior.eventos == {}
    await db.execute("update public.tenant_users set is_active = true where id = $1", d["staff"])
    await _conectar(conectar_como, d, "anterior")


async def _mover(db, d, turno, dias):
    await db.execute(
        "update public.bookings set time_range = tstzrange($2::timestamptz, $2::timestamptz + interval '30 minutes') "
        "where id = $1",
        turno,
        INICIO + timedelta(days=dias),
    )
    await _encolar(db, d, turno)


async def test_tras_una_baja_mover_cancelar_y_reservar_deja_cada_evento_una_sola_vez(
    atendiendo, conectar_como, db_superuser
):
    d, cuentas, enviador = atendiendo
    await _baja_y_vuelta(db_superuser, enviador, cuentas, d, conectar_como)
    assert await _pedidos_pendientes(db_superuser, d) == 0  # reconectar no carga lo ya agendado
    await _sincronizar(enviador, cuentas)
    assert cuentas.anterior.eventos == {}

    await _mover(db_superuser, d, d["movido"], 10)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["cancelado"])
    await _encolar(db_superuser, d, d["cancelado"])
    nuevo = await _otro_turno(db_superuser, d, 3)
    await _encolar(db_superuser, d, nuevo)
    await _sincronizar(enviador, cuentas)
    ids = await _ids_de_evento(db_superuser, d, d["movido"], nuevo)
    assert sorted(cuentas.anterior.eventos) == sorted(ids) and len(set(ids)) == 2
    assert cuentas.anterior.eventos[ids[0]]["start"]["dateTime"].startswith("2031-03-11")
    assert await _pedidos_pendientes(db_superuser, d) == 0

    # moverlo otra vez reescribe el mismo, y cancelarlo lo saca
    await _mover(db_superuser, d, d["movido"], 11)
    await _sincronizar(enviador, cuentas)
    assert sorted(cuentas.anterior.eventos) == sorted(ids)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["movido"])
    await _encolar(db_superuser, d, d["movido"])
    await _sincronizar(enviador, cuentas)
    assert list(cuentas.anterior.eventos) == [ids[1]]
    assert await _pedidos_pendientes(db_superuser, d) == 0


async def test_un_retiro_todavia_pendiente_no_borra_lo_creado_despues_de_reconectar(
    atendiendo, conectar_como, db_superuser
):
    d, cuentas, enviador = atendiendo
    await db_superuser.execute("update public.tenant_users set is_active = false where id = $1", d["staff"])
    await db_superuser.execute("update public.tenant_users set is_active = true where id = $1", d["staff"])
    await _conectar(conectar_como, d, "anterior")
    await _mover(db_superuser, d, d["movido"], 10)
    await _sincronizar(enviador, cuentas)
    nuevo = (await _ids_de_evento(db_superuser, d, d["movido"]))[0]
    await _retirar(db_superuser, enviador, cuentas, d)
    await _sincronizar(enviador, cuentas)
    assert list(cuentas.anterior.eventos) == [nuevo]


async def test_lo_que_el_retiro_no_pudo_borrar_lo_alcanza_anonimizar_al_volver_la_cuenta(
    atendiendo, conectar_como, db_superuser
):
    d, cuentas, enviador = atendiendo
    viejos = await _ids_de_evento(db_superuser, d)
    await db_superuser.execute("update public.tenant_users set is_active = false where id = $1", d["staff"])
    await db_superuser.execute("update public.calendar_retiros set vence_at = now() where tenant_id = $1", d["tenant"])
    cuentas.anterior.errores = [503] * 20
    await _retirar(db_superuser, enviador, cuentas, d)
    cuentas.anterior.errores = []
    assert len(cuentas.anterior.eventos) == 3
    await db_superuser.execute("update public.tenant_users set is_active = true where id = $1", d["staff"])
    await _conectar(conectar_como, d, "anterior")
    integracion = await db_superuser.fetchval(
        "select id from public.tenant_integrations where tenant_id = $1", d["tenant"]
    )
    async with db_superuser.transaction():
        await db_superuser.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
        filas = await db_superuser.fetch(
            "select * from public.calendar_scrub_targets_core($1, $2, 'staff')", d["tenant"], d["cliente"]
        )
    assert {(integracion, viejo) for viejo in viejos} <= {tuple(f) for f in filas}
