"""El enviador se niega a arrancar si su URL de base no exige TLS."""

import pytest
from turnos_config import ConfigInvalida

from enviador_app.config import Config
from enviador_app.tests.test_config import BASE

SECRETO = "clave-que-no-debe-salir"
URL = f"postgresql://enviador:{SECRETO}@h:6543/postgres"


@pytest.mark.parametrize("sufijo", ["", "?sslmode=disable"])
def test_sin_tls_no_arranca_y_el_mensaje_no_lleva_la_url(sufijo):
    with pytest.raises(ConfigInvalida, match="ENVIADOR_DATABASE_URL") as error:
        Config.desde_entorno({**BASE, "ENVIADOR_DATABASE_URL": URL + sufijo})
    assert SECRETO not in str(error.value)


def test_con_sslmode_require_arranca():
    Config.desde_entorno({**BASE, "ENVIADOR_DATABASE_URL": URL + "?sslmode=require"})


def test_la_excepcion_de_desarrollo_permite_la_base_local_y_no_rige_en_produccion():
    local = {**BASE, "ENVIADOR_DATABASE_URL": URL}
    Config.desde_entorno({**local, "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1"})
    with pytest.raises(ConfigInvalida, match="PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO"):
        Config.desde_entorno({**local, "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1", "RENDER": "true"})
