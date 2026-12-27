"""`GET /auth/sesion` expone el id del factor TOTP verificado de la propia sesión, para reautenticar sin recargar."""

import asyncio
import uuid

import httpx
import pytest

from admin_backend.tests.soporte import ORIGEN, SupabaseSimulado, app_de_prueba, bearer, http, token

FACTOR = "11111111-1111-1111-1111-111111111111"
OTRO = "22222222-2222-2222-2222-222222222222"
VERIFICADO = {"id": FACTOR, "factor_type": "totp", "status": "verified"}
SIN_VERIFICAR = {"id": OTRO, "factor_type": "totp", "status": "unverified"}


def _con_factores(factores):
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"factors": factores})
    return app, sb


async def test_devuelve_el_factor_verificado_y_lo_consulta_con_el_token_de_la_sesion():
    app, sb = _con_factores([SIN_VERIFICAR, VERIFICADO])
    acceso = token()
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers={"Authorization": f"Bearer {acceso}"})
    assert r.status_code == 200
    assert r.json()["factor_mfa_id"] == FACTOR
    assert [x.headers["authorization"] for x in sb.llamadas] == [f"Bearer {acceso}"]


@pytest.mark.parametrize("cuerpo", [{"factors": []}, {}, {"factors": [SIN_VERIFICAR]}])
async def test_sin_factor_verificado_devuelve_null_sin_error(cuerpo):
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, cuerpo)
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer())
    assert r.status_code == 200 and r.json()["factor_mfa_id"] is None


async def test_con_varios_factores_verificados_devuelve_siempre_el_primero():
    otro = {"id": OTRO, "factor_type": "totp", "status": "verified"}
    app, _ = _con_factores([VERIFICADO, otro, VERIFICADO])
    async with http(app) as c:
        respuestas = [(await c.get("/auth/sesion", headers=bearer())).json()["factor_mfa_id"] for _ in range(3)]
    assert respuestas == [FACTOR] * 3


async def test_factores_de_otro_tipo_se_ignoran():
    app, _ = _con_factores([{"id": OTRO, "factor_type": "phone", "status": "verified"}, VERIFICADO])
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer())
    assert r.json()["factor_mfa_id"] == FACTOR


async def test_sin_sesion_401_y_sin_consultar_a_supabase():
    app, sb = _con_factores([VERIFICADO])
    async with http(app) as c:
        r = await c.get("/auth/sesion")
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    assert sb.llamadas == []


async def test_token_vencido_401():
    app, _ = _con_factores([VERIFICADO])
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer(exp=-10))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_sesion_aal1_sigue_pidiendo_mfa_y_no_expone_el_factor():
    app, sb = _con_factores([VERIFICADO])
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer(aal="aal1"))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida"
    assert FACTOR not in r.text and sb.llamadas == []


async def test_supabase_vencida_o_caida_es_un_error_de_dominio_no_un_500():
    app, sb, _ = app_de_prueba()
    async with http(app) as c:
        sb.responder("GET", "/auth/v1/user", 401, {"msg": "jwt expired"})
        vencida = await c.get("/auth/sesion", headers=bearer())
        sb.responder("GET", "/auth/v1/user", 503, {"msg": "caído"})
        caida = await c.get("/auth/sesion", headers=bearer())
        sb.fallar_red("GET", "/auth/v1/user")
        sin_red = await c.get("/auth/sesion", headers=bearer())
        sb.responder("GET", "/auth/v1/user", 200, {"factors": "roto"})
        roto = await c.get("/auth/sesion", headers=bearer())
    assert vencida.status_code == 401 and vencida.json()["detail"]["codigo"] == "no_autenticado"
    for r in (caida, sin_red, roto):
        assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    for r in (vencida, caida, sin_red, roto):
        assert FACTOR not in r.text


async def test_limite_de_supabase_es_429_demasiados_intentos():
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 429, {"msg": "rate limit"})
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer())
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_intentos"


async def test_respuesta_200_que_no_es_json_es_502():
    class NoJson(SupabaseSimulado):
        def _atender(self, request):
            self.llamadas.append(request)
            return httpx.Response(200, content=b"<html>no es json</html>")

    app, _, _ = app_de_prueba(supabase=NoJson())
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer())
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"


@pytest.mark.parametrize(
    "factor",
    [
        {"factor_type": "totp", "status": "verified"},
        {"id": 123, "factor_type": "totp", "status": "verified"},
        {"id": None, "factor_type": "totp", "status": "verified"},
    ],
)
async def test_factor_verificado_sin_id_o_con_id_que_no_es_texto_da_null(factor):
    app, _ = _con_factores([factor])
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=bearer())
    assert r.status_code == 200 and r.json()["factor_mfa_id"] is None


async def test_pedidos_simultaneos_de_usuarios_distintos_no_se_cruzan():
    usuarios = {str(uuid.uuid4()): str(uuid.uuid4()) for _ in range(12)}
    por_token = {token(user_id=u): (u, f) for u, f in usuarios.items()}

    class PorToken(SupabaseSimulado):
        def _atender(self, request):
            self.llamadas.append(request)
            acceso = request.headers["authorization"].removeprefix("Bearer ")
            _, factor = por_token[acceso]
            return httpx.Response(200, json={"factors": [{"id": factor, "factor_type": "totp", "status": "verified"}]})

    app, _, _ = app_de_prueba(supabase=PorToken())
    async with http(app) as c:
        respuestas = await asyncio.gather(
            *(c.get("/auth/sesion", headers={"Authorization": f"Bearer {t}"}) for t in por_token)
        )
    for acceso, r in zip(por_token, respuestas, strict=True):
        usuario, factor = por_token[acceso]
        assert r.status_code == 200
        assert r.json() == {"user_id": usuario, "aal": "aal2", "factor_mfa_id": factor}


async def test_el_factor_devuelto_sirve_para_reautenticar_recargar_leer_y_verificar():
    """Recargar la página: la sesión sigue por cookie, se lee el factor y con él se verifica el TOTP."""
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"factors": [VERIFICADO]})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder(
        "POST",
        f"/auth/v1/factors/{FACTOR}/verify",
        200,
        {"access_token": token(), "refresh_token": "r", "expires_in": 600, "user": {"factors": [VERIFICADO]}},
    )
    acceso = token()
    cookie = {"Cookie": f"__Host-adm_acceso={acceso}"}
    async with http(app) as c:
        sesion = (await c.get("/auth/sesion", headers=cookie)).json()
        r = await c.post(
            "/auth/mfa/verificar",
            json={"factor_id": sesion["factor_mfa_id"], "codigo": "123456"},
            headers={**cookie, "Origin": ORIGEN},
        )
    assert r.status_code == 200 and r.json()["siguiente_paso"] == "listo"
    assert any(x.url.path == f"/auth/v1/factors/{FACTOR}/verify" for x in sb.llamadas)
