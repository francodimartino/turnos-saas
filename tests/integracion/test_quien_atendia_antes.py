"""Quién atendía antes un turno que se pasó, contra Postgres real con los roles `dashboard_service` y `web_reservas`:
lo escribe el traspaso y lo leen Mis turnos y el enlace privado.
"""

from datetime import datetime, timedelta

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from turnos_dominio.reasignar import SQL_PASAR  # noqa: E402
from turnos_negocio import ZONA_HORARIA  # noqa: E402
from web_backend import reservas  # noqa: E402

from tests.integracion import test_enlace_turno_web as _enlace  # noqa: E402

escenario = _enlace.escenario
panel = _enlace.panel
servicio = _enlace.servicio


async def _persona(db, escenario, nombre):
    ident = await db.fetchval(
        "insert into public.professionals (tenant_id, name) values ($1, $2) returning id", escenario["a"], nombre
    )
    await db.execute(
        "insert into public.professional_services (tenant_id, professional_id, service_id, confirmation_mode) "
        "values ($1, $2, $3, 'auto')",
        escenario["a"],
        ident,
        escenario["servicio_a"],
    )
    return ident


async def _atiende(db, profesional, atiende):
    await db.execute("update public.professionals set is_active = $2 where id = $1", profesional, atiende)


async def _pasar(panel, escenario, destino):
    async with _enlace._en_negocio(panel, escenario["a"]):
        assert await panel.fetchrow(SQL_PASAR, escenario["a"], escenario["turno"], destino) is not None


async def _anterior(db, escenario):
    return await db.fetchval("select professional_anterior_id from public.bookings where id = $1", escenario["turno"])


async def test_el_traspaso_guarda_a_quien_falta_y_lo_olvida_si_el_turno_vuelve(panel, escenario, db_superuser):
    ana = escenario["profesional_a"]
    beto = await _persona(db_superuser, escenario, "Beto")
    caro = await _persona(db_superuser, escenario, "Caro")
    await _atiende(db_superuser, ana, False)

    await _pasar(panel, escenario, beto)
    assert await _anterior(db_superuser, escenario) == ana
    await _pasar(panel, escenario, caro)  # Beto sigue atendiendo: quien falta sigue siendo Ana
    assert await _anterior(db_superuser, escenario) == ana
    await _atiende(db_superuser, caro, False)
    await _pasar(panel, escenario, beto)  # ahora la que deja de atender es Caro
    assert await _anterior(db_superuser, escenario) == caro
    await _atiende(db_superuser, caro, True)
    await _pasar(panel, escenario, caro)
    assert await _anterior(db_superuser, escenario) is None


async def test_mis_turnos_y_el_enlace_lo_informan_solo_a_su_duenio_y_hasta_que_pasa(
    conectar_como, servicio, escenario, panel, db_superuser
):
    ana = escenario["profesional_a"]
    beto = await _persona(db_superuser, escenario, "Beto")
    web = await conectar_como("web_reservas")
    ahora = datetime.now(ZONA_HORARIA)

    async def mios(tenant, ficha, cuando=ahora):
        async with _enlace._en_negocio(web, tenant):
            return [
                (t.atendia_antes, t.profesional_atiende) for t in await reservas.mis_turnos(web, tenant, ficha, cuando)
            ]

    await _atiende(db_superuser, ana, False)
    assert await mios(escenario["a"], escenario["ficha"]) == [(None, False)]  # antes de pasarlo nada cambia

    await _pasar(panel, escenario, beto)
    assert await mios(escenario["a"], escenario["ficha"]) == [("Ana", True)]
    assert await mios(escenario["a"], escenario["otra_ficha"]) == []
    assert await mios(escenario["b"], escenario["ficha"]) == []
    # durante el turno ya no se informa
    durante = escenario["inicio"] + timedelta(minutes=5)
    assert await mios(escenario["a"], escenario["ficha"], durante) == [(None, True)]

    token = await _enlace._emitir(panel, escenario)
    r = await _enlace._pedir(servicio, escenario, token)
    assert r.status_code == 200, r.text
    assert (r.json()["atendia_antes"], r.json()["profesional_atiende"]) == ("Ana", True)

    await _atiende(db_superuser, ana, True)  # volvió a atender: ya no hay que decir que no atiende
    assert await mios(escenario["a"], escenario["ficha"]) == [(None, True)]
