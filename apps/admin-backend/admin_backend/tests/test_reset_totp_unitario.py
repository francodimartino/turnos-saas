"""POST /tenants/{id}/owner/reset-totp: permisos, cuerpo y traducción de cada rechazo a su código (sin base real)."""

import uuid

import platform_admin as pa
import pytest

from admin_backend.tests.soporte import ORIGEN, app_de_prueba, bearer, http

TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
OWNER = uuid.UUID("00000000-0000-0000-0000-0000000000bb")
RUTA = f"/tenants/{TENANT}/owner/reset-totp"


async def test_resetea_con_el_actor_del_jwt_y_responde_cuantos_factores_se_borraron(monkeypatch):
    visto = {}

    async def resetear(pool, cliente, tenant_id, motivo, *, usuario_id, actor_id):
        visto.update(tenant=tenant_id, motivo=motivo, usuario=usuario_id, actor=actor_id)
        return pa.ResultadoResetTotp(tenant_id=tenant_id, usuario_id=OWNER, factores_eliminados=1, sesiones_cerradas=2)

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba()
    admin_id = uuid.uuid4()
    async with http(app) as c:
        # un "actor_id" en el body se ignora: el actor es siempre el del JWT verificado
        r = await c.post(
            RUTA,
            json={"motivo": "llamada al telefono del alta", "actor_id": str(uuid.uuid4())},
            headers=bearer(user_id=admin_id),
        )
    assert r.status_code == 200
    assert r.json() == {
        "tenant_id": str(TENANT),
        "usuario_id": str(OWNER),
        "factores_eliminados": 1,
        "sesiones_cerradas": 2,
    }
    assert visto == {"tenant": TENANT, "motivo": "llamada al telefono del alta", "usuario": None, "actor": admin_id}


@pytest.mark.parametrize(
    ("error", "estado", "codigo"),
    [
        (pa.MotivoInvalido("m"), 422, "motivo_invalido"),
        (pa.TenantNoEncontrado("t"), 404, "tenant_no_encontrado"),
        (pa.UsuarioNoEsOwner("u"), 409, "usuario_no_es_owner"),
        (pa.OwnerSinCuenta("c"), 409, "owner_sin_cuenta"),
        (pa.FactoresNoDisponibles("f"), 502, "auth_no_disponible"),
        (pa.SesionesNoCerradas("s"), 502, "sesiones_no_cerradas"),
    ],
)
async def test_cada_rechazo_de_dominio_tiene_su_codigo(monkeypatch, error, estado, codigo):
    async def resetear(*args, **kwargs):
        raise error

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(RUTA, json={"motivo": "x"}, headers=bearer())
    assert r.status_code == estado and r.json()["detail"]["codigo"] == codigo


@pytest.mark.parametrize(
    "cuerpo",
    [
        None,
        {},
        {"motivo": None},
        {"motivo": ""},
        {"motivo": "   "},
        {"motivo": 7},
        {"motivo": ["x"]},
        {"motivo": "x" * 501},
    ],
)
async def test_sin_motivo_o_con_motivo_invalido_es_422_de_dominio_con_el_dominio_real(cuerpo):
    app, _, pool = app_de_prueba()
    async with http(app) as c:
        r = (
            await c.post(RUTA, json=cuerpo, headers=bearer())
            if cuerpo is not None
            else await c.post(RUTA, headers=bearer())
        )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "motivo_invalido"
    assert pool.conn.auditados == []


async def test_el_motivo_no_se_repite_en_la_respuesta_de_error():
    app, _, _ = app_de_prueba()
    motivo = "x" * 501
    async with http(app) as c:
        r = await c.post(RUTA, json={"motivo": motivo}, headers=bearer())
    assert motivo not in r.text


@pytest.mark.parametrize("ruta", ["/tenants/no-es-uuid/owner/reset-totp"])
async def test_tenant_que_no_es_uuid_es_422(ruta):
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(ruta, json={"motivo": "x"}, headers=bearer())
    assert r.status_code == 422


async def test_usuario_id_que_no_es_uuid_es_422():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(RUTA, json={"motivo": "x", "usuario_id": "no-es-uuid"}, headers=bearer())
    assert r.status_code == 422


async def test_sin_aal2_es_403_y_no_se_toca_nada(monkeypatch):
    llamadas = []

    async def resetear(*args, **kwargs):
        llamadas.append(1)

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(RUTA, json={"motivo": "x"}, headers=bearer(aal="aal1"))
    assert r.status_code == 403 and llamadas == []


async def test_un_owner_de_tenant_que_no_es_admin_es_403(monkeypatch):
    llamadas = []

    async def resetear(*args, **kwargs):
        llamadas.append(1)

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(
            RUTA, json={"motivo": "x"}, headers=bearer(tenant_id=TENANT, is_owner=True, is_platform_admin=False)
        )
    assert r.status_code == 403 and llamadas == []


async def test_sin_credenciales_es_401():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post(RUTA, json={"motivo": "x"}, headers={"Origin": ORIGEN})
    assert r.status_code == 401
