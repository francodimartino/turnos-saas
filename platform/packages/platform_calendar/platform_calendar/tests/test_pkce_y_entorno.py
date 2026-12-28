"""PKCE del flujo OAuth y cliente de Google separado por entorno.

El `code_verifier` no se guarda ni viaja al navegador: se deriva en el servidor del nonce del `state` (de un solo
uso) con la clave del `state`. La configuración falla al arrancar si desarrollo y producción comparten cliente.
"""

import base64
import hashlib
import json
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest

from platform_calendar import (
    ConfigGoogle,
    ErrorConfiguracionCalendar,
    ErrorEstadoOAuth,
    ErrorOAuth,
    crear_calendario,
)

PROF = uuid.uuid4()
USUARIO = uuid.uuid4()
TENANT = uuid.uuid4()
REDIRECT = "https://app.ejemplo.test/calendar/callback"


def _servicio(config, almacen, google, **kw):
    return crear_calendario(config, almacen, google.cliente(), **kw)


def _consulta(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def _cuerpo_token(google):
    return {k: v[0] for k, v in parse_qs(google.pedidos[0][3]).items()}


def _challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


# --- PKCE --------------------------------------------------------------------------------------------------------


def test_la_url_lleva_code_challenge_s256(config, almacen, google):
    q = _consulta(_servicio(config, almacen, google).url_autorizacion(TENANT, PROF, USUARIO))
    assert q["code_challenge_method"] == "S256"
    # 43 caracteres base64url sin relleno: el largo del SHA-256 en base64url
    assert len(q["code_challenge"]) == 43 and "=" not in q["code_challenge"]


async def test_el_canje_envia_el_verifier_que_corresponde_al_challenge(config, almacen, google):
    s = _servicio(config, almacen, google)
    q = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))
    await s.completar_autorizacion("codigo-ok", q["state"], TENANT, USUARIO)
    verifier = _cuerpo_token(google)["code_verifier"]
    assert 43 <= len(verifier) <= 128
    assert set(verifier) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
    assert _challenge(verifier) == q["code_challenge"]


def test_el_verifier_no_aparece_en_la_url_ni_en_el_state(config, almacen, google):
    s = _servicio(config, almacen, google)
    url = s.url_autorizacion(TENANT, PROF, USUARIO)
    q = _consulta(url)
    verifier = s._verifier(s.verificar_state(q["state"]).nonce)
    assert verifier not in url
    cuerpo = q["state"].split(".")[0]
    assert verifier not in base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)).decode()


def test_cada_state_tiene_su_verifier_y_depende_de_la_clave(config, almacen, google):
    s = _servicio(config, almacen, google)
    a = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))
    b = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))
    assert a["code_challenge"] != b["code_challenge"]
    otra = ConfigGoogle(
        config.client_id, config.client_secret, config.redirect_uri, b"otra-clave-distinta-0123456789ab"
    )
    nonce = s.verificar_state(a["state"]).nonce
    assert _servicio(otra, almacen, google)._verifier(nonce) != s._verifier(nonce)


def _state_sin(s, campo):
    cuerpo_ok = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))["state"].split(".")[0]
    carga = json.loads(base64.urlsafe_b64decode(cuerpo_ok + "=" * (-len(cuerpo_ok) % 4)))
    del carga[campo]
    cuerpo = base64.urlsafe_b64encode(json.dumps(carga).encode()).rstrip(b"=").decode()
    return cuerpo + "." + s._firmar(cuerpo)


async def test_state_firmado_sin_marca_de_pkce_se_rechaza_sin_llamar_a_google(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state_sin(s, "k")
    with pytest.raises(ErrorEstadoOAuth):
        s.verificar_state(state)
    with pytest.raises(ErrorEstadoOAuth):
        await s.completar_autorizacion("codigo-ok", state, TENANT, USUARIO)
    assert google.pedidos == [] and almacen.integraciones == {}


async def test_state_vencido_de_otro_usuario_o_alterado_no_llega_a_google(config, almacen, google):
    ahora = [1_000_000.0]
    s = _servicio(config, almacen, google, reloj=lambda: ahora[0])
    state = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))["state"]
    with pytest.raises(ErrorEstadoOAuth):
        await s.completar_autorizacion("c", state, TENANT, uuid.uuid4())
    with pytest.raises(ErrorEstadoOAuth):
        await s.completar_autorizacion(
            "c", state[:-2] + "AA" if not state.endswith("AA") else state[:-2] + "BB", TENANT, USUARIO
        )
    ahora[0] += 601
    with pytest.raises(ErrorEstadoOAuth):
        await s.completar_autorizacion("c", state, TENANT, USUARIO)
    assert google.pedidos == []


async def test_google_rechaza_el_verifier_o_la_redirect_uri_es_error_de_dominio(config, almacen, google):
    google.rechazar_codigo = True
    s = _servicio(config, almacen, google)
    state = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))["state"]
    with pytest.raises(ErrorOAuth) as e:
        await s.completar_autorizacion("codigo-ok", state, TENANT, USUARIO)
    assert config.client_secret not in str(e.value)
    assert almacen.integraciones == {}


async def test_el_canje_usa_la_redirect_uri_exacta_de_la_configuracion(config, almacen, google):
    s = _servicio(config, almacen, google)
    q = _consulta(s.url_autorizacion(TENANT, PROF, USUARIO))
    assert q["redirect_uri"] == config.redirect_uri
    await s.completar_autorizacion("codigo-ok", q["state"], TENANT, USUARIO)
    assert _cuerpo_token(google)["redirect_uri"].replace("%3A", ":").replace("%2F", "/") == config.redirect_uri


# --- Cliente por entorno -----------------------------------------------------------------------------------------

BASE = {
    "GOOGLE_OAUTH_CLIENT_ID": "cliente-de-desarrollo",
    "GOOGLE_OAUTH_CLIENT_SECRET": "secreto-de-prueba-0123456789",
    "GOOGLE_OAUTH_REDIRECT_URI": "http://localhost:5173/calendar/callback",
    "CALENDAR_OAUTH_STATE_SECRET": "clave-de-estado-0123456789",
    "CALENDAR_OAUTH_ENTORNO": "desarrollo",
    "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION": "cliente-de-produccion",
}


def _entorno(monkeypatch, **cambios):
    valores = {**BASE, **cambios}
    for k, v in valores.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)


def test_desarrollo_con_su_propio_cliente_arranca(monkeypatch):
    _entorno(monkeypatch)
    assert ConfigGoogle.desde_entorno().client_id == "cliente-de-desarrollo"


def test_produccion_con_cliente_listado_y_https_arranca(monkeypatch):
    _entorno(
        monkeypatch,
        CALENDAR_OAUTH_STATE_SECRET="clave-de-prueba-state-calendar-abcdefghijkl",
        CALENDAR_OAUTH_ENTORNO="produccion",
        GOOGLE_OAUTH_CLIENT_ID="cliente-de-produccion",
        GOOGLE_OAUTH_REDIRECT_URI=REDIRECT,
    )
    assert ConfigGoogle.desde_entorno().redirect_uri == REDIRECT


CLAVE_PRODUCCION = "clave-de-prueba-state-calendar-abcdefghijkl"  # valor falso de prueba, 43 caracteres
assert len(CLAVE_PRODUCCION) == 43


def _produccion(monkeypatch, **cambios):
    _entorno(
        monkeypatch,
        CALENDAR_OAUTH_ENTORNO="produccion",
        GOOGLE_OAUTH_CLIENT_ID="cliente-de-produccion",
        GOOGLE_OAUTH_REDIRECT_URI=REDIRECT,
        **cambios,
    )


def test_produccion_con_clave_de_state_de_43_caracteres_arranca(monkeypatch):
    _produccion(monkeypatch, CALENDAR_OAUTH_STATE_SECRET=CLAVE_PRODUCCION)
    assert ConfigGoogle.desde_entorno().state_secret == CLAVE_PRODUCCION.encode()


@pytest.mark.parametrize(
    "clave",
    [
        "clave-de-estado-0123456789",
        CLAVE_PRODUCCION[:42],
        "0123456789abcdef0123456789abcdef",  # forma de token_hex(16): 32 caracteres, 16 bytes
        "a" * 64,
        "ab" * 40,
        "abcdefghijkl" * 4,
    ],
)
def test_produccion_con_clave_de_state_corta_o_de_poca_entropia_no_arranca(monkeypatch, clave):
    _produccion(monkeypatch, CALENDAR_OAUTH_STATE_SECRET=clave)
    with pytest.raises(ErrorConfiguracionCalendar) as e:
        ConfigGoogle.desde_entorno()
    assert "CALENDAR_OAUTH_STATE_SECRET" in str(e.value) and clave not in str(e.value)


def test_produccion_por_render_tambien_exige_clave_larga(monkeypatch):
    _entorno(monkeypatch)
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("CALENDAR_OAUTH_STATE_SECRET", "clave-de-estado-0123456789")
    with pytest.raises(ErrorConfiguracionCalendar, match="CALENDAR_OAUTH_STATE_SECRET"):
        ConfigGoogle.desde_entorno()


def test_desarrollo_acepta_la_clave_de_state_de_16_caracteres(monkeypatch):
    _entorno(monkeypatch, CALENDAR_OAUTH_STATE_SECRET="clave-de-16-chars")
    assert ConfigGoogle.desde_entorno().state_secret == b"clave-de-16-chars"


def test_desarrollo_con_el_cliente_de_produccion_no_arranca(monkeypatch):
    _entorno(monkeypatch, GOOGLE_OAUTH_CLIENT_ID="cliente-de-produccion")
    with pytest.raises(ErrorConfiguracionCalendar) as e:
        ConfigGoogle.desde_entorno()
    assert "GOOGLE_OAUTH_CLIENT_ID" in str(e.value) and "cliente-de-produccion" not in str(e.value)


def test_desarrollo_con_el_cliente_de_produccion_entre_varios_no_arranca(monkeypatch):
    _entorno(
        monkeypatch,
        GOOGLE_OAUTH_CLIENT_ID="cliente-b",
        GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION=" cliente-a , cliente-b ,,",
    )
    with pytest.raises(ErrorConfiguracionCalendar):
        ConfigGoogle.desde_entorno()


def test_produccion_con_un_cliente_que_no_esta_en_la_lista_no_arranca(monkeypatch):
    _entorno(monkeypatch, CALENDAR_OAUTH_ENTORNO="produccion", GOOGLE_OAUTH_REDIRECT_URI=REDIRECT)
    with pytest.raises(ErrorConfiguracionCalendar) as e:
        ConfigGoogle.desde_entorno()
    assert "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION" in str(e.value) and "cliente-de-desarrollo" not in str(e.value)


@pytest.mark.parametrize("variable", ["CALENDAR_OAUTH_ENTORNO", "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION"])
def test_falta_la_variable_de_entorno_y_nombra_cual(monkeypatch, variable):
    _entorno(monkeypatch, **{variable: None})
    with pytest.raises(ErrorConfiguracionCalendar, match=variable):
        ConfigGoogle.desde_entorno()


@pytest.mark.parametrize("valor", ["", "  ", "prod", "Produccion ", "staging", "PRODUCCION"])
def test_entorno_desconocido_o_vacio_no_arranca(monkeypatch, valor):
    _entorno(monkeypatch, CALENDAR_OAUTH_ENTORNO=valor)
    with pytest.raises(ErrorConfiguracionCalendar, match="CALENDAR_OAUTH_ENTORNO"):
        ConfigGoogle.desde_entorno()


@pytest.mark.parametrize("valor", ["", " , ,"])
def test_lista_de_produccion_vacia_no_arranca(monkeypatch, valor):
    _entorno(monkeypatch, GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION=valor)
    with pytest.raises(ErrorConfiguracionCalendar, match="GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION"):
        ConfigGoogle.desde_entorno()


@pytest.mark.parametrize(
    "redirect",
    [
        "https://*.ejemplo.test/calendar/callback",
        "https://app.ejemplo.test/calendar/callback?x=1",
        "https://app.ejemplo.test/calendar/callback#frag",
        "/calendar/callback",
        "ftp://app.ejemplo.test/calendar/callback",
        "https:///calendar/callback",
        "https://usuario:clave@app.ejemplo.test/calendar/callback",
        "https://app.ejemplo.test/calendar/callback con espacio",
    ],
)
def test_redirect_uri_con_comodin_relativa_o_con_extras_no_arranca(monkeypatch, redirect):
    _entorno(monkeypatch, GOOGLE_OAUTH_REDIRECT_URI=redirect)
    with pytest.raises(ErrorConfiguracionCalendar, match="GOOGLE_OAUTH_REDIRECT_URI"):
        ConfigGoogle.desde_entorno()


@pytest.mark.parametrize(
    "redirect", ["http://app.ejemplo.test/calendar/callback", "http://localhost/calendar/callback"]
)
def test_produccion_exige_https(monkeypatch, redirect):
    _entorno(
        monkeypatch,
        CALENDAR_OAUTH_ENTORNO="produccion",
        GOOGLE_OAUTH_CLIENT_ID="cliente-de-produccion",
        GOOGLE_OAUTH_REDIRECT_URI=redirect,
    )
    with pytest.raises(ErrorConfiguracionCalendar, match="GOOGLE_OAUTH_REDIRECT_URI"):
        ConfigGoogle.desde_entorno()


def test_desarrollo_acepta_http_solo_hacia_la_maquina_local(monkeypatch):
    _entorno(monkeypatch, GOOGLE_OAUTH_REDIRECT_URI="http://127.0.0.1:5173/calendar/callback")
    ConfigGoogle.desde_entorno()
    _entorno(monkeypatch, GOOGLE_OAUTH_REDIRECT_URI="http://app.ejemplo.test/calendar/callback")
    with pytest.raises(ErrorConfiguracionCalendar, match="GOOGLE_OAUTH_REDIRECT_URI"):
        ConfigGoogle.desde_entorno()


def test_sin_state_secret_tambien_valida_el_entorno(monkeypatch):
    _entorno(monkeypatch, GOOGLE_OAUTH_CLIENT_ID="cliente-de-produccion", CALENDAR_OAUTH_STATE_SECRET=None)
    with pytest.raises(ErrorConfiguracionCalendar, match="GOOGLE_OAUTH_CLIENT_ID"):
        ConfigGoogle.desde_entorno(requiere_state=False)


def test_opcional_a_medias_con_solo_el_entorno_no_arranca(monkeypatch):
    for k in BASE:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CALENDAR_OAUTH_ENTORNO", "produccion")
    with pytest.raises(ErrorConfiguracionCalendar, match="GOOGLE_OAUTH_CLIENT_ID"):
        ConfigGoogle.opcional_desde_entorno(requiere_state=False)
