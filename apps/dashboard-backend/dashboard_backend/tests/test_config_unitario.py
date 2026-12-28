"""Configuración por entorno: falla al arrancar, no por request, y nunca admite la service_role."""

import secrets

import pytest
from turnos_proteccion_login import ConfigIp

from dashboard_backend.config import Config, ConfigInvalida

BASE = {
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
    "DASHBOARD_DATABASE_URL": f"postgresql://dashboard_service:x@localhost/postgres?sslmode=verify-full&sslrootcert={__file__}",
    "SUPABASE_URL": "https://proyecto.supabase.co",
    "SUPABASE_ANON_KEY": "anon-de-prueba",
    "DASHBOARD_ORIGIN": "https://panel.ejemplo.test",
    "RESEND_API_KEY": "resend-de-prueba",
    "EMAIL_REMITENTE": "Agendemos <no-responder@agendemos.ar>",
}


def test_desde_entorno_valido_con_defaults_seguros():
    c = Config.desde_entorno(BASE)
    assert c.cookie_secure is True
    assert c.cookie_samesite == "strict"
    assert c.dashboard_origin == "https://panel.ejemplo.test"
    assert c.sentry_dsn is None


@pytest.mark.parametrize("faltante", [k for k in BASE if k not in ("RESEND_API_KEY", "EMAIL_REMITENTE")])
def test_falta_una_variable_obligatoria(faltante):
    entorno = {k: v for k, v in BASE.items() if k != faltante}
    with pytest.raises(ConfigInvalida, match=faltante):
        Config.desde_entorno(entorno)


@pytest.mark.parametrize("origen", ["*", "panel.ejemplo.test", "https://panel.ejemplo.test/ruta", "ftp://x.test"])
def test_el_origen_cors_debe_ser_un_unico_origen_explicito(origen):
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "DASHBOARD_ORIGIN": origen})


def test_origen_con_barra_final_se_normaliza():
    c = Config.desde_entorno({**BASE, "DASHBOARD_ORIGIN": "https://panel.ejemplo.test/"})
    assert c.dashboard_origin == "https://panel.ejemplo.test"


def test_supabase_url_http_solo_hacia_loopback():
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "SUPABASE_URL": "http://proyecto.supabase.co"})
    Config.desde_entorno({**BASE, "SUPABASE_URL": "http://127.0.0.1:54321"})


def test_samesite_none_no_se_admite():
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "COOKIE_SAMESITE": "none"})
    assert Config.desde_entorno({**BASE, "COOKIE_SAMESITE": "Lax"}).cookie_samesite == "lax"


def test_cookie_secure_se_apaga_solo_explicitamente():
    assert Config.desde_entorno({**BASE, "COOKIE_SECURE": "false"}).cookie_secure is False
    with pytest.raises(ConfigInvalida):
        Config.desde_entorno({**BASE, "COOKIE_SECURE": "quizas"})


def test_la_config_no_tiene_ni_lee_la_service_role():
    campos = set(Config.__dataclass_fields__)
    assert not any("service" in c for c in campos)
    c = Config.desde_entorno({**BASE, "SUPABASE_SERVICE_ROLE_KEY": "no-debe-usarse"})
    assert "no-debe-usarse" not in repr(c)


def test_repr_no_expone_secretos():
    c = Config.desde_entorno(BASE)
    assert "anon-de-prueba" not in repr(c)
    assert "dashboard_service:x" not in repr(c)


def test_proteccion_de_login_defaults_y_variables():
    c = Config.desde_entorno(BASE)
    assert (c.login_limites.por_ip, c.login_limites.por_email, c.login_limites.ventana_seg) == (20, 5, 900)
    assert c.turnstile_secret == ""
    c = Config.desde_entorno(
        {**BASE, "LOGIN_LIMITE_IP": "7", "LOGIN_LIMITE_EMAIL": "3", "LOGIN_VENTANA_SEG": "60",
         "TURNSTILE_SECRET_KEY": " clave ", "LOGIN_IP_HEADER": "CF-Connecting-IP"}
    )  # fmt: skip
    assert (c.login_limites.por_ip, c.login_limites.por_email, c.login_limites.ventana_seg) == (7, 3, 60)
    assert c.turnstile_secret == "clave"
    assert "clave" not in repr(c)


@pytest.mark.parametrize(
    ("variable", "valor"),
    [
        ("LOGIN_LIMITE_IP", "0"),
        ("LOGIN_LIMITE_EMAIL", "0"),
        ("LOGIN_LIMITE_EMAIL", "-1"),
        ("LOGIN_VENTANA_SEG", "0"),
        ("LOGIN_LIMITE_IP", "muchos"),
        ("LOGIN_PROXIES_CONFIABLES", "0"),
        ("LOGIN_IP_HEADER", "X-Real-IP"),
    ],
)
def test_proteccion_de_login_rechaza_valores_invalidos(variable, valor):
    with pytest.raises(ConfigInvalida, match=variable):
        Config.desde_entorno({**BASE, variable: valor})


def test_config_arma_la_config_de_ip():
    assert Config.desde_entorno(BASE).config_ip == ConfigIp()
    c = Config.desde_entorno({**BASE, "LOGIN_IP_HEADER": "X-Forwarded-For", "LOGIN_PROXIES_CONFIABLES": "2"})
    assert c.config_ip == ConfigIp(header="x-forwarded-for", proxies_confiables=2)


def test_la_ventana_de_reautenticacion_por_defecto_es_de_300_segundos():
    assert Config.desde_entorno(BASE).reautenticacion_totp_seg == 300
    assert Config.desde_entorno({**BASE, "REAUTENTICACION_TOTP_SEG": ""}).reautenticacion_totp_seg == 300


@pytest.mark.parametrize("valor", ["30", "300", "43200"])
def test_la_ventana_de_reautenticacion_acepta_los_bordes(valor):
    assert Config.desde_entorno({**BASE, "REAUTENTICACION_TOTP_SEG": valor}).reautenticacion_totp_seg == int(valor)


@pytest.mark.parametrize("valor", ["29", "43201", "0", "-5", "abc", "1.5"])
def test_una_ventana_de_reautenticacion_fuera_de_rango_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="REAUTENTICACION_TOTP_SEG"):
        Config.desde_entorno({**BASE, "REAUTENTICACION_TOTP_SEG": valor})


# --- Emails de la cuenta ------------------------------------------------------------------------------------------


def test_la_config_de_email_se_arma_con_la_clave_y_el_remitente_y_no_muestra_la_clave():
    c = Config.desde_entorno(BASE)
    assert c.email is not None and c.email.remitente == BASE["EMAIL_REMITENTE"]
    assert BASE["RESEND_API_KEY"] not in repr(c)


def test_en_desarrollo_las_dos_variables_de_email_pueden_faltar_juntas_pero_no_una_sola():
    sin_correo = {k: v for k, v in BASE.items() if k not in ("RESEND_API_KEY", "EMAIL_REMITENTE")}
    assert Config.desde_entorno(sin_correo).email is None
    with pytest.raises(ConfigInvalida, match="EMAIL_REMITENTE"):
        Config.desde_entorno({**sin_correo, "EMAIL_REMITENTE": BASE["EMAIL_REMITENTE"]})
    with pytest.raises(ConfigInvalida, match="EMAIL_REMITENTE"):
        Config.desde_entorno({**sin_correo, "RESEND_API_KEY": BASE["RESEND_API_KEY"]})


@pytest.mark.parametrize("faltante", ["RESEND_API_KEY", "EMAIL_REMITENTE"])
def test_en_produccion_las_dos_variables_de_email_son_obligatorias(faltante):
    entorno = {k: v for k, v in BASE.items() if k != faltante}
    with pytest.raises(ConfigInvalida, match=faltante):
        Config.desde_entorno(
            {
                **entorno,
                "RENDER": "true",
                "TURNSTILE_SECRET_KEY": "0x-prueba",
                "SESION_ACTIVIDAD_CLAVE": secrets.token_urlsafe(32),
                "DASHBOARD_CLAVE_HMAC": secrets.token_urlsafe(32),
            }
        )


@pytest.mark.parametrize(
    "remitente", ["alguien@otro-dominio.test", "sin-arroba", "Nombre <x@otro.test>", "a b@agendemos.ar"]
)
def test_el_remitente_tiene_que_ser_del_dominio_del_producto(remitente):
    with pytest.raises(ConfigInvalida, match="EMAIL_REMITENTE") as error:
        Config.desde_entorno({**BASE, "EMAIL_REMITENTE": remitente})
    assert BASE["RESEND_API_KEY"] not in str(error.value)


ENTORNO_PRODUCCION = {
    **BASE,
    "RENDER": "true",
    "SESION_ACTIVIDAD_CLAVE": secrets.token_urlsafe(32),
    "DASHBOARD_CLAVE_HMAC": secrets.token_urlsafe(32),
}


@pytest.mark.parametrize("valor", [None, "", "   "])
def test_en_produccion_la_clave_de_turnstile_es_obligatoria(valor):
    entorno = {k: v for k, v in ENTORNO_PRODUCCION.items() if k != "TURNSTILE_SECRET_KEY"}
    if valor is not None:
        entorno["TURNSTILE_SECRET_KEY"] = valor
    with pytest.raises(ConfigInvalida, match="TURNSTILE_SECRET_KEY"):
        Config.desde_entorno(entorno)


def test_en_produccion_con_la_clave_de_turnstile_arranca_y_espera_el_hostname_del_origen():
    c = Config.desde_entorno({**ENTORNO_PRODUCCION, "TURNSTILE_SECRET_KEY": "0x-secreta"})
    assert c.turnstile_secret == "0x-secreta"
    assert c.turnstile_hostname == "panel.ejemplo.test"


def test_en_desarrollo_la_clave_de_turnstile_sigue_siendo_opcional_y_no_se_compara_el_hostname():
    c = Config.desde_entorno(BASE)
    assert c.turnstile_secret == ""
    assert c.turnstile_hostname == ""
