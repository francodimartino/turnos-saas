"""Duración de la sesión del dashboard (12 horas sin uso, 7 días en total), con el reloj controlado."""

import secrets
import uuid
from pathlib import Path

import pytest
from turnos_sesion import CookiesSesion, MarcaSesion

from dashboard_backend.config import POLITICA_SESION, Config, ConfigInvalida
from dashboard_backend.tests.soporte import (
    ORIGEN,
    SESION_DE_PRUEBA,
    app_de_prueba,
    config_prueba,
    http,
    sesion_json,
    token,
)

INACTIVIDAD = 12 * 3600
MAXIMO = 7 * 24 * 3600
T0 = 1_800_000_000
FACTOR_PRUEBA = str(uuid.uuid4())
CLAVE = secrets.token_urlsafe(32)
RAIZ = Path(__file__).resolve().parents[4]


class Reloj:
    def __init__(self, ahora: float = T0):
        self.ahora = ahora

    def __call__(self) -> float:
        return self.ahora


def _firmar(texto: str, clave: str = CLAVE, sesion: str = SESION_DE_PRUEBA, prefijo: str = "dash") -> str:
    """La marca `inicio.ultimo` firmada como la firmaría el backend con esa clave."""
    inicio, ultimo = (int(x) for x in texto.split("."))
    cookies = CookiesSesion(
        prefijo, secure=True, samesite="strict", refresh_max_age=60, politica=POLITICA_SESION, clave=clave
    )
    return cookies._firmada(MarcaSesion(inicio, ultimo), sesion)


def _galletas(marca: str | None, refresco: str | None = None, acceso: str | None = None) -> dict[str, str]:
    jar = {}
    if acceso:
        jar["__Host-dash_acceso"] = acceso
    if refresco:
        jar["__Host-dash_refresco"] = refresco
    if marca is not None:
        jar["__Host-dash_actividad"] = _firmar(marca)
    return jar


def _cabecera(galletas: dict[str, str]) -> dict[str, str]:
    return {"Cookie": "; ".join(f"{k}={v}" for k, v in galletas.items()), "Origin": ORIGEN}


def test_la_politica_es_la_del_producto():
    assert POLITICA_SESION.inactividad_seg == INACTIVIDAD
    assert POLITICA_SESION.maximo_seg == MAXIMO


def test_la_cookie_de_refresco_nunca_supera_el_maximo_ni_por_defecto():
    assert config_prueba().cookie_refresh_max_age == MAXIMO
    cookies = config_prueba().cookies_sesion
    assert cookies.politica == POLITICA_SESION


def test_arquitectura_y_deploy_describen_las_mismas_duraciones():
    arquitectura = (RAIZ / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "**12 horas sin uso**" in arquitectura
    deploy = (RAIZ / "docs" / "deploy.md").read_text(encoding="utf-8")
    assert "| Dashboard | 12 horas sin uso | 7 días desde el ingreso |" in deploy


async def test_el_login_deja_la_marca_y_las_cookies_no_superan_el_maximo():
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal1", tenant_id=uuid.uuid4())))
    async with http(app) as c:
        r = await c.post(
            "/auth/login", json={"email": "a@b.co", "password": secrets.token_urlsafe(8)}, headers={"Origin": ORIGEN}
        )
    assert r.status_code == 200
    por = {x.split("=", 1)[0]: x for x in r.headers.get_list("set-cookie")}
    assert por["__Host-dash_actividad"].startswith(f"__Host-dash_actividad={T0}.{T0}.")
    assert f"Max-Age={MAXIMO}" in por["__Host-dash_refresco"]
    assert "Max-Age=3600" in por["__Host-dash_acceso"]


@pytest.mark.parametrize("segundos, vence", [(INACTIVIDAD - 1, False), (INACTIVIDAD, True), (INACTIVIDAD + 1, True)])
async def test_refrescar_en_el_borde_de_inactividad(segundos, vence):
    reloj = Reloj(T0 + segundos)
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    sb.responder("POST", "/auth/v1/logout", 204)
    async with http(app) as c:
        r = await c.post(
            "/auth/refrescar", headers=_cabecera(_galletas(f"{T0}.{T0}", refresco=secrets.token_urlsafe(8)))
        )
    if vence:
        assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
        assert any(llamada.url.path == "/auth/v1/logout" for llamada in sb.llamadas)
    else:
        assert r.status_code == 200


@pytest.mark.parametrize("segundos, vence", [(MAXIMO - 1, False), (MAXIMO, True)])
async def test_refrescar_en_el_borde_del_maximo_aunque_se_haya_usado_ahora(segundos, vence):
    reloj = Reloj(T0 + segundos)
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    marca = MarcaSesion(T0, T0 + segundos).serializar()
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(_galletas(marca, refresco=secrets.token_urlsafe(8))))
    assert (r.status_code == 401) is vence
    if vence:
        assert r.json()["detail"]["codigo"] == "no_autenticado"


async def test_una_ruta_protegida_con_la_sesion_vencida_da_401_de_dominio_y_no_500():
    reloj = Reloj(T0 + MAXIMO)
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/logout", 204)
    async with http(app) as c:
        r = await c.get(
            "/local/avisos",
            headers=_cabecera(_galletas(f"{T0}.{T0 + MAXIMO - 1}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))),
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert len(sb.llamadas) == 1 and sb.llamadas[0].url.path == "/auth/v1/logout"


async def test_si_supabase_no_responde_al_invalidar_igual_da_401_y_no_500():
    reloj = Reloj(T0 + INACTIVIDAD)
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=reloj))
    sb.fallar_red("POST", "/auth/v1/logout")
    async with http(app) as c:
        r = await c.get(
            "/local/avisos",
            headers=_cabecera(_galletas(f"{T0}.{T0}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))),
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_refrescar_sin_cookie_de_actividad_da_401_invalida_el_refresco_y_borra_las_cookies():
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    sb.responder("POST", "/auth/v1/logout", 204)
    async with http(app, completar_actividad=False) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(_galletas(None, refresco=secrets.token_urlsafe(8))))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    cookies = r.headers.get_list("set-cookie")
    assert not any(x.startswith("__Host-dash_actividad=") and "Max-Age=0" not in x for x in cookies)
    assert any(x.startswith("__Host-dash_refresco=") and "Max-Age=0" in x for x in cookies)


@pytest.mark.parametrize("valor", ["", "x", "1800000000.1800000000", ".", "..", "1800000000.1800000000."])
async def test_refrescar_con_la_cookie_de_actividad_vacia_o_sin_firma_da_401_y_no_500(valor):
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    sb.responder("POST", "/auth/v1/logout", 204)
    galletas = _galletas(None, refresco=secrets.token_urlsafe(8))
    galletas["__Host-dash_actividad"] = valor
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(galletas))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_una_ruta_protegida_con_acceso_y_sin_cookie_de_actividad_da_401():
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/logout", 204)
    async with http(app, completar_actividad=False) as c:
        r = await c.get(
            "/auth/sesion", headers=_cabecera(_galletas(None, acceso=token(aal="aal2", tenant_id=uuid.uuid4())))
        )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_dos_cookies_de_actividad_repetidas_no_reinician_una_sesion_vencida():
    reloj = Reloj(T0 + INACTIVIDAD)
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=reloj))
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4())))
    sb.responder("POST", "/auth/v1/logout", 204)
    vieja = _firmar(f"{T0}.{T0}")
    cabecera = _cabecera(_galletas(None, refresco=secrets.token_urlsafe(8)))
    cabecera["Cookie"] += f"; __Host-dash_actividad={vieja}; __Host-dash_actividad={vieja}"
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=cabecera)
    assert r.status_code == 401


async def test_una_marca_con_la_firma_adulterada_da_401_de_dominio():
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/logout", 204)
    galletas = _galletas(f"{T0}.{T0}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))
    cookie = galletas["__Host-dash_actividad"]
    galletas["__Host-dash_actividad"] = cookie[:-1] + ("1" if cookie[-1] == "0" else "0")  # siempre distinta
    async with http(app) as c:
        r = await c.get("/local/avisos", headers=_cabecera(galletas))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


@pytest.mark.parametrize("quien", ["otra_clave", "otro_backend", "sin_firma"])
async def test_la_marca_de_otra_clave_u_otro_backend_o_sin_firma_no_vale(quien):
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder("POST", "/auth/v1/logout", 204)
    galletas = _galletas(f"{T0}.{T0}", acceso=token(aal="aal2", tenant_id=uuid.uuid4()))
    galletas["__Host-dash_actividad"] = {
        "otra_clave": _firmar(f"{T0}.{T0}", clave=secrets.token_urlsafe(32)),
        "otro_backend": _firmar(f"{T0}.{T0}", prefijo="adm"),
        "sin_firma": f"{T0}.{T0}",
    }[quien]
    async with http(app) as c:
        r = await c.get("/local/avisos", headers=_cabecera(galletas))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_refrescar_la_sesion_a_con_la_marca_valida_de_la_sesion_b_da_401_y_no_renueva():
    app, sb, _ = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj()))
    sb.responder(
        "POST",
        "/auth/v1/token",
        200,
        sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4(), is_owner=True, session_id="sesion-a")),
    )
    sb.responder("POST", "/auth/v1/logout", 204)
    galletas = _galletas(None, refresco=secrets.token_urlsafe(8))
    galletas["__Host-dash_actividad"] = _firmar(f"{T0}.{T0}", sesion="sesion-b")
    async with http(app) as c:
        r = await c.post("/auth/refrescar", headers=_cabecera(galletas))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    renovadas = [x for x in r.headers.get_list("set-cookie") if "Max-Age=0" not in x]
    assert renovadas == []
    assert any(c.url.path == "/auth/v1/logout" for c in sb.llamadas)


async def _verificar_mfa(app, sb, cookie: str | None):
    sb.responder("POST", f"/auth/v1/factors/{FACTOR_PRUEBA}/challenge", 200, {"id": "desafio"})
    sb.responder(
        "POST",
        f"/auth/v1/factors/{FACTOR_PRUEBA}/verify",
        200,
        sesion_json(access=token(aal="aal2", tenant_id=uuid.uuid4(), is_owner=True)),
    )
    cabecera = {"Origin": ORIGEN, "Authorization": "Bearer " + token(aal="aal1", tenant_id=uuid.uuid4(), is_owner=True)}
    if cookie is not None:
        cabecera["Cookie"] = f"__Host-dash_actividad={cookie}"
    async with http(app, completar_actividad=False) as c:
        return await c.post(
            "/auth/mfa/verificar", json={"factor_id": FACTOR_PRUEBA, "codigo": "123456"}, headers=cabecera
        )


@pytest.mark.parametrize("caso", ["ausente", "inactividad", "maximo", "otra_sesion"])
async def test_verificar_mfa_con_authorization_y_la_marca_ausente_vencida_o_ajena_da_401_sin_cookies(caso):
    segundos = {"inactividad": INACTIVIDAD, "maximo": MAXIMO}.get(caso, 5)
    app, sb, pool = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj(T0 + segundos)))
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    cookie = (
        None
        if caso == "ausente"
        else _firmar(f"{T0}.{T0}", sesion="sesion-b" if caso == "otra_sesion" else SESION_DE_PRUEBA)
    )
    r = await _verificar_mfa(app, sb, cookie)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert "set-cookie" not in r.headers
    assert not any(c.url.path.endswith("/verify") for c in sb.llamadas)


async def test_verificar_mfa_con_la_marca_de_su_sesion_conserva_cuando_empezo():
    app, sb, pool = app_de_prueba(config=config_prueba(sesion_actividad_clave=CLAVE, reloj_sesion=Reloj(T0 + 600)))
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    r = await _verificar_mfa(app, sb, _firmar(f"{T0}.{T0 + 100}"))
    assert r.status_code == 200
    actividad = next(x for x in r.headers.get_list("set-cookie") if x.startswith("__Host-dash_actividad="))
    assert actividad.startswith(f"__Host-dash_actividad={T0}.{T0 + 600}.")


_ENTORNO = {
    "DASHBOARD_DATABASE_URL": f"postgresql://x@localhost/db?sslmode=verify-full&sslrootcert={__file__}",
    "SUPABASE_URL": "https://p.supabase.test",
    "SUPABASE_ANON_KEY": secrets.token_urlsafe(8),
    "DASHBOARD_ORIGIN": "https://panel.ejemplo.test",
    "ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado",
    "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32),
    "RESEND_API_KEY": "resend-de-prueba",
    "EMAIL_REMITENTE": "no-responder@agendemos.ar",
}


def test_en_produccion_la_clave_de_la_cookie_de_actividad_es_obligatoria():
    with pytest.raises(ConfigInvalida, match="SESION_ACTIVIDAD_CLAVE"):
        Config.desde_entorno({**_ENTORNO, "RENDER": "true", "TURNSTILE_SECRET_KEY": "0x-prueba"})


def test_la_clave_de_la_cookie_de_actividad_tiene_largo_minimo():
    with pytest.raises(ConfigInvalida, match="SESION_ACTIVIDAD_CLAVE"):
        Config.desde_entorno({**_ENTORNO, "SESION_ACTIVIDAD_CLAVE": secrets.token_urlsafe(8)})


def test_la_clave_configurada_se_usa_y_en_desarrollo_se_genera_una_por_proceso():
    clave = secrets.token_urlsafe(32)
    assert (
        Config.desde_entorno(
            {
                **_ENTORNO,
                "RENDER": "true",
                "TURNSTILE_SECRET_KEY": "0x-prueba",
                "SESION_ACTIVIDAD_CLAVE": clave,
                "DASHBOARD_CLAVE_HMAC": clave,
            }
        ).sesion_actividad_clave
        == clave
    )
    a, b = Config.desde_entorno(_ENTORNO), Config.desde_entorno(_ENTORNO)
    assert len(a.sesion_actividad_clave) >= 32 and a.sesion_actividad_clave != b.sesion_actividad_clave
