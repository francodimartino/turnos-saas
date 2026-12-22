"""El admin-backend se niega a arrancar si alguna de sus dos URLs de base no exige TLS."""

import pytest

from admin_backend.config import Config, ConfigInvalida
from admin_backend.tests.test_config_unitario import BASE

SECRETO = "clave-que-no-debe-salir"
URL = f"postgresql://platform_admin:{SECRETO}@h:6543/postgres"


@pytest.mark.parametrize("variable", ["ADMIN_DATABASE_URL", "ADMIN_READONLY_DATABASE_URL"])
@pytest.mark.parametrize("sufijo", ["", "?sslmode=disable"])
def test_sin_tls_no_arranca_y_el_mensaje_no_lleva_la_url(variable, sufijo):
    with pytest.raises(ConfigInvalida, match=variable) as error:
        Config.desde_entorno({**BASE, variable: URL + sufijo})
    assert SECRETO not in str(error.value)


@pytest.mark.parametrize("variable", ["ADMIN_DATABASE_URL", "ADMIN_READONLY_DATABASE_URL"])
def test_con_sslmode_require_arranca(variable):
    Config.desde_entorno({**BASE, variable: URL + "?sslmode=require"})


def test_la_excepcion_de_desarrollo_permite_la_base_local_y_no_rige_en_produccion():
    local = {**BASE, "ADMIN_DATABASE_URL": URL, "ADMIN_READONLY_DATABASE_URL": URL}
    Config.desde_entorno({**local, "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1"})
    with pytest.raises(ConfigInvalida, match="PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO"):
        Config.desde_entorno({**local, "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO": "1", "RENDER": "true"})
