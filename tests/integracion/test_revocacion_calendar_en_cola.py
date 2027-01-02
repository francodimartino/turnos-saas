# ruff: noqa: F811 - las fixtures importadas se redefinen a propósito como parámetros
"""Recorrido completo: se desconecta (o se borra al profesional) en el panel y el enviador revoca desde la cola.

Contra Postgres real: el panel (rol `dashboard_service`) no habla con Google; el enviador (rol `enviador`) decide al
atender el retiro si el permiso sigue en uso. Nada borra eventos.
"""

from urllib.parse import parse_qs

import httpx
import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.test_calendar_integracion import (  # noqa: E402, F401
    _app,
    _h,
    _PoolDeUnaConexion,
    _resultado,
    _retiros,
    _volver_de_google,
    dashboard,
    escenario,
)
from enviador_app.retiro_calendario import RetiradorCalendario  # noqa: E402


async def _atender_la_cola(conn, google):
    async with httpx.AsyncClient(transport=httpx.MockTransport(google._atender)) as cliente:
        retirador = RetiradorCalendario(_PoolDeUnaConexion(conn), google=google.config, cliente_http=cliente)
        while await retirador.atender_uno():
            pass


async def _conectar(app, google, escenario, quien, negocio, profesional):
    r = await _volver_de_google(app, google, escenario, quien, escenario[negocio], profesional)
    assert _resultado(r) == "ok", r.text


@pytest.mark.parametrize("ruta", ["/profesionales/{}/calendar", "/profesionales/{}"])
async def test_lo_que_el_panel_anota_el_enviador_lo_revoca_una_sola_vez(
    ruta, conectar_como, dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa2 = escenario["prof"]["pa2"]
    await _conectar(app, google, escenario, "owner", "a", pa2)

    r = await http(app).delete(ruta.format(pa2), headers=_h(escenario, "owner"))

    assert r.status_code in (200, 204), r.text
    assert google.revocaciones == []
    enviador = await conectar_como("enviador")
    await _atender_la_cola(enviador, google)
    await _atender_la_cola(enviador, google)
    assert [parse_qs(p.content.decode()) for p in google.revocaciones] == [{"token": [google.refresh_token]}]
    assert [(f["estado"], f["secret_id"]) for f in await _retiros(db_superuser, pa2)] == [("completo", None)]


async def test_si_volvio_a_conectar_antes_de_atenderlo_no_se_revoca(conectar_como, dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    await _conectar(app, google, escenario, "profesional", "a", pa1)
    await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional"))
    await _conectar(app, google, escenario, "profesional", "a", pa1)

    await _atender_la_cola(await conectar_como("enviador"), google)

    assert google.revocaciones == []
    assert [f["estado"] for f in await _retiros(db_superuser, pa1)] == ["completo"]


async def test_si_google_no_responde_al_ultimo_intento_queda_registrado_y_sin_credencial(
    conectar_como, dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa2 = escenario["prof"]["pa2"]
    await _conectar(app, google, escenario, "owner", "a", pa2)
    await http(app).delete(f"/profesionales/{pa2}/calendar", headers=_h(escenario, "owner"))
    google.estado = 500
    enviador = await conectar_como("enviador")
    await _atender_la_cola(enviador, google)
    assert [f["estado"] for f in await _retiros(db_superuser, pa2)] == ["pendiente"]

    await db_superuser.execute(
        "update public.calendar_retiros set intentos = 9, proximo_intento_at = now() where professional_id = $1", pa2
    )
    await _atender_la_cola(enviador, google)

    assert [(f["estado"], f["secret_id"]) for f in await _retiros(db_superuser, pa2)] == [("sin_revocar", None)]
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 "
            "and action = 'google_calendar_revocation_failed'",
            escenario["a"],
        )
        == 1
    )
