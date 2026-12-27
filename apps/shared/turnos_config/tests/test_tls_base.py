"""La conexión a la base exige TLS, salvo la excepción explícita de desarrollo (nunca en producción)."""

import pytest

from turnos_config import ConfigInvalida, exigir_tls_en_dsn
from turnos_config.tls_base import VARIABLE_EXCEPCION

SECRETO = "clave-secreta"
BASE = f"postgresql://rol.ref:{SECRETO}@host.pooler.supabase.com:6543/postgres"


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
    assert SECRETO not in mensaje
    assert "supabase.com" not in mensaje


def test_el_mensaje_nunca_lleva_la_url_ni_con_sslmode_disable():
    with pytest.raises(ConfigInvalida) as error:
        exigir_tls_en_dsn(BASE + "?sslmode=disable", "X_DATABASE_URL", {})
    assert SECRETO not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__context__ is None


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
        mensaje = str(error.value)
        assert VARIABLE_EXCEPCION in mensaje
        assert "sslmode=verify-full" in mensaje and "sslrootcert" in mensaje
        assert "sslmode=require" not in mensaje


PRODUCCION = {"RENDER": "true"}


def test_en_produccion_verify_full_con_la_ca_existente_arranca(tmp_path):
    ca = tmp_path / "ca.crt"
    ca.write_text("certificado")
    dsn = f"{BASE}?sslmode=verify-full&sslrootcert={ca}"
    assert exigir_tls_en_dsn(dsn, "X_DATABASE_URL", PRODUCCION) == dsn


@pytest.mark.parametrize(
    "sufijo",
    [
        "?sslmode=require",
        "?sslmode=verify-ca&sslrootcert={ca}",
        "?sslmode=verify-full",
        "?sslmode=verify-full&sslrootcert=",
        "?sslmode=verify-full&sslrootcert={ausente}",
        "?sslmode=require&sslrootcert={ca}",
        "?sslmode=verify-full&sslrootcert={ca}&sslrootcert={ca}",
    ],
)
def test_en_produccion_rechaza_lo_que_no_verifica_el_certificado(tmp_path, sufijo):
    ca = tmp_path / "ca.crt"
    ca.write_text("certificado")
    dsn = BASE + sufijo.format(ca=ca, ausente=tmp_path / "no-existe.crt")
    with pytest.raises(ConfigInvalida) as error:
        exigir_tls_en_dsn(dsn, "X_DATABASE_URL", PRODUCCION)
    mensaje = str(error.value)
    assert "verify-full" in mensaje
    assert "X_DATABASE_URL" in mensaje
    assert SECRETO not in mensaje


def test_la_marca_explicita_de_produccion_tambien_exige_verificar():
    with pytest.raises(ConfigInvalida):
        exigir_tls_en_dsn(BASE + "?sslmode=require", "X_DATABASE_URL", {"CALENDAR_OAUTH_ENTORNO": "produccion"})


def test_fuera_de_produccion_require_sigue_andando():
    dsn = BASE + "?sslmode=require"
    assert exigir_tls_en_dsn(dsn, "X_DATABASE_URL", {}) == dsn


def test_desarrollo_explicito_no_se_toma_por_produccion():
    entorno = {VARIABLE_EXCEPCION: "1", "CALENDAR_OAUTH_ENTORNO": "desarrollo"}
    assert exigir_tls_en_dsn(BASE, "X_DATABASE_URL", entorno) == BASE


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]", "host.docker.internal", "LOCALHOST"])
def test_con_verificacion_exigida_la_excepcion_vale_solo_para_una_base_local(host):
    dsn = f"postgresql://u:{SECRETO}@{host}:54322/postgres"
    entorno = {VARIABLE_EXCEPCION: "1"}
    assert exigir_tls_en_dsn(dsn, "X_DATABASE_URL", entorno, verificar_certificado=True) == dsn


@pytest.mark.parametrize("host", ["db.supabase.com", "localhost.evil.com", "10.0.0.5", "evil.com"])
def test_con_verificacion_exigida_la_excepcion_no_vale_para_un_host_remoto(host):
    dsn = f"postgresql://u:{SECRETO}@{host}:5432/postgres"
    with pytest.raises(ConfigInvalida) as error:
        exigir_tls_en_dsn(dsn, "X_DATABASE_URL", {VARIABLE_EXCEPCION: "1"}, verificar_certificado=True)
    assert SECRETO not in str(error.value)


def test_con_verificacion_exigida_una_base_local_sin_la_excepcion_se_rechaza():
    with pytest.raises(ConfigInvalida):
        exigir_tls_en_dsn("postgresql://u:x@localhost/db", "X_DATABASE_URL", {}, verificar_certificado=True)
