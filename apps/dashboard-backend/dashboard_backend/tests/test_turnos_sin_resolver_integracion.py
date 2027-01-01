"""Los turnos de quien ya no atiende contra Postgres real: los cuenta con la misma regla del traspaso, solo para quien
ve y gestiona turnos y solo del negocio de la sesión. Datos ficticios.
"""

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
