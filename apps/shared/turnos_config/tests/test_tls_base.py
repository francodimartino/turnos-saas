"""La conexión a la base exige TLS, salvo la excepción explícita de desarrollo (nunca en producción)."""

import pytest

from turnos_config import ConfigInvalida, exigir_tls_en_dsn
from turnos_config.tls_base import VARIABLE_EXCEPCION

BASE = "postgresql://rol.ref:clave-secreta@host.pooler.supabase.com:6543/postgres"


@pytest.mark.parametrize("modo", ["require", "verify-ca", "verify-full"])
def test_acepta_los_modos_que_exigen_tls(modo):
    dsn = f"{BASE}?sslmode={modo}"
    assert exigir_tls_en_dsn(dsn, "X_DATABASE_URL", {}) == dsn


def test_acepta_sslmode_junto_a_otros_parametros():
    dsn = f"{BASE}?application_name=app&sslmode=require"
    assert exigir_tls_en_dsn(dsn, "X_DATABASE_URL", {}) == dsn


@pytest.mark.parametrize(
    "sufijo",
    [
        "",
        "?sslmode=disable",
        "?sslmode=allow",
        "?sslmode=prefer",
        "?sslmode=",
        "?sslmode=REQUIRE",
        "?sslmode=require&sslmode=disable",
        "?sslmode=disable&sslmode=require",
        "?sslmode=require&sslmode=require",
        "?ssl=false",
        "?ssl=require",
        "?application_name=sslmode=require",
        "?sslmode=requirex",
    ],
)
def test_rechaza_lo_que_no_exige_tls(sufijo):
    with pytest.raises(ConfigInvalida) as error:
        exigir_tls_en_dsn(BASE + sufijo, "X_DATABASE_URL", {})
    mensaje = str(error.value)
    assert "X_DATABASE_URL" in mensaje
    assert "sslmode=require" in mensaje
    assert "clave-secreta" not in mensaje
    assert "supabase.com" not in mensaje


def test_el_mensaje_nunca_lleva_la_url_ni_con_sslmode_disable():
    with pytest.raises(ConfigInvalida) as error:
        exigir_tls_en_dsn(BASE + "?sslmode=disable", "X_DATABASE_URL", {})
    assert "clave-secreta" not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


def test_un_dsn_vacio_o_ilegible_es_un_error_de_configuracion_sin_valor():
    for dsn in ("", "   ", "no-es-una-url", "postgresql://[mal:6543/x?sslmode=require"):
        with pytest.raises(ConfigInvalida) as error:
            exigir_tls_en_dsn(dsn, "X_DATABASE_URL", {})
        assert "X_DATABASE_URL" in str(error.value)


def test_la_excepcion_de_desarrollo_permite_una_url_sin_tls():
    entorno = {VARIABLE_EXCEPCION: "1"}
    assert exigir_tls_en_dsn(BASE, "X_DATABASE_URL", entorno) == BASE
    assert exigir_tls_en_dsn(BASE + "?sslmode=disable", "X_DATABASE_URL", entorno) == BASE + "?sslmode=disable"


@pytest.mark.parametrize("valor", ["", "0", "true", "si", "yes", "2", " 1 x"])
def test_solo_el_valor_exacto_activa_la_excepcion(valor):
    with pytest.raises(ConfigInvalida):
        exigir_tls_en_dsn(BASE, "X_DATABASE_URL", {VARIABLE_EXCEPCION: valor})


@pytest.mark.parametrize(
    "produccion",
    [{"RENDER": "true"}, {"RENDER": "1"}, {"CALENDAR_OAUTH_ENTORNO": "produccion"}],
)
def test_la_excepcion_se_rechaza_en_produccion_aunque_la_url_ya_exija_tls(produccion):
    entorno = {VARIABLE_EXCEPCION: "1", **produccion}
    for dsn in (BASE, BASE + "?sslmode=require"):
        with pytest.raises(ConfigInvalida) as error:
            exigir_tls_en_dsn(dsn, "X_DATABASE_URL", entorno)
        assert VARIABLE_EXCEPCION in str(error.value)


def test_en_produccion_sin_excepcion_una_url_con_tls_sigue_andando():
    dsn = BASE + "?sslmode=require"
    assert exigir_tls_en_dsn(dsn, "X_DATABASE_URL", {"RENDER": "true"}) == dsn


def test_desarrollo_explicito_no_se_toma_por_produccion():
    entorno = {VARIABLE_EXCEPCION: "1", "CALENDAR_OAUTH_ENTORNO": "desarrollo"}
    assert exigir_tls_en_dsn(BASE, "X_DATABASE_URL", entorno) == BASE
