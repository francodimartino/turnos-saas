"""`GET /auth/sesion` expone el id del factor TOTP verificado de la propia sesión, para reautenticar tras recargar."""

import uuid

import pytest

from dashboard_backend.tests.soporte import app_de_prueba, http, token

FACTOR = "11111111-1111-1111-1111-111111111111"
OTRO = "22222222-2222-2222-2222-222222222222"
VERIFICADO = {"id": FACTOR, "factor_type": "totp", "status": "verified"}
SIN_VERIFICAR = {"id": OTRO, "factor_type": "totp", "status": "unverified"}


def _acceso(**cambios):
    return token(**{"tenant_id": uuid.uuid4(), "is_owner": True, "aal": "aal2", **cambios})


def _cookie(acceso):
    return {"Cookie": f"__Host-dash_acceso={acceso}"}


async def test_devuelve_el_factor_verificado_consultado_con_el_token_de_la_sesion():
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"factors": [SIN_VERIFICAR, VERIFICADO], "email": "a@b.test"})
    acceso = _acceso()
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=_cookie(acceso))
    assert r.status_code == 200 and r.json()["factor_mfa_id"] == FACTOR
    assert [x.headers["authorization"] for x in sb.llamadas] == [f"Bearer {acceso}"]
    # Solo el id del factor: nada más de lo que devuelve Supabase sobre el usuario.
    assert set(r.json()) == {"user_id", "tenant_id", "is_owner", "aal", "permisos", "factor_mfa_id"}
    assert "a@b.test" not in r.text


@pytest.mark.parametrize("cuerpo", [{"factors": []}, {}, {"factors": [SIN_VERIFICAR]}])
async def test_sin_factor_verificado_devuelve_null(cuerpo):
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, cuerpo)
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=_cookie(_acceso()))
    assert r.status_code == 200 and r.json()["factor_mfa_id"] is None


@pytest.mark.parametrize("falla", [503, 429, "red", "ilegible"])
async def test_si_supabase_no_contesta_la_sesion_sale_igual_sin_factor(falla):
    app, sb, _ = app_de_prueba()
    if falla == "red":
        sb.fallar_red("GET", "/auth/v1/user")
    elif falla == "ilegible":
        sb.responder("GET", "/auth/v1/user", 200, {"factors": "roto"})
    else:
        sb.responder("GET", "/auth/v1/user", falla, {"msg": "no"})
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=_cookie(_acceso()))
    assert r.status_code == 200 and r.json()["factor_mfa_id"] is None


async def test_sesion_revocada_en_supabase_es_401():
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 401, {"msg": "session not found"})
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=_cookie(_acceso()))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"


async def test_owner_sin_mfa_no_consulta_ni_expone_el_factor():
    app, sb, _ = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"factors": [VERIFICADO]})
    async with http(app) as c:
        r = await c.get("/auth/sesion", headers=_cookie(_acceso(aal="aal1")))
    assert r.status_code == 403 and FACTOR not in r.text and sb.llamadas == []
