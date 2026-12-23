"""Fija el mecanismo de cookies de sesión y la defensa CSRF que comparten los backends."""

import ast
import json
from pathlib import Path

import pytest
from fastapi import FastAPI, Request, Response
from httpx import ASGITransport, AsyncClient
from turnos_supabase_proxy import TokensSesion

from turnos_sesion import CookiesSesion, MiddlewareOrigen, MiddlewareSesionCookie

PAQUETE = Path(__file__).resolve().parents[1]
PROHIBIDOS = {"turnos_bot", "dashboard_backend", "admin_backend"}
ORIGEN = "https://panel.ejemplo.com"
TOKENS = TokensSesion(access_token="acc-123", refresh_token="ref-456", expires_in=3600)


def _app(prefijo: str, **kw) -> tuple[FastAPI, CookiesSesion]:
    cookies = CookiesSesion(
        prefijo, secure=kw.get("secure", True), samesite=kw.get("samesite", "strict"), refresh_max_age=600
    )
    app = FastAPI()

    @app.get("/eco")
    async def eco_get(request: Request):
        return {"authorization": request.headers.get("authorization")}

    @app.post("/eco")
    async def eco_post(request: Request):
        return {"authorization": request.headers.get("authorization")}

    @app.post("/auth/entrar")
    async def entrar(respuesta: Response):
        cookies.poner(respuesta, TOKENS)
        return {}

    @app.post("/auth/salir")
    async def salir(respuesta: Response):
        cookies.borrar(respuesta)
        return {}

    app.add_middleware(MiddlewareSesionCookie, origen_permitido=ORIGEN, cookie_acceso=cookies.acceso)
    return app, cookies


def _cliente(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


@pytest.mark.parametrize("prefijo", ["dash", "adm"])
async def test_poner_fija_las_dos_cookies_con_sus_atributos(prefijo):
    app, cookies = _app(prefijo)
    assert (cookies.acceso, cookies.refresco) == (f"{prefijo}_acceso", f"{prefijo}_refresco")
    async with _cliente(app) as c:
        r = await c.post("/auth/entrar", headers={"Origin": ORIGEN})
    sc = r.headers.get_list("set-cookie")
    acceso = next(x for x in sc if x.startswith(f"{prefijo}_acceso="))
    refresco = next(x for x in sc if x.startswith(f"{prefijo}_refresco="))
    for x in (acceso, refresco):
        assert "HttpOnly" in x and "Secure" in x and "SameSite=strict" in x
    assert "Path=/;" in acceso and "Max-Age=3600" in acceso
    assert "Path=/auth" in refresco and "Max-Age=600" in refresco
    assert r.headers["cache-control"] == "no-store"


async def test_samesite_y_secure_son_configurables():
    app, _ = _app("dash", secure=False, samesite="lax")
    async with _cliente(app) as c:
        r = await c.post("/auth/entrar", headers={"Origin": ORIGEN})
    for x in r.headers.get_list("set-cookie"):
        assert "SameSite=lax" in x and "Secure" not in x


@pytest.mark.parametrize("prefijo", ["dash", "adm"])
async def test_borrar_expira_ambas_cookies_en_sus_rutas(prefijo):
    app, _ = _app(prefijo)
    async with _cliente(app) as c:
        r = await c.post("/auth/salir", headers={"Origin": ORIGEN})
    sc = r.headers.get_list("set-cookie")
    assert any(x.startswith(f'{prefijo}_acceso=""') and "Max-Age=0" in x and "Path=/;" in x for x in sc)
    assert any(x.startswith(f'{prefijo}_refresco=""') and "Max-Age=0" in x and "Path=/auth" in x for x in sc)
    assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("prefijo", ["dash", "adm"])
async def test_la_cookie_de_acceso_se_convierte_en_bearer_solo_con_su_prefijo(prefijo):
    app, _ = _app(prefijo)
    async with _cliente(app) as c:
        propia = await c.get("/eco", headers={"Cookie": f"{prefijo}_acceso=tok"})
        ajena = await c.get("/eco", headers={"Cookie": "otro_acceso=tok"})
    assert propia.json() == {"authorization": "Bearer tok"}
    assert ajena.json() == {"authorization": None}


async def test_authorization_explicito_no_se_pisa_con_la_cookie():
    app, _ = _app("dash")
    async with _cliente(app) as c:
        r = await c.get("/eco", headers={"Cookie": "dash_acceso=tok", "Authorization": "Bearer otro"})
    assert r.json() == {"authorization": "Bearer otro"}


@pytest.mark.parametrize("prefijo", ["dash", "adm"])
@pytest.mark.parametrize("origen", [None, "https://malo.com", ORIGEN + ".malo.com"])
async def test_metodo_que_escribe_con_origin_ajeno_es_403(prefijo, origen):
    app, _ = _app(prefijo)
    headers = {"Cookie": f"{prefijo}_acceso=tok"}
    if origen:
        headers["Origin"] = origen
    async with _cliente(app) as c:
        r = await c.post("/eco", headers=headers)
    assert r.status_code == 403
    assert r.json() == {"detail": {"codigo": "origen_no_permitido", "mensaje": "Origen no permitido"}}


async def test_metodo_que_escribe_con_origin_propio_pasa():
    app, _ = _app("dash")
    async with _cliente(app) as c:
        r = await c.post("/eco", headers={"Origin": ORIGEN, "Cookie": "dash_acceso=tok"})
    assert r.status_code == 200 and r.json() == {"authorization": "Bearer tok"}


async def test_post_con_authorization_explicito_no_exige_origin():
    app, _ = _app("dash")
    async with _cliente(app) as c:
        r = await c.post("/eco", headers={"Authorization": "Bearer x"})
    assert r.status_code == 200


async def test_metodo_de_lectura_no_chequea_origin():
    app, _ = _app("dash")
    async with _cliente(app) as c:
        r = await c.get("/eco", headers={"Origin": "https://malo.com"})
    assert r.status_code == 200


def _app_solo_origen() -> FastAPI:
    app = FastAPI()

    @app.get("/eco")
    async def eco_get(request: Request):
        return {"cookie": request.headers.get("cookie"), "authorization": request.headers.get("authorization")}

    for metodo in (app.post, app.put, app.patch, app.delete):
        metodo("/eco")(eco_get)
    app.add_middleware(MiddlewareOrigen, origen_permitido=ORIGEN)
    return app


@pytest.mark.parametrize("metodo", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("origen", [None, "https://malo.com", ORIGEN + ".malo.com", ORIGEN + "/", "null"])
async def test_origen_ajeno_o_ausente_es_403_en_todo_metodo_que_escribe(metodo, origen):
    headers = {"Origin": origen} if origen else {}
    async with _cliente(_app_solo_origen()) as c:
        r = await c.request(metodo, "/eco", headers=headers)
    assert r.status_code == 403
    assert r.json() == {"detail": {"codigo": "origen_no_permitido", "mensaje": "Origen no permitido"}}


async def test_origen_propio_pasa_y_no_toca_ni_la_cookie_ni_authorization():
    async with _cliente(_app_solo_origen()) as c:
        r = await c.post("/eco", headers={"Origin": ORIGEN, "Cookie": "web_sesion=tok"})
    assert r.status_code == 200 and r.json() == {"cookie": "web_sesion=tok", "authorization": None}


async def test_un_authorization_explicito_no_exime_del_origen():
    async with _cliente(_app_solo_origen()) as c:
        r = await c.post("/eco", headers={"Authorization": "Bearer x"})
    assert r.status_code == 403


@pytest.mark.parametrize("metodo", ["GET", "HEAD", "OPTIONS"])
async def test_los_metodos_de_lectura_no_chequean_el_origen(metodo):
    async with _cliente(_app_solo_origen()) as c:
        r = await c.request(metodo, "/eco", headers={"Origin": "https://malo.com"})
    assert r.status_code != 403


def test_el_paquete_no_importa_codigo_de_las_apps():
    for archivo in PAQUETE.rglob("*.py"):
        if "tests" in archivo.parts:
            continue
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Import):
                raices = {a.name.split(".")[0] for a in nodo.names}
            elif isinstance(nodo, ast.ImportFrom) and nodo.module:
                raices = {nodo.module.split(".")[0]}
            else:
                continue
            assert not raices & PROHIBIDOS, f"{archivo.name} importa código de una app"


# --- acceso_denegado de los rechazos por origen ----------------------------------------------------------------


@pytest.fixture
def _eventos():
    from turnos_observabilidad.testing import capturar_eventos

    with capturar_eventos() as capturados:
        yield capturados


@pytest.mark.parametrize(
    ("origen", "motivo"),
    [(None, "origen_ausente"), ("https://malo.com", "origen_ajeno"), ("", "origen_ajeno"), ("null", "origen_ajeno")],
)
async def test_el_403_de_origen_emite_un_solo_acceso_denegado(_eventos, origen, motivo):
    headers = {} if origen is None else {"Origin": origen}
    async with _cliente(_app_solo_origen()) as c:
        r = await c.post("/eco", headers=headers)
    assert r.status_code == 403
    assert r.json() == {"detail": {"codigo": "origen_no_permitido", "mensaje": "Origen no permitido"}}
    [evento] = _eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["recurso"] == "origen" and evento["motivo"] == motivo
    assert evento["actor_id"] is None
    assert "malo.com" not in json.dumps(evento)


async def test_el_origen_propio_y_las_lecturas_no_emiten(_eventos):
    async with _cliente(_app_solo_origen()) as c:
        assert (await c.post("/eco", headers={"Origin": ORIGEN})).status_code == 200
        assert (await c.get("/eco", headers={"Origin": "https://malo.com"})).status_code != 403
    assert _eventos.todos() == []


async def test_el_middleware_con_cookie_tambien_emite_en_su_403(_eventos):
    app, _ = _app("dash")
    async with _cliente(app) as c:
        r = await c.post("/eco", headers={"Origin": "https://malo.com"})
        ok = await c.post("/eco", headers={"Origin": ORIGEN})
    assert r.status_code == 403 and ok.status_code == 200
    [evento] = _eventos.todos()
    assert evento["motivo"] == "origen_ajeno" and evento["recurso"] == "origen"


async def test_si_emitir_falla_el_403_de_origen_sale_igual(monkeypatch):
    from turnos_seguridad_http import rechazos

    def explota(*args, **kwargs):
        raise RuntimeError("falla del emisor")

    monkeypatch.setattr(rechazos, "emitir_evento_seguridad", explota)
    async with _cliente(_app_solo_origen()) as c:
        r = await c.post("/eco")
    assert r.status_code == 403
