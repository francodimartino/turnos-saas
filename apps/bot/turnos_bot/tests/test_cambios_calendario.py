"""Calendar al cancelar o mover un turno: después del commit, y nunca hace fallar el cambio (§7.1).

Conexión, pool y servicio de calendario simulados; la prueba contra Postgres real va en
`test_cambios_integracion.py`. Las filas llevan lo que da la consulta real (`anonimizado` es un booleano).
"""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from platform_calendar import AccionSync, ResultadoSync
from platform_tenancy.testing import TransaccionPorExecute

from turnos_bot.cambios import calendario
from turnos_bot.despachador import Recursos

UTC = timezone.utc  # noqa: UP017
TENANT = uuid.uuid4()
BOOKING = uuid.uuid4()
PROFESIONAL = uuid.uuid4()
INICIO = datetime(2026, 10, 6, 14, 0, tzinfo=UTC)


class ConnFalsa(TransaccionPorExecute):
    def __init__(self, fila) -> None:
        self.fila = fila
        self.ejecutados: list[tuple] = []

    async def fetchrow(self, sql, *args):
        return self.fila

    async def execute(self, sql, *args):
        self.ejecutados.append((" ".join(sql.split()), args))
        return "UPDATE 1"


def fila(status="confirmed", evento=None, anonimizado=False):
    return {
        "id": BOOKING,
        "status": status,
        "professional_id": PROFESIONAL,
        "google_calendar_event_id": evento,
        "inicio": INICIO,
        "fin": INICIO + timedelta(minutes=30),
        "servicio": "Corte",
        "cliente": "Ana Prueba",
        "anonimizado": anonimizado,
    }


class CalendarioFalso:
    def __init__(self, resultado=None, error=None) -> None:
        self.resultado, self.error = resultado, error
        self.sincronizados: list = []
        self.retirados: list = []

    async def sincronizar_evento(self, profesional_id, evento):
        self.sincronizados.append((profesional_id, evento))
        if self.error:
            raise self.error
        return self.resultado

    async def retirar_evento(self, profesional_id, id_externo):
        self.retirados.append((profesional_id, id_externo))
        if self.error:
            raise self.error
        return self.resultado


@pytest.fixture
def montar(monkeypatch):
    def _montar(conn: ConnFalsa):
        @asynccontextmanager
        async def tenant_tx(pool, tenant_id):
            yield conn

        monkeypatch.setattr(calendario, "tenant_tx", tenant_tx)

    return _montar


def recursos(fabrica) -> Recursos:
    return Recursos(
        pool=object(),
        cliente_http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
        fabrica_calendario=fabrica,
    )


async def correr(servicio) -> None:
    await calendario.sincronizar_cambio(TENANT, BOOKING)(recursos(lambda c, h: servicio))


async def test_un_turno_cancelado_borra_el_evento_y_limpia_su_id(montar):
    conn = ConnFalsa(fila("cancelled", evento="evt-1"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.BORRADO, None))
    await correr(servicio)
    assert servicio.retirados == [(PROFESIONAL, "evt-1")] and servicio.sincronizados == []
    ((sql, args),) = conn.ejecutados
    assert "update public.bookings set google_calendar_event_id = $3::text" in sql
    assert args == (BOOKING, TENANT, None, "evt-1")


async def test_un_turno_cancelado_sin_evento_no_toca_el_calendario(montar):
    conn = ConnFalsa(fila("cancelled"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.BORRADO, None))
    await correr(servicio)
    assert servicio.retirados == [] and conn.ejecutados == []


async def test_un_turno_movido_reescribe_el_evento_en_el_horario_nuevo_sin_telefono(montar):
    conn = ConnFalsa(fila("confirmed", evento="evt-1"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.ACTUALIZADO, "evt-1"))
    await correr(servicio)
    ((profesional, evento),) = servicio.sincronizados
    assert profesional == PROFESIONAL
    assert (evento.titulo, evento.inicio, evento.id_externo) == ("Corte — Ana Prueba", INICIO, "evt-1")
    assert conn.ejecutados == []  # el id no cambió: no se escribe


async def test_un_turno_confirmado_sin_evento_lo_crea_y_guarda_el_id(montar):
    conn = ConnFalsa(fila("confirmed"))
    montar(conn)
    await correr(CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-nuevo")))
    ((_, args),) = conn.ejecutados
    assert args == (BOOKING, TENANT, "evt-nuevo", None)  # solo si el turno sigue sin evento: no pisa al enviador


async def test_el_evento_nuevo_se_crea_con_el_id_determinístico_del_turno_y_uno_viejo_se_conserva(montar):
    from turnos_negocio.calendario import id_evento_de_turno

    conn = ConnFalsa(fila("confirmed"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "x"))
    await correr(servicio)
    ((_, nuevo),) = servicio.sincronizados
    assert (nuevo.id_externo, nuevo.id_a_crear) == (None, id_evento_de_turno(BOOKING))  # el mismo que usa el enviador
    conn = ConnFalsa(fila("confirmed", evento="evt-viejo-de-google"))
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.ACTUALIZADO, "evt-viejo-de-google"))
    await correr(servicio)
    ((_, viejo),) = servicio.sincronizados
    assert viejo.id_externo == "evt-viejo-de-google"  # un id que el turno ya tenía se conserva: manda sobre el nuevo
