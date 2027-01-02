"""El turno pasa a otra persona mientras el panel habla con Google: el evento no queda en la agenda anterior."""

import uuid
from types import SimpleNamespace

import pytest
from platform_calendar import AccionSync, ErrorApiCalendar, ResultadoSync

from dashboard_backend import cierre_turnos, reasignacion
from dashboard_backend import turnos as t
from dashboard_backend.tests.soporte_turnos import (
    CalendarioSimulado,
    ConnTurnos,
    PoolTurnos,
    fabrica_de,
    fila_turno,
)

TENANT = uuid.uuid4()
OTRA = uuid.uuid4()


class PasaAOtra(CalendarioSimulado):
    def __init__(self, fila, falla=None, falla_al_retirar=None):
        super().__init__()
        self.fila, self.falla, self.falla_al_retirar = fila, falla, falla_al_retirar
        self.retirados = []

    async def sincronizar_evento(self, profesional_id, evento):
        anterior = self.fila["professional_id"]
        self.fila_en_la_base["professional_id"] = OTRA
        self.fila_en_la_base["google_calendar_event_id"] = None
        assert anterior != OTRA
        if self.falla:
            raise self.falla
        return ResultadoSync(AccionSync.ACTUALIZADO if evento.id_externo else AccionSync.CREADO, "evt-1")

    async def retirar_evento(self, profesional_id, id_externo):
        self.retirados.append((profesional_id, id_externo))
        if self.falla_al_retirar:
            raise self.falla_al_retirar
        return ResultadoSync(AccionSync.BORRADO, None)


async def _sincronizar(evento, **fallas):
    conn = ConnTurnos()
    fila = fila_turno(TENANT, status="confirmed", google_calendar_event_id=evento)
    conn.turnos[fila["id"]] = dict(fila)
    servicio = PasaAOtra(fila, **fallas)
    servicio.fila_en_la_base = conn.turnos[fila["id"]]
    cambio = cierre_turnos.CambioConfirmado(
        fila, "confirmed", fila["start_at"], fila["end_at"], sincronizar=True, plantilla=None
    )
    sesion = SimpleNamespace(tenant_id=TENANT, user_id=uuid.uuid4())
    await cierre_turnos.sincronizar_calendario(PoolTurnos(conn), sesion, fabrica_de(servicio), cambio)
    return conn, fila, servicio


@pytest.mark.parametrize("evento", ["evt-1", None])
async def test_no_se_guarda_en_el_turno_ajeno_y_se_retira_de_la_persona_anterior(evento):
    conn, fila, servicio = await _sincronizar(evento)
    assert conn.turnos[fila["id"]]["google_calendar_event_id"] is None
    assert servicio.retirados == [(fila["professional_id"], "evt-1")]
    assert "professional_id = $5" in t.SQL_GUARDAR_EVENTO


async def test_si_no_se_puede_retirar_queda_anotado_a_nombre_de_la_persona_anterior():
    conn, fila, _ = await _sincronizar("evt-1", falla_al_retirar=ErrorApiCalendar(503))
    [anotado] = [a for a in conn.auditoria if a[0] == "calendar_scrub_pending"]
    assert str(fila["professional_id"]) in anotado[3] and "evt-1" in anotado[3]


async def test_si_google_falla_y_ya_es_de_otra_persona_se_retira_lo_que_pudo_crearse():
    _, fila, servicio = await _sincronizar(None, falla=ErrorApiCalendar(503))
    assert servicio.retirados == [(fila["professional_id"], fila["id"].hex)]


@pytest.mark.parametrize(("guardado", "encolados"), [("evt-1", 1), (None, 0)])
async def test_el_retiro_del_traspaso_encola_si_el_turno_guarda_ese_mismo_id(guardado, encolados):
    conn = ConnTurnos()
    fila = fila_turno(TENANT, status="confirmed", google_calendar_event_id=guardado)
    conn.turnos[fila["id"]] = dict(fila)
    cambio = cierre_turnos.CambioConfirmado(
        fila, "confirmed", fila["start_at"], fila["end_at"], sincronizar=True, plantilla=None
    )
    pasado = reasignacion.Pasado(cambio, OTRA, ("evt-1",), uuid.uuid4(), fila["professional_id"], "encolado")
    sesion = SimpleNamespace(tenant_id=TENANT, user_id=uuid.uuid4())
    servicio = PasaAOtra(fila)
    await reasignacion._retirar_evento_anterior(PoolTurnos(conn), sesion, fabrica_de(servicio), pasado)
    assert sum("encolar_aviso_negocio" in sql for sql in conn.sentencias()) == encolados
