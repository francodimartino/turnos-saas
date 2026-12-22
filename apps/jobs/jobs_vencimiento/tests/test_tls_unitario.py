"""El job de vencimiento se niega a arrancar si su URL de base no exige TLS (y nunca la imprime)."""

import pytest

from jobs_vencimiento import __main__ as principal

SECRETO = "clave-que-no-debe-salir"
URL = f"postgresql://scheduler_job:{SECRETO}@h:6543/postgres"


@pytest.fixture(autouse=True)
def _entorno(monkeypatch):
    for variable in ("PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO", "RENDER", "CALENDAR_OAUTH_ENTORNO", "SENTRY_DSN"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(principal, "iniciar_sentry", lambda *a, **k: None)
    llamadas = []

    def sin_correr(coroutine, *a, **k):
        llamadas.append(1)
        coroutine.close()
        raise AssertionError("no debe correr el job")

    monkeypatch.setattr(principal.asyncio, "run", sin_correr)
    return llamadas


@pytest.mark.parametrize("sufijo", ["", "?sslmode=disable"])
def test_sin_tls_sale_con_error_sin_correr_y_sin_imprimir_la_url(monkeypatch, capsys, _entorno, sufijo):
    monkeypatch.setenv("SCHEDULER_DATABASE_URL", URL + sufijo)
    assert principal.main() == 1
    assert _entorno == []
    salida = capsys.readouterr().out
    assert "SCHEDULER_DATABASE_URL" in salida
    assert SECRETO not in salida


def test_con_sslmode_require_llega_a_correr_el_job(monkeypatch, _entorno):
    monkeypatch.setenv("SCHEDULER_DATABASE_URL", URL + "?sslmode=require")
    principal.main()
    assert _entorno == [1]


def test_la_excepcion_de_desarrollo_no_rige_en_produccion(monkeypatch, _entorno, capsys):
    monkeypatch.setenv("SCHEDULER_DATABASE_URL", URL)
    monkeypatch.setenv("PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO", "1")
    monkeypatch.setenv("RENDER", "true")
    assert principal.main() == 1
    assert _entorno == []
    assert "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO" in capsys.readouterr().out
