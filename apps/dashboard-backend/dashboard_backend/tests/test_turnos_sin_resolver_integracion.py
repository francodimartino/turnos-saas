"""Los turnos de quien ya no atiende contra Postgres real: los cuenta con la misma regla del traspaso, solo para quien
ve y gestiona turnos y solo del negocio de la sesión. Datos ficticios.
"""

import asyncio

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_turnos import app_con_pool  # noqa: E402
from dashboard_backend.tests.test_reasignacion_integracion import (  # noqa: E402, F401
    INICIO,
    _h,
    _PoolDeUnaConexion,
    _turno,
    dashboard,
    escenario,
    negocio,
)


async def _leer(app, datos, quien):
    lista = await http(app).get("/profesionales?incluir_inactivos=true", headers=_h(datos, quien))
    hoy = await http(app).get("/hoy", headers=_h(datos, quien))
    assert (lista.status_code, hoy.status_code) == (200, 200), (lista.text, hoy.text)
    cantidades = {p["id"]: p["turnos_sin_resolver"] for p in lista.json()}
    tareas = [t for t in hoy.json()["tareas"] if t["tipo"] == "sin_atencion"]
    return cantidades, tareas


async def test_los_ve_quien_puede_pasarlos_y_solo_los_de_su_negocio(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    juanita, pedro = negocio["profesional"], negocio["pedro"]
    await _turno(db_superuser, negocio, INICIO)
    await db_superuser.execute("update public.professionals set is_active = false where id = $1", juanita)
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))

    for quien in ("owner", "aprobador"):
        cantidades, (tarea,) = await _leer(app, escenario, quien)
        assert (cantidades[str(juanita)], cantidades[str(pedro)]) == (1, None)
        assert (tarea["cantidad"], [p["id"] for p in tarea["profesionales"]]) == (1, [str(juanita)])

    cantidades, tareas = await _leer(app, escenario, "lectura")
    assert set(cantidades.values()) == {None} and tareas == []
    cantidades, tareas = await _leer(app, escenario, "b_owner")
    assert str(juanita) not in cantidades and tareas == []

    await db_superuser.execute(
        "update public.bookings set status = 'cancelled' where tenant_id = $1", negocio["tenant"]
    )
    cantidades, tareas = await _leer(app, escenario, "owner")
    assert cantidades[str(juanita)] == 0 and tareas == []


async def test_una_baja_a_la_vez_que_la_aprobacion_no_deja_confirmar(
    dashboard,  # noqa: F811
    db_superuser,
    escenario,  # noqa: F811
    negocio,  # noqa: F811
):
    """La aprobación espera a la baja que está en curso y, cuando termina, ya no confirma."""
    turno = await _turno(db_superuser, negocio, INICIO, estado="pending")
    contar = "select count(*) from public.notification_outbox where tenant_id = $1"
    antes = await db_superuser.fetchval(contar, negocio["tenant"])
    app, _, _ = app_con_pool(_PoolDeUnaConexion(dashboard))
    transaccion = db_superuser.transaction()
    await transaccion.start()
    await db_superuser.execute(
        "update public.professionals set is_active = false where id = $1", negocio["profesional"]
    )
    pedido = asyncio.create_task(http(app).post(f"/turnos/{turno}/aprobar", headers=_h(escenario, "owner")))

    async def esperando_o_terminado():
        consulta = (
            "select exists(select 1 from pg_locks where not granted and pg_backend_pid() = any(pg_blocking_pids(pid)))"
        )
        while not pedido.done() and not await db_superuser.fetchval(consulta):  # noqa: ASYNC110 - avisa la base
            await asyncio.sleep(0.02)

    await asyncio.wait_for(esperando_o_terminado(), 60)
    esperaba = not pedido.done()
    await transaccion.commit()
    r = await pedido

    assert esperaba
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "turno_sin_quien_lo_atienda")
    estado = await db_superuser.fetchval("select status from public.bookings where id = $1", turno)
    assert (estado, await db_superuser.fetchval(contar, negocio["tenant"])) == ("pending", antes)
