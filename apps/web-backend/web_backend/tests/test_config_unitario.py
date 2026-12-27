"""La configuración se lee y se valida al arrancar: lo que falta o es inseguro impide arrancar."""

import dataclasses
import secrets
from pathlib import Path

import pytest

from web_backend.config import Config, ConfigInvalida

# Valores generados en cada corrida: no son credenciales.
CLAVE_HMAC = secrets.token_hex(24)
CLAVE_EMAIL = "re_" + secrets.token_hex(12)
CLAVE_TURNSTILE = "0x" + secrets.token_hex(12)

BASE = {
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
    "WEB_DATABASE_URL": f"postgresql://web_reservas@127.0.0.1/db?sslmode=verify-full&sslrootcert={__file__}",
    "WEB_ORIGIN": "https://agendemos.ar",
    "WEB_CLAVE_HMAC": CLAVE_HMAC,
    "TURNSTILE_SECRET_KEY": CLAVE_TURNSTILE,
    "RESEND_API_KEY": CLAVE_EMAIL,
    "EMAIL_REMITENTE": "Agendemos <no-responder@agendemos.ar>",
    "LOGIN_IP_HEADER": "CF-Connecting-IP",
}
LOCAL = {"WEB_ORIGIN": "http://localhost:5175", "TURNSTILE_SECRET_KEY": None, "LOGIN_IP_HEADER": None}


def entorno(**cambios):
    e = dict(BASE)
    e.update(cambios)
    return {k: v for k, v in e.items() if v is not None}


def test_configuracion_minima_valida():
    c = Config.desde_entorno(entorno())
    assert c.web_origin == "https://agendemos.ar"
    assert c.sentry_dsn is None and c.supabase_url is None
    assert c.statement_cache_size is None


@pytest.mark.parametrize(
    "variable",
    ["WEB_DATABASE_URL", "WEB_ORIGIN", "WEB_CLAVE_HMAC", "RESEND_API_KEY", "EMAIL_REMITENTE", "TURNSTILE_SECRET_KEY"],
)
def test_falta_una_variable_obligatoria_y_el_error_la_nombra(variable):
    with pytest.raises(ConfigInvalida, match=variable):
        Config.desde_entorno(entorno(**{variable: None}))


@pytest.mark.parametrize(
    "origen",
    [
        "*",
        "https://*.agendemos.ar",
        "https://agendemos.ar/ruta",
        "https://agendemos.ar?x=1",
        "agendemos.ar",
        "ftp://agendemos.ar",
        "http://agendemos.ar",  # http solo hacia una máquina local
        "https://a.test,https://b.test",
    ],
)
def test_el_origen_unico_rechaza_comodines_rutas_y_http_remoto(origen):
    with pytest.raises(ConfigInvalida, match="WEB_ORIGIN"):
        Config.desde_entorno(entorno(WEB_ORIGIN=origen))


@pytest.mark.parametrize("origen", ["http://localhost:5173", "http://127.0.0.1:5173", "https://agendemos.ar/"])
def test_el_origen_admite_http_hacia_loopback_y_se_normaliza(origen):
    c = Config.desde_entorno(entorno(WEB_ORIGIN=origen))
    assert c.web_origin == origen.rstrip("/")


def test_la_url_del_proyecto_es_opcional_y_se_normaliza():
    assert Config.desde_entorno(entorno()).supabase_url is None
    c = Config.desde_entorno(entorno(SUPABASE_URL="https://x.supabase.co/"))
    assert c.supabase_url == "https://x.supabase.co"


@pytest.mark.parametrize(
    "url",
    [
        "http://x.supabase.co",
        "ftp://x.supabase.co",
        "https://usuario:clave@x.supabase.co",
        "https://usuario@x.supabase.co",
        "https://x.supabase.co?a=1",
        "https://x.supabase.co#f",
        "x.supabase.co",
    ],
)
def test_la_url_del_proyecto_insegura_impide_arrancar(url):
    with pytest.raises(ConfigInvalida, match="SUPABASE_URL"):
        Config.desde_entorno(entorno(SUPABASE_URL=url))


def test_el_servicio_no_lee_ninguna_variable_con_clave_de_storage():
    """Lo que `config.py` y `main.py` leen del entorno: nada con KEY, SECRET, SERVICE_ROLE ni TOKEN."""
    import ast

    leidas: set[str] = set()
    for archivo in ("config.py", "main.py"):
        ruta = Path(__file__).resolve().parent.parent / archivo
        for nodo in ast.walk(ast.parse(ruta.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str) and nodo.value.isupper():
                leidas.add(nodo.value)
    assert {"WEB_DATABASE_URL", "WEB_ORIGIN", "SUPABASE_URL"} <= leidas
    # Los únicos secretos del servicio son los del acceso por código: captcha, envío del email y clave de los hashes.
    permitidas = {"TURNSTILE_SECRET_KEY", "RESEND_API_KEY"}
    prohibidas = [v for v in leidas if any(m in v for m in ("KEY", "SECRET", "SERVICE_ROLE", "TOKEN", "PASSWORD"))]
    assert set(prohibidas) == permitidas
    assert not any(f.name.endswith("key") for f in dataclasses.fields(Config))
    assert not any(v.startswith("SUPABASE_") and v != "SUPABASE_URL" for v in leidas)


def test_una_clave_de_storage_en_el_entorno_se_ignora():
    c = Config.desde_entorno(
        entorno(SUPABASE_SERVICE_ROLE_KEY="clave-de-storage", SUPABASE_URL="https://x.supabase.co")
    )
    assert "clave-de-storage" not in repr(c) and not hasattr(c, "supabase_service_key")


@pytest.mark.parametrize("variable", ["DB_STATEMENT_CACHE_SIZE", "HTTP_MAX_BODY_BYTES"])
@pytest.mark.parametrize("valor", ["abc", "-1", "1.5"])
def test_numeros_invalidos_impiden_arrancar(variable, valor):
    with pytest.raises(ConfigInvalida, match=variable):
        Config.desde_entorno(entorno(**{variable: valor}))


def test_limite_de_body_tiene_un_tope_chico_por_defecto_y_cero_no_vale():
    assert Config.desde_entorno(entorno()).max_body_bytes == 16384
    assert Config.desde_entorno(entorno(HTTP_MAX_BODY_BYTES="2048")).max_body_bytes == 2048
    with pytest.raises(ConfigInvalida, match="HTTP_MAX_BODY_BYTES"):
        Config.desde_entorno(entorno(HTTP_MAX_BODY_BYTES="0"))


def test_los_secretos_no_salen_en_el_repr():
    c = Config.desde_entorno(
        entorno(
            SUPABASE_URL="https://x.supabase.co",
            SENTRY_DSN="https://abc@o1.ingest.sentry.io/1",
        )
    )
    texto = repr(c)
    for secreto in ("web_reservas@127.0.0.1", "abc@o1"):
        assert secreto not in texto


# --- Acceso por código --------------------------------------------------------------------------------------------


def test_los_valores_por_defecto_del_acceso():
    c = Config.desde_entorno(entorno())
    assert (c.limite_codigos_por_email, c.limite_codigos_por_ip) == (5, 20)
    assert c.ip.header == "cf-connecting-ip" and c.ip.proxies_confiables == 1
    assert c.turnstile_secret == CLAVE_TURNSTILE and c.clave_hmac == CLAVE_HMAC
    assert c.email.remitente == "Agendemos <no-responder@agendemos.ar>" and c.email.api_key == CLAVE_EMAIL


def test_los_topes_se_configuran_por_variable_de_entorno():
    c = Config.desde_entorno(entorno(CODIGOS_LIMITE_EMAIL_HORA="3", CODIGOS_LIMITE_IP_HORA="50"))
    assert (c.limite_codigos_por_email, c.limite_codigos_por_ip) == (3, 50)


@pytest.mark.parametrize("variable", ["CODIGOS_LIMITE_EMAIL_HORA", "CODIGOS_LIMITE_IP_HORA"])
@pytest.mark.parametrize("valor", ["abc", "0", "-2", "1.5", "1001"])
def test_un_tope_invalido_impide_arrancar(variable, valor):
    with pytest.raises(ConfigInvalida, match=variable):
        Config.desde_entorno(entorno(**{variable: valor}))


def test_los_topes_de_fallos_por_ip_tienen_defecto_y_se_configuran_por_variable_de_entorno():
    c = Config.desde_entorno(entorno())
    assert (c.limite_fallos_por_ip_codigo, c.limite_fallos_por_ip_hora) == (3, 20)
    c = Config.desde_entorno(entorno(CODIGO_LIMITE_FALLOS_IP="2", CODIGO_LIMITE_FALLOS_IP_HORA="50"))
    assert (c.limite_fallos_por_ip_codigo, c.limite_fallos_por_ip_hora) == (2, 50)


@pytest.mark.parametrize("valor", ["1", "4"])
def test_los_bordes_validos_del_tope_por_codigo(valor):
    assert Config.desde_entorno(entorno(CODIGO_LIMITE_FALLOS_IP=valor)).limite_fallos_por_ip_codigo == int(valor)


@pytest.mark.parametrize("valor", ["5", "6", "100", "0", "-1", "abc", "1.5"])
def test_un_tope_por_codigo_mayor_o_igual_a_los_intentos_del_codigo_o_invalido_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="CODIGO_LIMITE_FALLOS_IP"):
        Config.desde_entorno(entorno(CODIGO_LIMITE_FALLOS_IP=valor))


@pytest.mark.parametrize("valor", ["0", "-2", "abc", "1.5", "1001"])
def test_un_tope_por_hora_de_fallos_invalido_impide_arrancar(valor):
    with pytest.raises(ConfigInvalida, match="CODIGO_LIMITE_FALLOS_IP_HORA"):
        Config.desde_entorno(entorno(CODIGO_LIMITE_FALLOS_IP_HORA=valor))


@pytest.mark.parametrize("valor", ["1", "1000"])
def test_los_bordes_validos_del_tope_por_hora_de_fallos(valor):
    assert Config.desde_entorno(entorno(CODIGO_LIMITE_FALLOS_IP_HORA=valor)).limite_fallos_por_ip_hora == int(valor)


def test_el_tope_de_reservas_por_ip_tiene_su_defecto_y_se_configura():
    assert Config.desde_entorno(entorno()).limite_reservas_por_ip == 10
    assert Config.desde_entorno(entorno(RESERVAS_LIMITE_IP_HORA="25")).limite_reservas_por_ip == 25


@pytest.mark.parametrize("valor", ["abc", "0", "-2", "1.5", "1001", ""])
def test_un_tope_de_reservas_invalido_impide_arrancar(valor):
    if valor == "":
        assert Config.desde_entorno(entorno(RESERVAS_LIMITE_IP_HORA=valor)).limite_reservas_por_ip == 10
        return
    with pytest.raises(ConfigInvalida, match="RESERVAS_LIMITE_IP_HORA"):
        Config.desde_entorno(entorno(RESERVAS_LIMITE_IP_HORA=valor))


def test_la_clave_de_los_hashes_tiene_un_largo_minimo():
    with pytest.raises(ConfigInvalida, match="WEB_CLAVE_HMAC"):
        Config.desde_entorno(entorno(WEB_CLAVE_HMAC="x" * 31))
    assert Config.desde_entorno(entorno(WEB_CLAVE_HMAC="x" * 32)).clave_hmac == "x" * 32


@pytest.mark.parametrize(
    "remitente", ["a@gmail.com", "Nombre <a@gmail.com>", "sin-arroba", "a@agendemos.ar\nBcc: x@y.z"]
)
def test_el_remitente_tiene_que_ser_del_dominio_del_producto(remitente):
    with pytest.raises(ConfigInvalida, match="EMAIL_REMITENTE"):
        Config.desde_entorno(entorno(EMAIL_REMITENTE=remitente))


def test_el_encabezado_de_la_ip_y_los_proxies_se_validan():
    with pytest.raises(ConfigInvalida, match="LOGIN_IP_HEADER"):
        Config.desde_entorno(entorno(LOGIN_IP_HEADER="X-Real-IP"))
    c = Config.desde_entorno(entorno(LOGIN_IP_HEADER="X-Forwarded-For", LOGIN_PROXIES_CONFIABLES="2"))
    assert (c.ip.header, c.ip.proxies_confiables) == ("x-forwarded-for", 2)
    with pytest.raises(ConfigInvalida, match="LOGIN_PROXIES_CONFIABLES"):
        Config.desde_entorno(entorno(LOGIN_PROXIES_CONFIABLES="0"))


def test_las_llamadas_externas_tienen_plazos_explicitos_y_menores_que_el_total():
    c = Config.desde_entorno(entorno())
    assert c.email.timeout_conexion == 3.0 and c.email.timeout_total == 10.0
    assert c.email.tope_espera < c.email.timeout_total and c.email.max_reintentos == 1


def test_en_produccion_sin_captcha_ni_ip_real_no_arranca():
    with pytest.raises(ConfigInvalida, match="TURNSTILE_SECRET_KEY"):
        Config.desde_entorno(entorno(TURNSTILE_SECRET_KEY=None))
    with pytest.raises(ConfigInvalida, match="LOGIN_IP_HEADER"):
        Config.desde_entorno(entorno(LOGIN_IP_HEADER=None))


def test_en_desarrollo_local_el_captcha_y_el_encabezado_de_ip_son_opcionales():
    c = Config.desde_entorno(entorno(**LOCAL))
    assert c.turnstile_secret == "" and c.ip.header == ""


def test_las_claves_del_acceso_no_salen_en_el_repr():
    texto = repr(Config.desde_entorno(entorno()))
    for secreto in (CLAVE_HMAC, CLAVE_EMAIL, CLAVE_TURNSTILE):
        assert secreto not in texto


def test_con_origen_local_pero_en_render_la_clave_de_turnstile_es_obligatoria():
    with pytest.raises(ConfigInvalida, match="TURNSTILE_SECRET_KEY"):
        Config.desde_entorno(entorno(**LOCAL, RENDER="true"))


def test_sin_la_clave_de_turnstile_y_con_origen_publico_no_arranca():
    with pytest.raises(ConfigInvalida, match="TURNSTILE_SECRET_KEY"):
        Config.desde_entorno(entorno(TURNSTILE_SECRET_KEY="   "))


def test_en_produccion_se_espera_el_hostname_del_origen_y_en_local_no():
    assert Config.desde_entorno(entorno()).turnstile_hostname == "agendemos.ar"
    assert Config.desde_entorno(entorno(**LOCAL)).turnstile_hostname == ""
