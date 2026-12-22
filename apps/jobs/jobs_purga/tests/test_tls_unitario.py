"""El job de purga se niega a arrancar si su URL de base no exige TLS (y nunca la imprime)."""

import pytest
from turnos_config import ConfigInvalida

from jobs_purga import __main__ as principal

SECRETO = "clave-que-no-debe-salir"
URL = f"postgresql://purge_job:{SECRETO}@h:6543/postgres"


@pytest.fixture(autouse=True)
def _entorno(monkeypatch):
    for variable in ("PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO", "RENDER", "CALENDAR_OAUTH_ENTORNO"):
        monkeypatch.delenv(variable, raising=False)

    async def sin_pool(*args, **kwargs):
        raise AssertionError("no debe abrir el pool")

    monkeypatch.setattr(principal, "crear_pool", sin_pool)


@pytest.mark.parametrize("sufijo", ["", "?sslmode=disable"])
async def test_sin_tls_no_arranca_ni_abre_el_pool(monkeypatch, sufijo):
    monkeypatch.setenv("PURGE_DATABASE_URL", URL + sufijo)
    with pytest.raises(ConfigInvalida, match="PURGE_DATABASE_URL") as error:
        await principal._correr()
    assert SECRETO not in str(error.value)


async def test_con_sslmode_require_llega_a_abrir_el_pool(monkeypatch):
    class Borrador:
        async def cerrar(self):
            pass

    async def pool_roto(dsn, **kwargs):
        raise ConnectionError("sin base")

    monkeypatch.setenv("PURGE_DATABASE_URL", URL + "?sslmode=require")
    monkeypatch.setenv("SUPABASE_URL", "https://proy.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "valor-de-prueba")
    monkeypatch.setattr(principal, "config_google_desde_entorno", lambda: None)
    monkeypatch.setattr(principal, "borrador_desde_entorno", lambda entorno: Borrador())
    monkeypatch.setattr(principal, "crear_pool", pool_roto)
    with pytest.raises(ConnectionError):
        await principal._correr()


async def test_la_excepcion_de_desarrollo_no_rige_en_produccion(monkeypatch):
    monkeypatch.setenv("PURGE_DATABASE_URL", URL)
    monkeypatch.setenv("PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO", "1")
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(ConfigInvalida, match="PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO"):
        await principal._correr()
