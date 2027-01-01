"""Sincronización con Google Calendar después de reservar: nunca hace fallar la reserva (§7.1).

Conexión, pool y servicio de calendario simulados; la prueba contra Postgres real va en
`test_reserva_integracion.py`.
"""

import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from platform_calendar import (
    AccionSync,
    ErrorApiCalendar,
    ErrorConfiguracionCalendar,
    ResultadoSync,
)
from platform_tenancy.testing import TransaccionPorExecute

from turnos_bot.despachador import Recursos
from turnos_bot.reserva import calendario

UTC = timezone.utc  # noqa: UP017
TENANT = uuid.uuid4()
BOOKING = uuid.uuid4()
PROFESIONAL = uuid.uuid4()
OTRA = uuid.uuid4()
INTEGRACION = uuid.uuid4()
INICIO = datetime(2026, 10, 6, 14, 0, tzinfo=UTC)


class ConnFalsa(TransaccionPorExecute):
    def __init__(self, fila) -> None:
        self.fila = fila
        self.ejecutados: list[tuple] = []
        self.persona = PROFESIONAL  # quién atiende el turno cuando se vuelve a mirar
        self.anotados: list[tuple] = []
        self.filas_afectadas = 1
        self.guardado = None  # el id que el turno tiene al volver a mirarlo
        self.encolados: list[tuple] = []

    async def fetchrow(self, sql, *args):
        return self.fila

    async def execute(self, sql, *args):
        self.ejecutados.append((" ".join(sql.split()), args))
        return f"UPDATE {self.filas_afectadas}"

    async def fetchval(self, sql, *args):
        if "find_integration" in sql:
            return INTEGRACION
        if "write_audit_log" in sql:
            self.anotados.append(args)
            return uuid.uuid4()
        if "encolar_aviso_negocio" in sql:
            self.encolados.append(args)
            return uuid.uuid4()
        if "select google_calendar_event_id" in sql:
            return self.guardado
        return self.persona


def fila(status="confirmed", evento=None):
    return {
        "id": BOOKING,
        "status": status,
        "professional_id": PROFESIONAL,
        "google_calendar_event_id": evento,
        "calendar_id_traspaso": None,
        "inicio": INICIO,
        "fin": INICIO + timedelta(minutes=30),
        "servicio": "Corte",
        "cliente": "Ana Prueba",
        "telefono": "+5491100000000",
    }


class CalendarioFalso:
    def __init__(self, resultado=None, error=None) -> None:
        self.resultado, self.error = resultado, error
        self.pedidos: list = []

    async def sincronizar_evento(self, profesional_id, evento):
        self.pedidos.append((profesional_id, evento))
        if self.error:
            raise self.error
        return self.resultado


@pytest.fixture
def montar(monkeypatch):
    def _montar(conn: ConnFalsa):
        @asynccontextmanager
        async def tenant_tx(pool, tenant_id):
            # como `tenant_tx`: si sale una excepción, lo escrito adentro se descarta
            antes = len(conn.anotados), len(conn.ejecutados)
            try:
                yield conn
            except BaseException:
                del conn.anotados[antes[0] :], conn.ejecutados[antes[1] :]
                raise

        monkeypatch.setattr(calendario, "tenant_tx", tenant_tx)

    return _montar


def recursos(fabrica) -> Recursos:
    return Recursos(
        pool=object(),
        cliente_http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
        fabrica_calendario=fabrica,
    )


async def test_crea_el_evento_y_guarda_el_id_en_el_booking(montar):
    conn = ConnFalsa(fila())
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-123"))
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    ((profesional, evento),) = servicio.pedidos
    assert profesional == PROFESIONAL
    assert (evento.titulo, evento.descripcion) == ("Corte — Ana Prueba", "Servicio: Corte\nCliente: Ana Prueba")
    assert (evento.inicio, evento.fin, evento.id_externo) == (INICIO, INICIO + timedelta(minutes=30), None)
    assert "+5491100000000" not in repr(evento)
    ((sql, args),) = conn.ejecutados
    assert "update public.bookings set google_calendar_event_id" in sql
    assert args == (BOOKING, TENANT, "evt-123", PROFESIONAL)


@pytest.mark.parametrize("accion", [AccionSync.SIN_CONEXION, AccionSync.IGNORADO])
async def test_si_el_profesional_no_tiene_integracion_no_toca_la_reserva(montar, accion):
    conn = ConnFalsa(fila())
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(accion, None))
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    assert conn.ejecutados == []


async def test_un_booking_que_ya_no_esta_confirmed_nunca_va_al_calendario(montar):
    conn = ConnFalsa(fila(status="pending"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-x"))
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    assert servicio.pedidos == [] and conn.ejecutados == []


async def test_un_booking_que_ya_tiene_evento_no_se_duplica(montar):
    conn = ConnFalsa(fila(evento="evt-previo"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-nuevo"))
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    assert servicio.pedidos == []


async def test_calendar_no_configurado_no_falla(montar, caplog):
    conn = ConnFalsa(fila())
    montar(conn)

    def fabrica(c, h):
        raise ErrorConfiguracionCalendar("faltan variables")

    with caplog.at_level(logging.WARNING):
        await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(fabrica))
    assert conn.ejecutados == []
    assert "calendario_no_configurado" in caplog.text


async def test_un_fallo_de_google_no_se_propaga_ni_guarda_nada(montar, caplog):
    conn = ConnFalsa(fila())
    montar(conn)
    servicio = CalendarioFalso(error=ErrorApiCalendar(503))
    with caplog.at_level(logging.WARNING):
        await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    assert conn.ejecutados == []
    assert "calendar_sync_fallido" in caplog.text
    assert "Ana Prueba" not in caplog.text and "+5491100000000" not in caplog.text


async def test_el_evento_nuevo_se_crea_con_el_id_determinístico_del_turno(montar):
    """El mismo id que usan el dashboard y el enviador: dos creaciones del mismo evento no lo duplican (409)."""
    from turnos_negocio.calendario import id_evento_de_turno

    conn = ConnFalsa(fila())
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-123"))
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    ((_, evento),) = servicio.pedidos
    assert evento.id_a_crear == id_evento_de_turno(BOOKING)
    assert evento.id_a_crear == BOOKING.hex


async def test_un_turno_que_se_paso_de_persona_se_crea_con_el_id_que_guardo_el_traspaso(montar):
    conn = ConnFalsa({**fila(), "calendar_id_traspaso": "a" * 32})
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "a" * 32))
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    ((_, evento),) = servicio.pedidos
    assert evento.id_a_crear == "a" * 32


class PasaAOtraPersona(CalendarioFalso):
    def __init__(self, conn) -> None:
        super().__init__(ResultadoSync(AccionSync.CREADO, "evt-1"))
        self.conn, self.retirados = conn, []

    async def sincronizar_evento(self, profesional_id, evento):
        self.conn.persona = OTRA
        return await super().sincronizar_evento(profesional_id, evento)

    async def retirar_evento(self, profesional_id, id_externo):
        self.retirados.append((profesional_id, id_externo))
        return ResultadoSync(AccionSync.BORRADO, None)


async def test_si_pasa_a_otra_persona_mientras_se_crea_no_se_guarda_y_se_retira_del_anterior(montar):
    conn = ConnFalsa(fila())
    conn.filas_afectadas = 0
    montar(conn)
    servicio = PasaAOtraPersona(conn)
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    [(sql, args)] = [e for e in conn.ejecutados if e[0].startswith("update")]
    assert "professional_id = $4" in sql and args[-1] == PROFESIONAL
    assert servicio.retirados == [(PROFESIONAL, "evt-1")]


async def test_con_google_caido_la_anotacion_sobrevive_aunque_despues_se_relance_el_error(montar):
    conn = ConnFalsa(fila())
    montar(conn)

    class Caido(PasaAOtraPersona):
        async def sincronizar_evento(self, profesional_id, evento):
            self.conn.persona = OTRA
            raise ErrorApiCalendar(503)

        async def retirar_evento(self, profesional_id, id_externo):
            raise ErrorApiCalendar(503)

    servicio = Caido(conn)
    await calendario.sincronizar_reserva(TENANT, BOOKING)(recursos(lambda c, h: servicio))
    assert [a[0] for a in conn.anotados] == ["calendar_scrub_pending"]
