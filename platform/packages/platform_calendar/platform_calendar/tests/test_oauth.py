import uuid
from urllib.parse import parse_qs, unquote, urlsplit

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


def _servicio(config, almacen, google, **kw):
    return crear_calendario(config, almacen, google.cliente(), **kw)


def _state(url):
    return unquote(url.split("state=")[1].split("&")[0])


def test_config_desde_entorno(monkeypatch):
    _entorno_google(monkeypatch)
    monkeypatch.setenv("CALENDAR_OAUTH_STATE_SECRET", "clave-de-estado-0123456789")
    c = ConfigGoogle.desde_entorno()
    assert c.client_id == "v-GOOGLE_OAUTH_CLIENT_ID"
    assert "v-GOOGLE_OAUTH_CLIENT_SECRET" not in repr(c)
    assert "clave-de-estado-0123456789" not in repr(c)


def test_config_desde_entorno_falta_variable_nombra_la_variable(monkeypatch):
    for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REDIRECT_URI"):
        monkeypatch.setenv(k, "valor-que-no-debe-aparecer")
    monkeypatch.delenv("CALENDAR_OAUTH_STATE_SECRET", raising=False)
    with pytest.raises(ErrorConfiguracionCalendar) as e:
        ConfigGoogle.desde_entorno()
    assert "CALENDAR_OAUTH_STATE_SECRET" in str(e.value)
    assert "valor-que-no-debe-aparecer" not in str(e.value)


def test_url_de_autorizacion_trae_state_verificable(config, almacen, google):
    s = _servicio(config, almacen, google)
    url = s.url_autorizacion(TENANT, PROF, USUARIO)
    q = parse_qs(urlsplit(url).query)
    assert urlsplit(url).netloc == "accounts.google.com"
    assert q["client_id"] == [config.client_id]
    assert q["redirect_uri"] == [config.redirect_uri]
    assert q["access_type"] == ["offline"] and q["prompt"] == ["select_account consent"]
    assert q["response_type"] == ["code"]
    assert "calendar.events" in q["scope"][0]
    assert config.client_secret not in url
    estado = s.verificar_state(q["state"][0])
    assert estado.tenant_id == TENANT and estado.professional_id == PROF and estado.user_id == USUARIO
    assert estado.nonce and estado.expira > 0


def test_state_alterado_o_de_otra_clave_se_rechaza(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    cuerpo, firma = state.split(".")
    # Se cambia el primer carácter (6 bits significativos del base64) por otro distinto: la firma siempre difiere.
    firma_alterada = ("B" if firma[0] == "A" else "A") + firma[1:]
    assert firma_alterada != firma
    for malo in (cuerpo + "." + firma_alterada, "x" + cuerpo + "." + firma, "basura", "", cuerpo):
        with pytest.raises(ErrorEstadoOAuth):
            s.verificar_state(malo)
    clave = b"otra-clave-distinta-0123456789ab"
    otro = ConfigGoogle(config.client_id, config.client_secret, config.redirect_uri, clave)
    with pytest.raises(ErrorEstadoOAuth):
        _servicio(otro, almacen, google).verificar_state(state)


def test_state_vencido_se_rechaza(config, almacen, google):
    ahora = [1_000_000.0]
    s = _servicio(config, almacen, google, reloj=lambda: ahora[0])
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    s.verificar_state(state)
    ahora[0] += 601
    with pytest.raises(ErrorEstadoOAuth):
        s.verificar_state(state)


async def test_completar_autorizacion_guarda_credenciales_por_profesional(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    integ = await s.completar_autorizacion("codigo-ok", state, TENANT, USUARIO)
    assert almacen.por_profesional[PROF] == integ
    _, cfg, secreto = almacen.integraciones[integ]
    assert google.refresh_emitido in secreto.revelar()
    assert google.refresh_emitido not in repr(cfg) and google.access_emitido not in repr(cfg)
    metodo, _, _, cuerpo = google.pedidos[0]
    assert metodo == "POST" and "grant_type=authorization_code" in cuerpo and "code=codigo-ok" in cuerpo


@pytest.mark.parametrize(
    "concedido",
    ["openid", "", "openid https://www.googleapis.com/auth/calendar.events.readonly"],
)
async def test_sin_el_permiso_de_eventos_no_se_guarda_ni_se_reemplaza_la_conexion(config, almacen, google, concedido):
    s = _servicio(config, almacen, google)
    integ = await s.completar_autorizacion(
        "codigo-ok", _state(s.url_autorizacion(TENANT, PROF, USUARIO)), TENANT, USUARIO
    )
    antes = almacen.integraciones[integ]
    google.scope, google.refresh_emitido = concedido, "rt-parcial"
    with pytest.raises(ErrorOAuth):
        await s.completar_autorizacion("codigo-ok", _state(s.url_autorizacion(TENANT, PROF, USUARIO)), TENANT, USUARIO)
    assert almacen.integraciones == {integ: antes}
    assert all("revoke" not in str(url) for _, url, *_ in google.pedidos)


async def test_con_el_permiso_de_eventos_entre_los_concedidos_se_guarda(config, almacen, google):
    google.scope = "https://www.googleapis.com/auth/calendar.events openid"
    s = _servicio(config, almacen, google)
    integ = await s.completar_autorizacion(
        "codigo-ok", _state(s.url_autorizacion(TENANT, PROF, USUARIO)), TENANT, USUARIO
    )
    assert almacen.por_profesional[PROF] == integ


async def test_completar_autorizacion_rechaza_tenant_distinto(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    with pytest.raises(ErrorEstadoOAuth):
        await s.completar_autorizacion("codigo-ok", state, uuid.uuid4(), USUARIO)
    assert google.pedidos == [] and almacen.integraciones == {}


async def test_completar_autorizacion_rechaza_usuario_distinto_sin_llamar_a_google(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    with pytest.raises(ErrorEstadoOAuth):
        await s.completar_autorizacion("codigo-ok", state, TENANT, uuid.uuid4())
    assert google.pedidos == [] and almacen.integraciones == {}


def test_cada_state_lleva_un_nonce_distinto(config, almacen, google):
    s = _servicio(config, almacen, google)
    a = s.verificar_state(_state(s.url_autorizacion(TENANT, PROF, USUARIO)))
    b = s.verificar_state(_state(s.url_autorizacion(TENANT, PROF, USUARIO)))
    assert a.nonce != b.nonce


def test_state_sin_usuario_o_sin_nonce_se_rechaza(config, almacen, google):
    import base64
    import json

    s = _servicio(config, almacen, google)
    for quitar in ("u", "n"):
        cuerpo_ok = _state(s.url_autorizacion(TENANT, PROF, USUARIO)).split(".")[0]
        carga = json.loads(base64.urlsafe_b64decode(cuerpo_ok + "=" * (-len(cuerpo_ok) % 4)))
        del carga[quitar]
        cuerpo = base64.urlsafe_b64encode(json.dumps(carga).encode()).rstrip(b"=").decode()
        with pytest.raises(ErrorEstadoOAuth):
            s.verificar_state(cuerpo + "." + s._firmar(cuerpo))


async def test_codigo_invalido_o_sin_refresh_token_falla_sin_filtrar_secretos(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    for codigo in ("codigo-malo", "sin-refresh"):
        with pytest.raises(ErrorOAuth) as e:
            await s.completar_autorizacion(codigo, state, TENANT, USUARIO)
        for valor in (config.client_secret, google.access_emitido, google.refresh_emitido):
            assert valor not in str(e.value) and valor not in repr(e.value)
    assert almacen.integraciones == {}


async def test_refresco_de_token_usa_refresh_token_guardado_y_cachea(config, almacen, google):
    s = _servicio(config, almacen, google)
    state = _state(s.url_autorizacion(TENANT, PROF, USUARIO))
    integ = await s.completar_autorizacion("codigo-ok", state, TENANT, USUARIO)
    google.pedidos.clear()
    t1 = await s.token_de_acceso(integ)
    t2 = await s.token_de_acceso(integ)
    assert t1.revelar() == google.access_emitido == t2.revelar()
    assert len(google.pedidos) == 1  # el segundo salió del caché en memoria
    assert "grant_type=refresh_token" in google.pedidos[0][3]
    assert google.access_emitido not in repr(t1)


def _entorno_google(monkeypatch):
    for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"):
        monkeypatch.setenv(k, "v-" + k)
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI", "https://app.ejemplo.test/calendar/callback")
    monkeypatch.setenv("CALENDAR_OAUTH_ENTORNO", "desarrollo")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION", "id-de-produccion")


def test_config_sin_state_secret_se_construye_si_no_se_lo_pide(monkeypatch):
    _entorno_google(monkeypatch)
    monkeypatch.delenv("CALENDAR_OAUTH_STATE_SECRET", raising=False)
    c = ConfigGoogle.desde_entorno(requiere_state=False)
    assert c.state_secret is None
    assert c.client_secret == "v-GOOGLE_OAUTH_CLIENT_SECRET"


def test_config_sin_state_secret_sigue_exigiendo_las_demas_variables(monkeypatch):
    monkeypatch.delenv("CALENDAR_OAUTH_STATE_SECRET", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)
    with pytest.raises(ErrorConfiguracionCalendar) as e:
        ConfigGoogle.desde_entorno(requiere_state=False)
    assert "GOOGLE_OAUTH_CLIENT_SECRET" in str(e.value)


def test_config_state_secret_presente_pero_corta_se_rechaza_aunque_no_se_exija(monkeypatch):
    _entorno_google(monkeypatch)
    monkeypatch.setenv("CALENDAR_OAUTH_STATE_SECRET", "corta")
    with pytest.raises(ErrorConfiguracionCalendar):
        ConfigGoogle.desde_entorno(requiere_state=False)


def test_sin_state_secret_iniciar_autorizacion_falla(config, almacen, google):
    sin_clave = ConfigGoogle(config.client_id, config.client_secret, config.redirect_uri)
    s = _servicio(sin_clave, almacen, google)
    with pytest.raises(ErrorConfiguracionCalendar):
        s.url_autorizacion(TENANT, PROF, USUARIO)


def test_sin_state_secret_completar_autorizacion_falla(config, almacen, google):
    con_clave = _servicio(config, almacen, google)
    state = _state(con_clave.url_autorizacion(TENANT, PROF, USUARIO))
    sin_clave = _servicio(ConfigGoogle(config.client_id, config.client_secret, config.redirect_uri), almacen, google)
    with pytest.raises(ErrorConfiguracionCalendar):
        sin_clave.verificar_state(state)


_TODAS_LAS_VARIABLES = (
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GOOGLE_OAUTH_REDIRECT_URI",
    "CALENDAR_OAUTH_STATE_SECRET",
    "CALENDAR_OAUTH_ENTORNO",
    "GOOGLE_OAUTH_CLIENT_IDS_PRODUCCION",
)


def test_config_opcional_sin_ninguna_variable_es_google_sin_configurar(monkeypatch):
    for k in _TODAS_LAS_VARIABLES:
        monkeypatch.delenv(k, raising=False)
    assert ConfigGoogle.opcional_desde_entorno(requiere_state=False) is None


def test_config_opcional_completa_se_construye(monkeypatch):
    _entorno_google(monkeypatch)
    monkeypatch.delenv("CALENDAR_OAUTH_STATE_SECRET", raising=False)
    c = ConfigGoogle.opcional_desde_entorno(requiere_state=False)
    assert c is not None and c.client_id == "v-GOOGLE_OAUTH_CLIENT_ID"


def test_config_opcional_a_medias_impide_arrancar_y_nombra_la_variable(monkeypatch):
    for k in _TODAS_LAS_VARIABLES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "id")
    with pytest.raises(ErrorConfiguracionCalendar) as e:
        ConfigGoogle.opcional_desde_entorno(requiere_state=False)
    assert "GOOGLE_OAUTH_CLIENT_SECRET" in str(e.value)
    assert "id" not in str(e.value).replace("GOOGLE_OAUTH_CLIENT_ID", "")


def test_config_opcional_con_state_corto_impide_arrancar(monkeypatch):
    for k in _TODAS_LAS_VARIABLES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CALENDAR_OAUTH_STATE_SECRET", "corta")
    with pytest.raises(ErrorConfiguracionCalendar):
        ConfigGoogle.opcional_desde_entorno(requiere_state=False)
