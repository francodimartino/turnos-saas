# ruff: noqa: F811 - las fixtures importadas se redefinen a propósito como parámetros
"""Recorrido completo: se pasa un turno con Google caído y la limpieza diaria borra el evento del calendario anterior.

Contra Postgres real: el panel (rol `dashboard_service`) anota la limpieza en la transacción del traspaso y no logra
borrar; el job de purga (rol `purge_job`) la toma y borra en la conexión de la persona anterior.
"""

import json

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import http  # noqa: E402
from dashboard_backend.tests.soporte_turnos import CalendarioSimulado, app_con_pool  # noqa: E402
from dashboard_backend.tests.test_reasignacion_integracion import (  # noqa: E402, F401
    INICIO,
    _h,
    _pedido,
    _PoolDeUnaConexion,
    _ruta,
    _turno,
    dashboard,
    escenario,
    negocio,
)
from jobs_purga.reintento_calendar import ConfigReintento, reintentar_limpiezas  # noqa: E402
from turnos_negocio.calendario import TEXTO_EVENTO_ANONIMIZADO  # noqa: E402


class Reportador:
    def capturar_mensaje(self, mensaje, **contexto): ...

    def capturar_excepcion(self, exc, **contexto): ...


class Google:
    def __init__(self):
        self.borrados, self.anonimizados = [], []

    async def borrar_evento(self, integracion, evento):
        self.borrados.append((integracion, evento))

    async def anonimizar_eventos(self, pares, texto):
        self.anonimizados += pares
        return []


async def test_si_el_retiro_falla_la_limpieza_diaria_borra_el_evento_del_calendario_anterior(
    conectar_como,
    dashboard,
    db_superuser,
    escenario,
    negocio,
):
    tenant, anterior = negocio["tenant"], negocio["profesional"]
    secreto = await db_superuser.fetchval(
        "select vault.create_secret($1, $2)", json.dumps({"refresh_token": "r"}), f"it-limpieza-{tenant}"
    )
    negocio["secretos"].append(secreto)
    integracion = await db_superuser.fetchval(
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id) "
        "values ($1, 'google_calendar', $2, $3) returning id",
        tenant,
        anterior,
        secreto,
    )
    turno = await _turno(db_superuser, negocio, INICIO)
    evento = f"ev{turno.hex}"
    await db_superuser.execute("update public.bookings set google_calendar_event_id = $2 where id = $1", turno, evento)
    app, _, _ = app_con_pool(
        _PoolDeUnaConexion(dashboard), calendario=CalendarioSimulado(error=RuntimeError("google caído"))
    )

    r = await http(app).post(_ruta(anterior), headers=_h(escenario, "owner"), json=_pedido((turno, negocio["pedro"])))

    assert r.json()["pasados"][0]["calendario_anterior"] == "error", r.text
    google = Google()
    purga = _PoolDeUnaConexion(await conectar_como("purge_job"))
    await reintentar_limpiezas(
        purga, lambda base: google, Reportador(), ConfigReintento(), texto_neutro=TEXTO_EVENTO_ANONIMIZADO
    )

    assert (integracion, evento) in google.borrados
    assert (integracion, evento) not in google.anonimizados
    assert not await db_superuser.fetch("select 1 from public.calendar_scrubs_pending_core($1, $2)", tenant, evento)
