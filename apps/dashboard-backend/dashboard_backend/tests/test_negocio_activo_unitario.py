"""`X-Negocio-Id` en el panel: resolución del negocio activo, respuestas indistinguibles y CORS."""

import uuid

import pytest

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, token

USUARIO, NEGOCIO_A, NEGOCIO_B = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
_VIGENTE = {"status": "active", "is_owner": False, "is_active": True, "aceptada": True}


async def _sesion(app, cabeceras=None, **claims):
    acceso = token(user_id=USUARIO, tiene_negocio=True, **claims)
    async with http(app, completar_negocio=False) as c:
        return await c.get("/auth/sesion", headers={"Authorization": f"Bearer {acceso}", **(cabeceras or {})})


def _contextos(pool):
    return [a[0] for s, a in pool.conn.ejecutado if "set_config('app.current_tenant_id'" in s]


async def test_el_header_elige_el_negocio_y_se_valida_en_vivo():
    app, _, pool = app_de_prueba()
    r = await _sesion(app, {"X-Negocio-Id": str(NEGOCIO_B)})
    assert r.status_code == 200 and r.json()["tenant_id"] == str(NEGOCIO_B)
    assert set(_contextos(pool)) == {str(NEGOCIO_B)}


async def test_sin_header_y_con_un_solo_negocio_usa_ese():
    app, _, pool = app_de_prueba()
    pool.conn.negocios = [NEGOCIO_A]
    r = await _sesion(app)
    assert r.status_code == 200 and r.json()["tenant_id"] == str(NEGOCIO_A)


async def test_sin_header_y_con_varios_negocios_es_409():
    app, _, pool = app_de_prueba()
    pool.conn.negocios = [NEGOCIO_A, NEGOCIO_B]
    acceso = token(user_id=USUARIO, tiene_negocio=True)
    async with http(app, completar_negocio=False) as c:
        r = await c.get("/staff", headers={"Authorization": f"Bearer {acceso}"})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "negocio_no_elegido"


async def test_un_header_invalido_es_422():
    app, _, pool = app_de_prueba()
    r = await _sesion(app, {"X-Negocio-Id": "no-es-un-uuid"})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "negocio_invalido"
    assert pool.adquisiciones == 0


async def test_un_claim_tenant_id_viejo_no_elige_el_negocio():
    app, _, pool = app_de_prueba()
    pool.conn.negocios = [NEGOCIO_A]
    r = await _sesion(app, tenant_id=NEGOCIO_B)
    assert r.json()["tenant_id"] == str(NEGOCIO_A)


async def test_ajeno_inexistente_y_suspendido_responden_los_mismos_bytes():
    respuestas = []
    for fila in (
        {**_VIGENTE, "is_owner": None, "is_active": None, "aceptada": False},  # ajeno
        None,  # inexistente
        {**_VIGENTE, "status": "suspended"},
    ):
        app, _, pool = app_de_prueba()
        pool.conn.estado_tenant = fila
        r = await _sesion(app, {"X-Negocio-Id": str(NEGOCIO_A)})
        respuestas.append((r.status_code, r.content))
    assert respuestas[0][0] == 403
    assert len(set(respuestas)) == 1


@pytest.mark.parametrize("ruta", ["/staff", "/local/settings"])
async def test_los_endpoints_con_transaccion_tambien_respetan_el_header(ruta):
    app, _, pool = app_de_prueba()
    pool.conn.estado_tenant = None
    acceso = token(user_id=USUARIO, tiene_negocio=True)
    async with http(app, completar_negocio=False) as c:
        r = await c.get(ruta, headers={"Authorization": f"Bearer {acceso}", "X-Negocio-Id": str(NEGOCIO_A)})
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "negocio_no_disponible"


async def test_el_preflight_admite_x_negocio_id():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.options(
            "/auth/sesion",
            headers={
                "Origin": ORIGEN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-negocio-id,content-type,idempotency-key",
            },
        )
    assert r.status_code == 200
    assert "x-negocio-id" in r.headers["access-control-allow-headers"].lower()
