"""El bot se niega a arrancar si su URL de base no exige TLS."""

import pytest

from turnos_bot.config import ConfiguracionInvalida, dsn_desde_entorno

SECRETO = "clave-que-no-debe-salir"
URL = f"postgresql://bot_service:{SECRETO}@h:6543/postgres"


@pytest.mark.parametrize("sufijo", ["", "?sslmode=disable"])
def test_sin_tls_no_arranca_y_el_mensaje_no_lleva_la_url(sufijo):
    with pytest.raises(ConfiguracionInvalida, match="BOT_DATABASE_URL") as error:
        dsn_desde_entorno({"BOT_DATABASE_URL": URL + sufijo})
    assert SECRETO not in str(error.value)


def test_con_sslmode_require_arranca():
    assert dsn_desde_entorno({"BOT_DATABASE_URL": URL + "?sslmode=require"}).endswith("sslmode=require")


def test_la_excepcion_de_desarrollo_permite_la_base_local_y_no_rige_en_produccion():
    local = {"BOT_DATABASE_URL": URL, "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1"}
    assert dsn_desde_entorno(local) == URL
    with pytest.raises(ConfiguracionInvalida, match="PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO"):
        dsn_desde_entorno({**local, "RENDER": "true"})
