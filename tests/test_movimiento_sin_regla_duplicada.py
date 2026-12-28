"""Mover un turno tiene una sola implementación: `turnos_dominio.mover`, la misma para la web y el bot.

La secuencia mover, revalidar y deshacer, la lista de horarios donde se puede mover y la regla de turno modificable
viven en `apps/shared/turnos_dominio`. Ni `web_backend` ni `turnos_bot` pueden volver a escribir su propia versión:
llaman al dominio. Además, cada caso límite del dominio se traduce a una respuesta en los dos canales (nunca a un 500).
"""

import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from platform_notifications import MensajeEntrante
from turnos_bot import ContextoMensaje
from turnos_bot.cambios import flujo as flujo_bot
from turnos_bot.cambios import repositorio
from turnos_bot.consultas import local
from turnos_bot.modelo_sesion import SesionBot
from turnos_dominio import (
    CambioYaPendiente,
    ErrorDeTurno,
    HorarioOcupado,
    HorarioPasado,
    HorarioSinCambios,
    OperacionParaReintentar,
    PlazoVencido,
    ReservaRechazada,
    TurnoNoEncontrado,
    TurnoNoModificable,
    Ventana,
    cambios,
    limites,
    mover,
)
from web_backend import cambios_turno

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "apps/web-backend/web_backend/cambios_turno.py"
BOT = RAIZ / "apps/bot/turnos_bot/cambios/flujo.py"
CONSULTAS_WEB = RAIZ / "apps/web-backend/web_backend/consultas_reservas.py"

# Lo que cada canal no puede llamar ni definir: eso es del dominio.
PROHIBIDO_EN_LOS_CANALES = [
    re.compile(r"\bhorario_libre\s*\("),
    re.compile(r"\bexigir_plazo\s*\("),  # el plazo se aplica con `exigir_en_plazo` del dominio
    re.compile(r"\bplazo_cancelacion_horas\b"),
    re.compile(r"""\[\s*["']status["']\s*\]"""),  # el filtro de estados es `exigir_modificable`
    re.compile(r"\bESTADOS_MODIFICABLES\b"),
    re.compile(r"\bmover_turno_cliente\s*\("),
    re.compile(r"\bcalcular_huecos\s*\("),
    re.compile(r"\bdef\s+_?(mover_revalidando|exigir_horario_ofrecido|exigir_modificable)\b"),
    re.compile(r"\bsavepoint\b", re.IGNORECASE),
    re.compile(r"""\(\s*["']pending["']\s*,\s*["']confirmed["']\s*\)"""),
]

CASOS_LIMITE: list[ErrorDeTurno] = [
    PlazoVencido(24),  # borde del plazo
    HorarioPasado("x"),  # turno o horario pasado
    TurnoNoModificable("cancelled"),  # cancelado
    TurnoNoEncontrado("x"),
    HorarioOcupado("x"),
    HorarioSinCambios("x"),
    CambioYaPendiente("x"),
    OperacionParaReintentar("40P01"),  # concurrencia
]


@pytest.mark.parametrize("ruta", [WEB, BOT], ids=["web", "bot"])
def test_los_canales_llaman_al_dominio_y_no_repiten_la_secuencia(ruta):
    texto = ruta.read_text(encoding="utf-8")
    assert "mover_revalidando" in texto
    # Única excepción documentada: el bot lee la anticipación mínima solo para decir cuántos minutos son en su texto
    # (no decide nada con ella: la regla la aplica el dominio). Sale una sola vez, en el aviso de anticipación.
    if ruta == BOT:
        assert len(re.findall(r"\banticipacion_minima_minutos\b", texto)) == 2  # import y esa única llamada
    else:
        assert "anticipacion_minima_minutos" not in texto
    for patron in PROHIBIDO_EN_LOS_CANALES:
        assert not patron.search(texto), f"{ruta.name}: {patron.pattern} es del dominio"


def test_la_web_no_define_ni_reexporta_la_consulta_del_turno_a_mover():
    from web_backend import consultas_reservas

    assert not hasattr(consultas_reservas, "SQL_TURNO_PARA_MOVER")
    assert "from public.bookings b\nwhere b.tenant_id = $1 and b.id = $2 and b.end_customer_id = $3" not in (
        CONSULTAS_WEB.read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("error", CASOS_LIMITE, ids=lambda e: type(e).__name__)
def test_cada_caso_limite_del_dominio_tiene_respuesta_en_la_web_y_en_el_bot(error):
    web = cambios_turno._traducir(error)
    assert isinstance(web, cambios_turno.ErrorCambio)
    assert web.estado in {404, 409, 422, 503}  # nunca un 500
    assert flujo_bot._texto_de_error(error)  # el bot siempre tiene qué decir


def test_la_anticipacion_insuficiente_tambien_tiene_respuesta_en_la_web():
    web = cambios_turno._traducir(ReservaRechazada(limites.MOTIVO_ANTICIPACION))
    assert web.codigo == "anticipacion_insuficiente"
    assert web.estado < 500


# --- paridad: la misma entrada de borde por el camino de la web y por el del bot ----------------------------------

UTC = timezone.utc  # noqa: UP017
AHORA = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)
TENANT, FICHA, TURNO = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
PROFESIONAL, SERVICIO = uuid.uuid4(), uuid.uuid4()
PLAZO_HORAS = 24
MEDIA_HORA = timedelta(minutes=30)
HUECO = Ventana(AHORA + timedelta(days=5), AHORA + timedelta(days=5, minutes=30))


class ConnFalsa:
    """La base de un turno: el mismo `fila` lo lee la web y el bot, a través del mismo dominio."""

    def __init__(self, fila: dict) -> None:
        self.fila = fila

    async def fetchrow(self, sql, *args):
        if sql == limites.SQL_ANTICIPACION_MAXIMA:
            return (None,)  # anticipación máxima: la de por defecto (90)
        assert sql == mover.SQL_TURNO_PARA_MOVER
        return self.fila

    async def fetchval(self, sql, *args):
        return str(PLAZO_HORAS) if sql == cambios.SQL_PLAZO else None  # anticipación: la de por defecto (30)

    async def execute(self, sql, *args):
        return "SELECT 1"


def _fila(**datos):
    inicio = AHORA + timedelta(days=3)
    fila = {
        "status": "confirmed",
        "service_id": SERVICIO,
        "professional_id": PROFESIONAL,
        "inicio": inicio,
        "fin": inicio + MEDIA_HORA,
        "pending_expires_at": None,
        "cambio_pendiente": False,
        "movimientos_cliente": 0,
    }
    fila.update(datos)
    return fila


def _inicio(**datos):
    return {"inicio": datos["inicio"], "fin": datos["inicio"] + MEDIA_HORA}


# nombre: (turno, lo que decide la web, lo que dice el bot)
BORDES = {
    "ofrece_horarios": (_fila(), None, "ofrecer"),
    "plazo_justo_se_permite": (_fila(**_inicio(inicio=AHORA + timedelta(hours=PLAZO_HORAS))), None, "ofrecer"),
    "un_segundo_fuera_del_plazo": (
        _fila(**_inicio(inicio=AHORA + timedelta(hours=PLAZO_HORAS, seconds=-1))),
        "fuera_de_plazo",
        "al menos 24 horas",
    ),
    "turno_pasado": (_fila(**_inicio(inicio=AHORA - timedelta(hours=1))), "fuera_de_plazo", "al menos 24 horas"),
    "cancelado": (_fila(status="cancelled"), "turno_no_modificable", flujo_bot.TEXTO_NO_MODIFICABLE),
    "completado": (_fila(status="completed"), "turno_no_modificable", flujo_bot.TEXTO_NO_MODIFICABLE),
    "pendiente_vencido": (
        _fila(status="pending", pending_expires_at=AHORA),
        "turno_no_modificable",
        flujo_bot.TEXTO_NO_MODIFICABLE,
    ),
    "pendiente_vigente": (_fila(status="pending", pending_expires_at=AHORA + timedelta(seconds=1)), None, "ofrecer"),
    "tope_de_movimientos_del_turno": (
        _fila(movimientos_cliente=cambios.MAX_MOVIMIENTOS_POR_TURNO),
        "demasiados_cambios",
        flujo_bot.TEXTO_DEMASIADOS_CAMBIOS_TURNO,
    ),
    "cambio_ya_pedido": (_fila(cambio_pendiente=True), "cambio_ya_pendiente", flujo_bot.TEXTO_CAMBIO_YA_PEDIDO),
    "inexistente_o_ajeno": (None, "no_encontrado", flujo_bot.TEXTO_TURNO_NO_DISPONIBLE),
}


async def _decision_web(conn) -> str | None:
    try:
        await cambios_turno.horarios_para_mover(
            conn,
            tenant_id=TENANT,
            ficha_id=FICHA,
            turno_id=TURNO,
            rango=Ventana(AHORA, AHORA + timedelta(days=30)),
            ahora=AHORA,
        )
    except cambios_turno.ErrorCambio as error:
        return error.codigo
    return None


async def _decision_bot(conn, fila, monkeypatch) -> str:
    async def turno_propio(_conn, tenant_id, end_customer_id, booking_id):
        if fila is None:
            return None
        return repositorio.TurnoPropio(
            TURNO,
            fila["status"],
            fila["inicio"],
            fila["fin"],
            SERVICIO,
            PROFESIONAL,
            "Corte",
            "Lucía",
            fila["pending_expires_at"],
        )

    async def datos_local(_conn, tenant_id):
        return local.DatosLocal("Estética", None, None, None)

    async def cliente(ctx):
        return flujo_bot.EndCustomer(FICHA, TENANT, "+5491100000000", "Ana")

    monkeypatch.setattr(flujo_bot.repositorio, "turno_propio", turno_propio)
    monkeypatch.setattr(flujo_bot.local, "leer_datos_local", datos_local)
    monkeypatch.setattr(flujo_bot, "obtener_o_crear_end_customer", cliente)
    monkeypatch.setattr(flujo_bot, "ahora", lambda: AHORA)
    mensaje = MensajeEntrante("telegram", "111", "111", "u", callback_data=f"{flujo_bot.CB_MOVER}{TURNO}")
    ctx = ContextoMensaje(conn, TENANT, mensaje, SesionBot())
    await flujo_bot.manejar_cambios(ctx)
    texto = "\n".join(r.texto for r in ctx.respuestas)
    if any(b.dato.startswith(flujo_bot.CB_HORARIO) for r in ctx.respuestas for b in r.botones):
        return "ofrecer"
    return texto


@pytest.mark.parametrize("nombre", list(BORDES))
async def test_la_web_y_el_bot_deciden_igual_ante_la_misma_entrada_de_borde(nombre, monkeypatch):
    fila, esperado_web, esperado_bot = BORDES[nombre]

    async def huecos(conn, profesional_id, servicio_id, rango, **_):
        return [HUECO]

    monkeypatch.setattr(mover, "calcular_huecos", huecos)
    web = await _decision_web(ConnFalsa(fila))
    bot = await _decision_bot(ConnFalsa(fila), fila, monkeypatch)
    assert web == esperado_web
    if esperado_bot == "ofrecer":
        assert bot == "ofrecer"
    else:
        assert esperado_bot in bot  # el texto de la respuesta del bot es el que corresponde a esa misma decisión
    assert (web is None) == (bot == "ofrecer")  # la decisión de fondo coincide: se ofrece o no se ofrece
