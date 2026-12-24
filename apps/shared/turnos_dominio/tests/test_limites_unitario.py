"""Anticipación máxima por negocio: regla, lectura única y rechazo con código (sin base)."""

import asyncio
import uuid
from datetime import date, datetime, timezone

import pytest
from turnos_negocio import ZONA_HORARIA

from turnos_dominio import limites as lim
from turnos_dominio.settings_tenant import SettingInvalido, validar_ajustes_del_alta, validar_settings


def test_regla_de_anticipacion_maxima():
    assert lim.ANTICIPACION_MAXIMA_DIAS == ("booking_max_advance_days", 1, 365, 90)
    assert lim.LimitesReserva().anticipacion_maxima_dias == 90


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("1", 1),
        ("365", 365),
        ("90", 90),
        ("0", 90),
        ("366", 90),
        ("-1", 90),
        ("abc", 90),
        ("", 90),
        (None, 90),
        (7, 90),
        ("30.0", 30),
        ("30.00", 30),
        ("1.0", 1),
        ("365.0", 365),
        ("0.0", 90),
        ("366.0", 90),
        ("30.5", 90),
        ("30.", 90),
        (".0", 90),
        ("3e1", 90),
    ],
)
def test_interpretar_respeta_bordes_y_cae_al_default(valor, esperado):
    assert lim.interpretar(valor, lim.ANTICIPACION_MAXIMA_DIAS) == esperado


class _ConexionFalsa:
    def __init__(self, valor, *, existe=True, error=None):
        self.valor = valor
        self.existe = existe
        self.error = error
        self.llamadas = []

    async def fetchrow(self, sql, *args):
        self.llamadas.append((sql, args))
        if self.error is not None:
            raise self.error
        return (self.valor,) if self.existe else None


@pytest.mark.parametrize(("crudo", "esperado"), [("30", 30), (None, 90), ("basura", 90), ("366", 90)])
def test_lectura_unica_por_negocio(crudo, esperado):
    conn = _ConexionFalsa(crudo)
    tenant = uuid.uuid4()
    assert asyncio.run(lim.anticipacion_maxima_dias(conn, tenant)) == esperado
    assert conn.llamadas == [(lim.SQL_ANTICIPACION_MAXIMA, (tenant,))]


def test_negocio_inexistente_no_cae_al_default():
    with pytest.raises(lim.AnticipacionMaximaNoDisponible) as info:
        asyncio.run(lim.anticipacion_maxima_dias(_ConexionFalsa(None, existe=False), uuid.uuid4()))
    assert info.value.codigo == "negocio_inexistente"


@pytest.mark.parametrize("error", [TimeoutError(), ConnectionError("caída"), OSError("red"), RuntimeError("x")])
def test_falla_de_la_conexion_es_error_de_dominio_con_codigo(error):
    with pytest.raises(lim.AnticipacionMaximaNoDisponible) as info:
        asyncio.run(lim.anticipacion_maxima_dias(_ConexionFalsa("5", error=error), uuid.uuid4()))
    assert info.value.codigo == "anticipacion_maxima_no_disponible"
    assert info.value.__cause__ is error


def test_lecturas_repetidas_y_concurrentes_son_independientes():
    async def correr():
        a, b = uuid.uuid4(), uuid.uuid4()
        conn_a, conn_b = _ConexionFalsa("10"), _ConexionFalsa(None)
        # Mismo negocio repetido (duplicados) y dos negocios a la vez.
        resultados = await asyncio.gather(
            *[lim.anticipacion_maxima_dias(conn_a, a) for _ in range(20)],
            *[lim.anticipacion_maxima_dias(conn_b, b) for _ in range(20)],
        )
        return resultados, conn_a, conn_b

    resultados, conn_a, conn_b = asyncio.run(correr())
    assert resultados == [10] * 20 + [90] * 20
    assert len(conn_a.llamadas) == len(conn_b.llamadas) == 20


def test_una_falla_entre_lecturas_concurrentes_no_contamina_a_las_otras():
    async def correr():
        return await asyncio.gather(
            lim.anticipacion_maxima_dias(_ConexionFalsa("7"), uuid.uuid4()),
            lim.anticipacion_maxima_dias(_ConexionFalsa("7", error=TimeoutError()), uuid.uuid4()),
            lim.anticipacion_maxima_dias(_ConexionFalsa("7", existe=False), uuid.uuid4()),
            return_exceptions=True,
        )

    ok, falla, inexistente = asyncio.run(correr())
    assert ok == 7
    assert falla.codigo == "anticipacion_maxima_no_disponible"
    assert inexistente.codigo == "negocio_inexistente"


@pytest.mark.parametrize("valor", [0, 366, "90", True, 1.5, -5])
def test_valor_invalido_se_rechaza_con_error_de_dominio_y_codigo(valor):
    with pytest.raises(SettingInvalido) as info:
        validar_settings({"booking_max_advance_days": valor})
    assert info.value.codigo == "anticipacion_maxima_invalida"
    assert "booking_max_advance_days" in str(info.value)


@pytest.mark.parametrize("valor", [1, 90, 365, None])
def test_valor_valido_o_nulo_pasa(valor):
    validar_settings({"booking_max_advance_days": valor})


def test_nulo_en_el_alta_se_rechaza():
    with pytest.raises(ValueError, match="booking_max_advance_days"):
        validar_ajustes_del_alta({"booking_max_advance_days": None})


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (30, 30),
        (30.0, 30),
        (1, 1),
        (365, 365),
        (365.0, 365),
        (0, 90),
        (366, 90),
        (30.5, 90),
        (-1, 90),
        (True, 90),
        (False, 90),
        (None, 90),
        ("45", 45),
        ("x", 90),
        ([], 90),
        ({}, 90),
        (float("inf"), 90),
        (float("nan"), 90),
        (10**30, 90),
    ],
)
def test_interpretar_de_json_da_lo_mismo_que_leer_el_texto_de_la_base(valor, esperado):
    assert lim.interpretar_de_json(valor, lim.ANTICIPACION_MAXIMA_DIAS) == esperado


# --- el borde del último día reservable (única regla, la usan el bot y la web) -----------------------------------

AHORA = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)  # noqa: UP017  (09:00 del 05/10 en Buenos Aires)


def test_el_ultimo_dia_reservable_es_hoy_mas_los_dias_del_negocio():
    assert lim.ultimo_dia_reservable(date(2026, 10, 5), 3) == date(2026, 10, 8)
    assert lim.ultimo_dia_reservable(date(2026, 12, 30), 5) == date(2027, 1, 4)


@pytest.mark.parametrize(
    ("inicio", "supera"),
    [
        (AHORA, False),
        (datetime(2026, 10, 8, 0, 0, tzinfo=ZONA_HORARIA), False),
        (datetime(2026, 10, 8, 18, 0, tzinfo=ZONA_HORARIA), False),  # a cualquier hora del último día
        (datetime(2026, 10, 8, 23, 59, 59, tzinfo=ZONA_HORARIA), False),
        (datetime(2026, 10, 9, 0, 0, tzinfo=ZONA_HORARIA), True),  # el primer instante del día siguiente
        (datetime(2026, 10, 9, 3, 0, tzinfo=timezone.utc), True),  # lo mismo, escrito en UTC  # noqa: UP017
        (datetime(2026, 10, 9, 2, 59, tzinfo=timezone.utc), False),  # noqa: UP017
        (datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc), True),  # noqa: UP017
    ],
)
def test_la_regla_es_por_dia_del_calendario_del_negocio_no_por_instante(inicio, supera):
    assert lim.supera_anticipacion_maxima(inicio, AHORA, 3) is supera


def test_de_noche_el_dia_del_negocio_no_es_el_de_utc():
    ahora = datetime(2026, 10, 6, 1, 30, tzinfo=timezone.utc)  # noqa: UP017  (22:30 del 05/10 en Buenos Aires)
    assert not lim.supera_anticipacion_maxima(datetime(2026, 10, 6, 23, 0, tzinfo=ZONA_HORARIA), ahora, 1)
    assert lim.supera_anticipacion_maxima(datetime(2026, 10, 7, 0, 0, tzinfo=ZONA_HORARIA), ahora, 1)
