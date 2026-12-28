"""Configuración del enviador: se valida entera al arrancar y nunca muestra un secreto."""

import pytest
from turnos_config import ConfigInvalida

from enviador_app.config import Config, peor_caso_de_un_canal

DSN = f"postgresql://enviador:clave-de-prueba@h:5432/postgres?sslmode=verify-full&sslrootcert={__file__}"
BASE = {
    "ENVIADOR_DATABASE_URL": DSN,
    "RESEND_API_KEY": "re_clave_de_prueba",
    "EMAIL_REMITENTE": "Agendemos <avisos@agendemos.ar>",
}


def _config(**cambios):
    entorno = {**BASE, **cambios}
    return Config.desde_entorno({k: v for k, v in entorno.items() if v is not None})


def test_los_valores_por_defecto():
    c = _config()
    assert c.dsn == DSN
    assert c.sentry_dsn is None
    assert c.email.remitente == "Agendemos <avisos@agendemos.ar>"
    assert c.email.max_reintentos == 0  # los reintentos los decide la política del outbox, no el cliente de email
    assert c.base_url_telegram == "https://api.telegram.org"
    assert (c.intervalo_seg, c.espera_maxima_seg, c.concurrencia, c.lote) == (2.0, 10.0, 5, 10)
    assert (c.arriendo_seg, c.max_intentos, c.plazo_fila_seg, c.plazo_apagado_seg) == (900, 5, 300.0, 20.0)
    assert c.concurrencia_envios == 10


def test_la_politica_de_reintentos_por_defecto_es_de_tres_reintentos_con_espera_creciente():
    from platform_notifications import BACKOFF_POR_DEFECTO

    assert BACKOFF_POR_DEFECTO == (1, 5, 25)
    c = _config()
    assert (c.arriendo_seg, c.max_intentos) == (900, 5)  # espera de una fila reprogramada y reclamos máximos


def test_acepta_el_usuario_del_pooler_de_supabase():
    c = _config(
        ENVIADOR_DATABASE_URL=f"postgresql://enviador.abcdef:x@h:6543/postgres?sslmode=verify-full&sslrootcert={__file__}"
    )
    assert c.dsn.startswith("postgresql://enviador.abcdef:")


@pytest.mark.parametrize("variable", ["ENVIADOR_DATABASE_URL", "RESEND_API_KEY", "EMAIL_REMITENTE"])
def test_falta_una_variable_obligatoria(variable):
    with pytest.raises(ConfigInvalida, match=variable):
        _config(**{variable: None})


@pytest.mark.parametrize("usuario", ["postgres", "scheduler_job", "bot_service", "enviadores"])
def test_rechaza_una_conexion_que_no_es_del_rol_enviador(usuario):
    with pytest.raises(ConfigInvalida, match="enviador"):
        _config(ENVIADOR_DATABASE_URL=f"postgresql://{usuario}:x@h/postgres")


def test_rechaza_un_remitente_de_otro_dominio():
    with pytest.raises(ConfigInvalida, match="EMAIL_REMITENTE"):
        _config(EMAIL_REMITENTE="avisos@otro.com")


def test_rechaza_una_base_de_telegram_que_no_es_local():
    with pytest.raises(ConfigInvalida, match="TELEGRAM_API_BASE_URL"):
        _config(TELEGRAM_API_BASE_URL="https://ajeno.example.com")


def test_acepta_el_simulador_local_de_telegram():
    assert _config(TELEGRAM_API_BASE_URL="http://localhost:8081/").base_url_telegram == "http://localhost:8081"


@pytest.mark.parametrize(
    ("variable", "valor"),
    [
        ("ENVIADOR_INTERVALO_SEG", "0"),
        ("ENVIADOR_INTERVALO_SEG", "mucho"),
        ("ENVIADOR_INTERVALO_SEG", "61"),
        ("ENVIADOR_ESPERA_MAXIMA_SEG", "1"),  # menor que el intervalo
        ("ENVIADOR_ESPERA_MAXIMA_SEG", "301"),
        ("ENVIADOR_CONCURRENCIA", "0"),
        ("ENVIADOR_CONCURRENCIA", "51"),
        ("ENVIADOR_LOTE", "501"),
        ("ENVIADOR_PLAZO_FILA_SEG", "5"),
        ("ENVIADOR_CONCURRENCIA_ENVIOS", "0"),
        ("ENVIADOR_CONCURRENCIA_ENVIOS", "101"),
        ("ENVIADOR_PLAZO_APAGADO_SEG", "0.5"),
        ("ENVIADOR_PLAZO_APAGADO_SEG", "121"),
        ("OUTBOX_ARRIENDO_SEG", "29"),
        ("OUTBOX_ARRIENDO_SEG", "86401"),
        ("OUTBOX_MAX_INTENTOS", "1"),
        ("OUTBOX_MAX_INTENTOS", "21"),
    ],
)
def test_un_valor_fuera_de_rango_impide_arrancar(variable, valor):
    with pytest.raises(ConfigInvalida, match=variable):
        _config(**{variable: valor})


def test_acepta_los_valores_configurados():
    c = _config(
        ENVIADOR_INTERVALO_SEG="0.5",
        ENVIADOR_ESPERA_MAXIMA_SEG="30",
        ENVIADOR_CONCURRENCIA="8",
        ENVIADOR_LOTE="16",
        ENVIADOR_CONCURRENCIA_ENVIOS="25",
        OUTBOX_ARRIENDO_SEG="1200",
        OUTBOX_MAX_INTENTOS="3",
        SENTRY_DSN="https://clave@o1.ingest.sentry.io/2",
    )
    assert (c.intervalo_seg, c.espera_maxima_seg, c.concurrencia, c.lote) == (0.5, 30.0, 8, 16)
    assert (c.arriendo_seg, c.max_intentos, c.concurrencia_envios) == (1200, 3, 25)
    assert c.sentry_dsn == "https://clave@o1.ingest.sentry.io/2"


def test_el_arriendo_tiene_que_cubrir_el_peor_caso_del_lote():
    # 3 tandas de (300 + 30) s (lote 15 con concurrencia 5) no entran en un arriendo de 900 s: otra instancia reenviaría
    with pytest.raises(ConfigInvalida, match="OUTBOX_ARRIENDO_SEG"):
        _config(ENVIADOR_LOTE="15", OUTBOX_ARRIENDO_SEG="900")
    _config(ENVIADOR_LOTE="15", OUTBOX_ARRIENDO_SEG="1000")


def test_el_plazo_de_la_fila_tiene_que_cubrir_el_peor_caso_de_un_canal():
    """Tres 429 que piden esperar el tope de 60 s, más el timeout de cada intento, no entran en 120 s."""
    peor = peor_caso_de_un_canal(15.0)
    assert peor == 4 * 15.0 + 3 * 60.0  # el backoff (1, 5, 25 s) nunca supera al tope del `Retry-After`
    with pytest.raises(ConfigInvalida, match="ENVIADOR_PLAZO_FILA_SEG"):
        _config(ENVIADOR_PLAZO_FILA_SEG="120", OUTBOX_ARRIENDO_SEG="900")
    _config(ENVIADOR_PLAZO_FILA_SEG=str(peor), OUTBOX_ARRIENDO_SEG="900")
    assert _config().plazo_fila_seg >= peor


def test_la_representacion_no_muestra_secretos():
    texto = repr(_config(SENTRY_DSN="https://clave@o1.ingest.sentry.io/2"))
    assert "clave-de-prueba" not in texto and "re_clave_de_prueba" not in texto and "clave@o1" not in texto


GOOGLE = {
    "GOOGLE_OAUTH_CLIENT_ID": "id-de-prueba.apps.example.test",
    "GOOGLE_OAUTH_CLIENT_SECRET": "valor-de-prueba-del-cliente",
    "GOOGLE_OAUTH_REDIRECT_URI": "https://app.agendemos.ar/calendar/callback",
    "CALENDAR_OAUTH_ENTORNO": "desarrollo",
    "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION": "id-de-produccion",
}


def test_sin_variables_de_google_calendar_queda_apagado():
    assert _config().google is None


def test_con_las_tres_variables_de_google_arma_la_configuracion_sin_clave_de_state():
    g = _config(**GOOGLE).google
    assert (g.client_id, g.redirect_uri, g.state_secret) == (
        GOOGLE["GOOGLE_OAUTH_CLIENT_ID"],
        GOOGLE["GOOGLE_OAUTH_REDIRECT_URI"],
        None,
    )  # el enviador solo refresca tokens: no inicia ni completa una autorización
    assert GOOGLE["GOOGLE_OAUTH_CLIENT_SECRET"] not in repr(g)


@pytest.mark.parametrize("falta", sorted(GOOGLE))
def test_con_google_a_medias_no_arranca_y_nombra_la_variable(falta):
    parcial = {k: v for k, v in GOOGLE.items() if k != falta}
    with pytest.raises(ConfigInvalida, match=falta) as error:
        _config(**parcial)
    assert not any(valor in str(error.value) for valor in GOOGLE.values())


def test_el_enviador_no_arranca_si_desarrollo_usa_el_cliente_de_produccion():
    with pytest.raises(ConfigInvalida, match="GOOGLE_OAUTH_CLIENT_ID") as error:
        _config(**{**GOOGLE, "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION": GOOGLE["GOOGLE_OAUTH_CLIENT_ID"]})
    assert GOOGLE["GOOGLE_OAUTH_CLIENT_ID"] not in str(error.value)


def test_el_enviador_no_arranca_si_produccion_usa_un_cliente_que_no_esta_en_la_lista():
    with pytest.raises(ConfigInvalida, match="GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION"):
        _config(**{**GOOGLE, "CALENDAR_OAUTH_ENTORNO": "produccion"})


def test_el_plazo_de_una_llamada_a_calendar_entra_en_el_plazo_de_la_fila():
    from enviador_app.config import PLAZO_CALENDARIO_SEG, TIMEOUT_TELEGRAM_SEG

    assert 0 < PLAZO_CALENDARIO_SEG < _config().plazo_fila_seg
    assert PLAZO_CALENDARIO_SEG > TIMEOUT_TELEGRAM_SEG  # al menos un pedido de token y uno de evento
