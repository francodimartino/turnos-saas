import secrets

import pytest

from admin_backend.config import Config, ConfigInvalida

BASE = {
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
    "ADMIN_DATABASE_URL": f"postgresql://x@localhost/db?sslmode=verify-full&sslrootcert={__file__}",
    "SUPABASE_URL": "https://p.supabase.test",
    "SUPABASE_ANON_KEY": "anon",
    "ADMIN_ORIGIN": "https://admin.ejemplo.test",
    "ADMIN_READONLY_DATABASE_URL": f"postgresql://ro@localhost/db?sslmode=verify-full&sslrootcert={__file__}",
}


def test_config_minima_con_defectos_seguros():
    c = Config.desde_entorno(BASE)
    assert c.cookie_secure is True and c.cookie_samesite == "strict"
    assert c.sentry_dsn is None


@pytest.mark.parametrize("falta", list(BASE))
def test_falta_variable_obligatoria(falta):
    entorno = {k: v for k, v in BASE.items() if k != falta}
    with pytest.raises(ConfigInvalida, match=falta):
        Config.desde_entorno(entorno)


def test_supabase_http_solo_hacia_loopback():
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "SUPABASE_URL": "http://p.supabase.test"})
    Config.desde_entorno({**BASE, "SUPABASE_URL": "http://127.0.0.1:54321"})


def test_origen_con_ruta_o_comodin_se_rechaza():
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "ADMIN_ORIGIN": "https://admin.ejemplo.test/x"})


def test_samesite_none_no_se_admite():
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "COOKIE_SAMESITE": "none"})


def test_la_service_role_no_forma_parte_de_la_config():
    c = Config.desde_entorno({**BASE, "SUPABASE_SERVICE_ROLE_KEY": "secreto-service"})
    assert "secreto-service" not in repr(c)
    assert not hasattr(c, "supabase_service_role_key")


def test_url_de_solo_lectura_va_aparte_y_no_se_muestra_en_el_repr():
    c = Config.desde_entorno(
        {**BASE, "ADMIN_READONLY_DATABASE_URL": "postgresql://ro:clave-ro@localhost/db?sslmode=require"}
    )
    assert c.readonly_database_url == "postgresql://ro:clave-ro@localhost/db?sslmode=require"
    assert c.readonly_database_url != c.database_url
    assert "clave-ro" not in repr(c)


def test_el_email_de_los_avisos_es_opcional_y_se_arma_con_la_clave_y_el_remitente():
    assert Config.desde_entorno(BASE).email is None
    c = Config.desde_entorno(
        {**BASE, "RESEND_API_KEY": "re_clave", "EMAIL_REMITENTE": "Agendemos <avisos@agendemos.ar>"}
    )
    assert c.email is not None and c.email.remitente == "Agendemos <avisos@agendemos.ar>"
    assert "re_clave" not in repr(c)


@pytest.mark.parametrize(
    "extra",
    [
        {"RESEND_API_KEY": "re_clave"},
        {"EMAIL_REMITENTE": "avisos@agendemos.ar"},
        {"RESEND_API_KEY": "re_clave", "EMAIL_REMITENTE": "x@otro.com"},
    ],
)
def test_el_email_a_medias_o_con_un_remitente_ajeno_no_arranca(extra):
    with pytest.raises(ConfigInvalida, match="RESEND_API_KEY|EMAIL_REMITENTE"):
        Config.desde_entorno({**BASE, **extra})


ENTORNO_PRODUCCION = {
    **BASE,
    "RENDER": "true",
    "SESION_ACTIVIDAD_CLAVE": secrets.token_urlsafe(32),
    "ADMIN_CLAVE_HMAC": secrets.token_urlsafe(32),
    "RESEND_API_KEY": "re_clave",
    "EMAIL_REMITENTE": "avisos@agendemos.ar",
}


@pytest.mark.parametrize("falta", ["RESEND_API_KEY", "EMAIL_REMITENTE"])
def test_en_produccion_el_email_de_los_avisos_es_obligatorio(falta):
    entorno = {k: v for k, v in ENTORNO_PRODUCCION.items() if k != falta} | {"TURNSTILE_SECRET_KEY": "0x-secreta"}
    with pytest.raises(ConfigInvalida, match=falta):
        Config.desde_entorno(entorno)
    with pytest.raises(ConfigInvalida, match=falta):
        Config.desde_entorno({**entorno, falta: "   "})


def test_en_produccion_sin_ninguna_de_las_dos_variables_del_email_no_arranca():
    entorno = {k: v for k, v in ENTORNO_PRODUCCION.items() if k not in ("RESEND_API_KEY", "EMAIL_REMITENTE")}
    with pytest.raises(ConfigInvalida, match="RESEND_API_KEY"):
        Config.desde_entorno({**entorno, "TURNSTILE_SECRET_KEY": "0x-secreta"})


def test_en_produccion_con_el_email_completo_arranca():
    assert Config.desde_entorno({**ENTORNO_PRODUCCION, "TURNSTILE_SECRET_KEY": "0x-s"}).email is not None


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_en_produccion_la_clave_de_turnstile_es_obligatoria(valor):
    entorno = dict(ENTORNO_PRODUCCION)
    if valor is not None:
        entorno["TURNSTILE_SECRET_KEY"] = valor
    with pytest.raises(ConfigInvalida, match="TURNSTILE_SECRET_KEY"):
        Config.desde_entorno(entorno)


def test_en_produccion_con_la_clave_de_turnstile_arranca_y_espera_el_hostname_del_origen():
    c = Config.desde_entorno({**ENTORNO_PRODUCCION, "TURNSTILE_SECRET_KEY": "0x-secreta"})
    assert c.turnstile_secret_key == "0x-secreta"
    assert c.turnstile_hostname == "admin.ejemplo.test"


def test_en_desarrollo_la_clave_de_turnstile_sigue_siendo_opcional_y_no_se_compara_el_hostname():
    c = Config.desde_entorno(BASE)
    assert c.turnstile_secret_key == ""
    assert c.turnstile_hostname == ""
