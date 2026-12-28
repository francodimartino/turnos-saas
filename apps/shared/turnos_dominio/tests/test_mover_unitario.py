"""`mover_revalidando` y `horarios_para_mover` con una conexión simulada: la regla única de la web y el bot.

Cada caso límite se prueba una vez acá y vale para los dos canales: los dos llaman a este módulo (lo asegura
`tests/test_movimiento_sin_regla_duplicada.py`).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from turnos_dominio import cambios, mover
from turnos_dominio.cambios import (
    CambioYaPendiente,
    HorarioOcupado,
    HorarioPasado,
    OperacionParaReintentar,
    PlazoVencido,
    TurnoMovido,
    TurnoNoEncontrado,
    TurnoNoModificable,
    exigir_modificable,
)
from turnos_dominio.huecos import Ventana

UTC = timezone.utc  # noqa: UP017
AHORA = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
TENANT, CLIENTE, RESERVA = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
PROFESIONAL, SERVICIO = uuid.uuid4(), uuid.uuid4()
PLAZO_HORAS = 24
MEDIA_HORA = timedelta(minutes=30)


def _fila(**cambios):
    inicio = AHORA + timedelta(days=3)
    base = {
        "status": "confirmed",
        "service_id": SERVICIO,
        "professional_id": PROFESIONAL,
        "inicio": inicio,
        "fin": inicio + MEDIA_HORA,
        "pending_expires_at": None,
        "cambio_pendiente": False,
        "movimientos_cliente": 0,
    }
    base.update(cambios)
    return base


class ConnFalsa:
    def __init__(self, fila=None, movimientos_del_cliente=0) -> None:
        self.fila = fila
        self.movimientos_del_cliente = movimientos_del_cliente
        self.hechas: list[str] = []

    async def fetchrow(self, sql, *args):
        assert sql == mover.SQL_TURNO_PARA_MOVER
        assert args == (TENANT, RESERVA, CLIENTE, AHORA)
        return self.fila

    async def fetchval(self, sql, *args):
        assert sql == cambios.SQL_MOVIMIENTOS_DEL_CLIENTE
        return self.movimientos_del_cliente

    async def execute(self, sql, *args):
        self.hechas.append(sql)


class Dominio:
    """Lo que el dominio de abajo (política, huecos, anticipación) responde en cada prueba."""

    def __init__(self, monkeypatch) -> None:
        self.error_mover: Exception | None = None
        self.libre = True
        self.huecos: list[Ventana] = []
        self.pedidos_libre: list[dict] = []
        self.pedidos_huecos: list[dict] = []
        self.movimientos = 0
        monkeypatch.setattr(mover, "mover_turno_cliente", self._mover)
        monkeypatch.setattr(mover, "horario_libre", self._horario_libre)
        monkeypatch.setattr(mover, "calcular_huecos", self._calcular_huecos)
        monkeypatch.setattr(mover, "anticipacion_minima_minutos", self._anticipacion)
        monkeypatch.setattr(cambios, "plazo_cancelacion_horas", self._plazo)

    async def _mover(self, conn, **datos):
        self.movimientos += 1
        if self.error_mover:
            raise self.error_mover
        nuevo = datos["nuevo_inicio"]
        return TurnoMovido(datos["booking_id"], "movido", nuevo, nuevo + MEDIA_HORA)

    async def _horario_libre(self, conn, **datos):
        self.pedidos_libre.append(datos)
        return self.libre

    async def _calcular_huecos(self, conn, profesional_id, servicio_id, rango, **datos):
        self.pedidos_huecos.append({"profesional": profesional_id, "servicio": servicio_id, "rango": rango, **datos})
        return list(self.huecos)

    async def _anticipacion(self, conn, tenant_id):
        return 30

    async def _plazo(self, conn, tenant_id):
        return PLAZO_HORAS


@pytest.fixture
def dominio(monkeypatch):
    return Dominio(monkeypatch)


def _pedir_mover(conn, nuevo_inicio):
    return mover.mover_revalidando(
        conn,
        tenant_id=TENANT,
        end_customer_id=CLIENTE,
        booking_id=RESERVA,
        nuevo_inicio=nuevo_inicio,
        canal="web",
        ahora=AHORA,
    )


def _pedir_horarios(conn):
    return mover.horarios_para_mover(
        conn,
        tenant_id=TENANT,
        end_customer_id=CLIENTE,
        booking_id=RESERVA,
        rango=Ventana(AHORA, AHORA + timedelta(days=7)),
        ahora=AHORA,
    )


SAVEPOINT = f"savepoint {mover.SAVEPOINT_REVALIDAR}"
VOLVER = f"rollback to savepoint {mover.SAVEPOINT_REVALIDAR}"
SOLTAR = f"release savepoint {mover.SAVEPOINT_REVALIDAR}"


# --- mover, revalidar y deshacer ----------------------------------------------------------------------


async def test_mueve_revalida_con_la_duracion_del_turno_y_suelta_el_savepoint(dominio):
    conn = ConnFalsa(_fila(fin=AHORA + timedelta(days=3, minutes=45)))
    nuevo = AHORA + timedelta(days=4)
    movido = await _pedir_mover(conn, nuevo)
    assert movido.inicio == nuevo
    assert conn.hechas == [SAVEPOINT, SOLTAR]
    (pedido,) = dominio.pedidos_libre
    assert pedido["duracion_minutos"] == 45  # la del turno, no la actual del servicio
    assert pedido["profesional_id"] == PROFESIONAL
    assert pedido["servicio_id"] == SERVICIO
    assert pedido["excluir_turno"] == RESERVA
    assert pedido["no_antes_de"] == AHORA + timedelta(minutes=30)


async def test_si_el_horario_ya_no_esta_libre_se_deshace_lo_escrito_y_es_horario_ocupado(dominio):
    dominio.libre = False
    conn = ConnFalsa(_fila())
    with pytest.raises(HorarioOcupado):
        await _pedir_mover(conn, AHORA + timedelta(days=4))
    assert dominio.movimientos == 1  # el dominio sí escribió: por eso hace falta deshacer
    assert conn.hechas == [SAVEPOINT, VOLVER, SOLTAR]


async def test_el_borde_de_la_anticipacion_minima_se_revalida_con_el_mismo_piso(dominio):
    conn = ConnFalsa(_fila())
    await _pedir_mover(conn, AHORA + timedelta(minutes=30))
    assert dominio.pedidos_libre[0]["no_antes_de"] == AHORA + timedelta(minutes=30)


@pytest.mark.parametrize(
    "error",
    [
        HorarioPasado("x"),
        PlazoVencido(24),
        CambioYaPendiente("x"),
        TurnoNoModificable("cancelled"),
        TurnoNoEncontrado("x"),
        OperacionParaReintentar("40P01"),
    ],
)
async def test_un_error_de_la_politica_sale_tal_cual_sin_revalidar_y_con_el_savepoint_deshecho(dominio, error):
    dominio.error_mover = error
    conn = ConnFalsa(_fila())
    with pytest.raises(type(error)):
        await _pedir_mover(conn, AHORA + timedelta(days=4))
    assert dominio.pedidos_libre == []
    assert VOLVER not in conn.hechas  # el dominio ya deshizo lo suyo


async def test_un_turno_ajeno_o_inexistente_no_toca_el_dominio(dominio):
    conn = ConnFalsa(None)
    with pytest.raises(TurnoNoEncontrado):
        await _pedir_mover(conn, AHORA + timedelta(days=4))
    assert dominio.movimientos == 0


async def test_una_falla_de_base_que_nadie_traduce_sigue_de_largo(dominio):
    class ErrorPg(Exception):
        sqlstate = "XX000"

    dominio.error_mover = ErrorPg("boom")
    conn = ConnFalsa(_fila())
    with pytest.raises(ErrorPg):
        await _pedir_mover(conn, AHORA + timedelta(days=4))


# --- la regla de turno modificable --------------------------------------------------------------------


@pytest.mark.parametrize("estado", ["cancelled", "completed", "no_show", "otro"])
def test_un_estado_que_no_es_pendiente_ni_confirmado_no_es_modificable(estado):
    with pytest.raises(TurnoNoModificable):
        exigir_modificable({"status": estado, "pending_expires_at": None}, AHORA)


def test_un_pendiente_justo_en_su_vencimiento_ya_no_es_modificable_y_un_segundo_antes_si():
    exigir_modificable({"status": "pending", "pending_expires_at": AHORA + timedelta(seconds=1)}, AHORA)
    with pytest.raises(TurnoNoModificable):
        exigir_modificable({"status": "pending", "pending_expires_at": AHORA}, AHORA)


def test_un_confirmado_nunca_vence_y_un_pendiente_sin_vencimiento_tampoco():
    exigir_modificable({"status": "confirmed", "pending_expires_at": AHORA - timedelta(days=1)}, AHORA)
    exigir_modificable({"status": "pending", "pending_expires_at": None}, AHORA)


# --- horarios_para_mover ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fila", "del_cliente", "motivo"),
    [
        (_fila(movimientos_cliente=cambios.MAX_MOVIMIENTOS_POR_TURNO), 0, "turno"),
        (_fila(), cambios.MAX_MOVIMIENTOS_POR_CLIENTE, "cliente"),
    ],
)
async def test_con_el_tope_agotado_no_se_ofrece_ningun_horario_ni_se_pide_la_agenda(dominio, fila, del_cliente, motivo):
    dominio.huecos = [Ventana(fila["inicio"] + timedelta(hours=1), fila["fin"] + timedelta(hours=1))]
    conn = ConnFalsa(fila, movimientos_del_cliente=del_cliente)
    with pytest.raises(cambios.TopeDeMovimientos) as visto:
        await _pedir_horarios(conn)
    assert visto.value.motivo == motivo
    assert dominio.pedidos_huecos == [] and conn.hechas == []  # no consulta la agenda ni toma locks al solo ofrecer


async def test_un_movimiento_menos_que_el_tope_sigue_ofreciendo_horarios(dominio):
    fila = _fila(movimientos_cliente=cambios.MAX_MOVIMIENTOS_POR_TURNO - 1)
    otro = Ventana(fila["inicio"] + timedelta(hours=1), fila["fin"] + timedelta(hours=1))
    dominio.huecos = [otro]
    conn = ConnFalsa(fila, movimientos_del_cliente=cambios.MAX_MOVIMIENTOS_POR_CLIENTE - 1)
    assert await _pedir_horarios(conn) == [otro]


async def test_los_horarios_salen_de_la_agenda_del_turno_sin_contarlo_y_sin_ofrecer_su_horario_actual(dominio):
    fila = _fila()
    actual = Ventana(fila["inicio"], fila["fin"])
    otro = Ventana(fila["inicio"] + timedelta(hours=1), fila["fin"] + timedelta(hours=1))
    dominio.huecos = [actual, otro]
    libres = await _pedir_horarios(ConnFalsa(fila))
    assert libres == [otro]
    (pedido,) = dominio.pedidos_huecos
    assert (pedido["profesional"], pedido["servicio"]) == (PROFESIONAL, SERVICIO)
    assert pedido["excluir_turno"] == RESERVA
    assert pedido["duracion_minutos"] == 30
    assert pedido["no_antes_de"] == AHORA + timedelta(minutes=30)


async def test_sin_huecos_la_lista_es_vacia_y_no_es_un_error(dominio):
    assert await _pedir_horarios(ConnFalsa(_fila())) == []


async def test_horarios_duplicados_del_horario_actual_se_sacan_todos(dominio):
    fila = _fila()
    actual = Ventana(fila["inicio"], fila["fin"])
    dominio.huecos = [actual, actual]
    assert await _pedir_horarios(ConnFalsa(fila)) == []


async def test_el_turno_ajeno_o_inexistente_no_ofrece_nada(dominio):
    with pytest.raises(TurnoNoEncontrado):
        await _pedir_horarios(ConnFalsa(None))
    assert dominio.pedidos_huecos == []


@pytest.mark.parametrize("estado", ["cancelled", "completed"])
async def test_un_turno_cancelado_o_cerrado_no_ofrece_horarios(dominio, estado):
    with pytest.raises(TurnoNoModificable):
        await _pedir_horarios(ConnFalsa(_fila(status=estado)))
    assert dominio.pedidos_huecos == []


async def test_un_pendiente_vencido_no_ofrece_horarios(dominio):
    fila = _fila(status="pending", pending_expires_at=AHORA)
    with pytest.raises(TurnoNoModificable):
        await _pedir_horarios(ConnFalsa(fila))


async def test_el_borde_del_plazo_justo_se_permite_y_un_segundo_menos_no(dominio):
    justo = AHORA + timedelta(hours=PLAZO_HORAS)
    await _pedir_horarios(ConnFalsa(_fila(inicio=justo, fin=justo + MEDIA_HORA)))
    casi = justo - timedelta(seconds=1)
    with pytest.raises(PlazoVencido) as fuera:
        await _pedir_horarios(ConnFalsa(_fila(inicio=casi, fin=casi + MEDIA_HORA)))
    assert fuera.value.horas_plazo == PLAZO_HORAS


async def test_un_turno_ya_pasado_esta_fuera_de_plazo(dominio):
    pasado = AHORA - timedelta(hours=1)
    with pytest.raises(PlazoVencido):
        await _pedir_horarios(ConnFalsa(_fila(inicio=pasado, fin=pasado + MEDIA_HORA)))


async def test_un_cambio_ya_pedido_no_ofrece_horarios(dominio):
    with pytest.raises(CambioYaPendiente):
        await _pedir_horarios(ConnFalsa(_fila(cambio_pendiente=True)))
    assert dominio.pedidos_huecos == []


def test_los_minutos_del_turno_redondean_hacia_abajo():
    assert mover.minutos_de(timedelta(minutes=45, seconds=59)) == 45
    assert mover.minutos_de(timedelta(0)) == 0
