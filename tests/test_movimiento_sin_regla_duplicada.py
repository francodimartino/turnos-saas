"""Mover un turno tiene una sola implementación: `turnos_dominio.mover`, la misma para la web y el bot.

La secuencia mover, revalidar y deshacer, la lista de horarios donde se puede mover y la regla de turno modificable
viven en `apps/shared/turnos_dominio`. Ni `web_backend` ni `turnos_bot` pueden volver a escribir su propia versión:
llaman al dominio. Además, cada caso límite del dominio se traduce a una respuesta en los dos canales (nunca a un 500).
"""

import re
from pathlib import Path

import pytest
from turnos_bot.cambios import flujo as flujo_bot
from turnos_bot.cambios import repositorio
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
    limites,
)
from web_backend import cambios_turno

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "apps/web-backend/web_backend/cambios_turno.py"
BOT = RAIZ / "apps/bot/turnos_bot/cambios/flujo.py"
CONSULTAS_WEB = RAIZ / "apps/web-backend/web_backend/consultas_reservas.py"

# Lo que cada canal no puede llamar ni definir: eso es del dominio.
PROHIBIDO_EN_LOS_CANALES = [
    re.compile(r"\bhorario_libre\s*\("),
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
    for patron in PROHIBIDO_EN_LOS_CANALES:
        assert not patron.search(texto), f"{ruta.name}: {patron.pattern} es del dominio"


def test_la_consulta_del_turno_a_mover_es_la_del_dominio():
    from turnos_dominio.mover import SQL_TURNO_PARA_MOVER
    from web_backend import consultas_reservas

    assert consultas_reservas.SQL_TURNO_PARA_MOVER is SQL_TURNO_PARA_MOVER
    assert (
        "from public.bookings" not in CONSULTAS_WEB.read_text(encoding="utf-8").split("SQL_TURNO_PARA_MOVER")[1][:300]
    )


def test_el_bot_usa_los_estados_modificables_del_dominio():
    from turnos_dominio.cambios import ESTADOS_MODIFICABLES

    assert repositorio.ESTADOS_MODIFICABLES is ESTADOS_MODIFICABLES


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
