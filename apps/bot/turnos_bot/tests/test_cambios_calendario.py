"""Calendar al cancelar o mover un turno: después del commit, y nunca hace fallar el cambio (§7.1).

Conexión, pool y servicio de calendario simulados; la prueba contra Postgres real va en
`test_cambios_integracion.py`. Las filas llevan lo que da la consulta real (`anonimizado` es un booleano).
"""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from platform_calendar import AccionSync, ErrorApiCalendar, ResultadoSync
from platform_tenancy.testing import TransaccionPorExecute

from turnos_bot.cambios import calendario
from turnos_bot.despachador import Recursos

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


def fila(status="confirmed", evento=None, anonimizado=False):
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
    assert args == (BOOKING, TENANT, None, "evt-1", PROFESIONAL)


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
    assert args == (
        BOOKING,
        TENANT,
        "evt-nuevo",
        None,
        PROFESIONAL,
    )  # solo si el turno sigue sin evento: no pisa al enviador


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


async def test_un_turno_que_se_paso_de_persona_se_crea_con_el_id_que_guardo_el_traspaso(montar):
    conn = ConnFalsa({**fila("confirmed"), "calendar_id_traspaso": "a" * 32})
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "a" * 32))
    await correr(servicio)
    ((_, nuevo),) = servicio.sincronizados
    assert nuevo.id_a_crear == "a" * 32


# --- El turno pasa a otra persona mientras se habla con Google ----------------------------------------------------


class CambiaDePersona(CalendarioFalso):
    def __init__(self, conn, resultado, error=None, error_al_retirar=None) -> None:
        super().__init__(resultado)
        self.conn, self.falla, self.error_al_retirar = conn, error, error_al_retirar

    async def sincronizar_evento(self, profesional_id, evento):
        self.conn.persona = OTRA
        self.sincronizados.append((profesional_id, evento))
        if self.falla:
            raise self.falla
        return self.resultado

    async def retirar_evento(self, profesional_id, id_externo):
        self.retirados.append((profesional_id, id_externo))
        if self.error_al_retirar:
            raise self.error_al_retirar
        return ResultadoSync(AccionSync.BORRADO, None)


@pytest.mark.parametrize(
    ("anterior", "resultado"),
    [
        ("evt-1", ResultadoSync(AccionSync.ACTUALIZADO, "evt-1")),  # el PUT lo revive en la persona anterior
        (None, ResultadoSync(AccionSync.CREADO, "evt-1")),
    ],
)
async def test_si_pasa_a_otra_persona_se_saca_el_evento_del_calendario_anterior(montar, anterior, resultado):
    conn = ConnFalsa(fila(evento=anterior))
    conn.filas_afectadas = 0
    montar(conn)
    servicio = CambiaDePersona(conn, resultado)
    await correr(servicio)
    assert servicio.retirados == [(PROFESIONAL, "evt-1")] and conn.anotados == []


async def test_el_id_se_guarda_solo_si_sigue_siendo_de_la_misma_persona(montar):
    conn = ConnFalsa(fila())
    montar(conn)
    await correr(CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-1")))
    [(sql, args)] = [e for e in conn.ejecutados if e[0].startswith("update")]
    assert "professional_id = $5" in sql and args[-1] == PROFESIONAL


async def test_si_no_se_puede_sacar_queda_anotado_a_nombre_de_la_persona_anterior(montar):
    conn = ConnFalsa(fila(evento="evt-1"))
    montar(conn)
    servicio = CambiaDePersona(
        conn, ResultadoSync(AccionSync.ACTUALIZADO, "evt-1"), error_al_retirar=ErrorApiCalendar(503)
    )
    await correr(servicio)
    [anotado] = conn.anotados
    assert anotado[0] == "calendar_scrub_pending"
    assert str(PROFESIONAL) in anotado[3] and str(INTEGRACION) in anotado[3] and "evt-1" in anotado[3]


async def test_si_google_falla_y_ya_es_de_otra_persona_se_retira_lo_que_pudo_crearse(montar):
    conn = ConnFalsa(fila())
    montar(conn)
    servicio = CambiaDePersona(conn, None, error=ErrorApiCalendar(503))
    await correr(servicio)
    assert servicio.retirados == [(PROFESIONAL, BOOKING.hex)]


async def test_si_otra_sincronizacion_guardo_otro_id_se_retira_el_que_se_creo_aca(montar):
    conn = ConnFalsa(fila())
    conn.filas_afectadas = 0
    montar(conn)
    servicio = CalendarioFalso(ResultadoSync(AccionSync.CREADO, "evt-de-mas"))
    await correr(servicio)
    assert [r[-1] for r in servicio.retirados] == ["evt-de-mas"]


async def test_con_google_caido_la_anotacion_sobrevive_aunque_despues_se_relance_el_error(montar):
    conn = ConnFalsa(fila(evento="evt-1"))
    montar(conn)
    caido = ErrorApiCalendar(503)
    await correr(CambiaDePersona(conn, None, error=caido, error_al_retirar=caido))
    assert [a[0] for a in conn.anotados] == ["calendar_scrub_pending"]


@pytest.mark.parametrize(("guardado", "encolados"), [("evt-1", 1), ("otro", 0)])
async def test_si_tras_retirar_el_turno_guarda_ese_mismo_id_se_encola_para_reponerlo(montar, guardado, encolados):
    conn = ConnFalsa(fila(evento="evt-1"))  # dos personas pueden compartir el mismo Google
    conn.guardado = guardado
    montar(conn)
    await correr(CambiaDePersona(conn, ResultadoSync(AccionSync.ACTUALIZADO, "evt-1")))
    assert len(conn.encolados) == encolados
