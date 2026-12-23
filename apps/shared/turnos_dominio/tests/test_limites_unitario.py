"""Anticipación máxima por negocio: regla, lectura única y rechazo con código (sin base)."""

import asyncio
import uuid

import pytest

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
    ],
)
def test_interpretar_respeta_bordes_y_cae_al_default(valor, esperado):
    assert lim.interpretar(valor, lim.ANTICIPACION_MAXIMA_DIAS) == esperado


class _ConexionFalsa:
    def __init__(self, valor):
        self.valor = valor
        self.llamadas = []

    async def fetchval(self, sql, *args):
        self.llamadas.append((sql, args))
        return self.valor


@pytest.mark.parametrize(("crudo", "esperado"), [("30", 30), (None, 90), ("basura", 90), ("366", 90)])
def test_lectura_unica_por_negocio(crudo, esperado):
    conn = _ConexionFalsa(crudo)
    tenant = uuid.uuid4()
    assert asyncio.run(lim.anticipacion_maxima_dias(conn, tenant)) == esperado
    assert conn.llamadas == [(lim.SQL_ANTICIPACION_MAXIMA, (tenant,))]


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
