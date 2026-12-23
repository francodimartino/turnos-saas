"""Slug, credencial del bot y settings de plataforma piden un TOTP reciente: borde de ventana, marca rara y aal."""

import asyncio
import time
import uuid

import platform_admin as pa
import pytest

from admin_backend.tests.soporte import app_de_prueba, bearer, config_prueba, http

TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
VENTANA = 300
CODIGO = "reautenticacion_requerida"

RUTAS = {
    "slug": ("POST", f"/tenants/{TENANT}/slug", {"slug": "nuevo-sol"}, "cambiar_slug"),
    "bot": (
        "PUT",
        f"/tenants/{TENANT}/integraciones/telegram_bot",
        {"config": {}, "secret": "valor-de-prueba"},
        "cargar_integracion_tenant",
    ),
    "setting": ("PUT", "/settings/tenant_deletion_grace_period_days", {"valor": 45}, "editar_setting"),
}


@pytest.fixture
def llamadas(monkeypatch):
    vistas: list[str] = []

    def doble(nombre):
        async def _f(*args, **kwargs):
            vistas.append(nombre)
            if nombre == "cambiar_slug":
                return pa.ResultadoCambioSlug(tenant_id=TENANT, slug_anterior="sol", slug_nuevo="nuevo-sol")
            if nombre == "cargar_integracion_tenant":
                return pa.ResultadoIntegracion(
                    integration_id=uuid.uuid4(), tenant_id=TENANT, integration_type="telegram_bot", webhook_key="k"
                )
            return {"key": "tenant_deletion_grace_period_days", "desde": 30, "hasta": 45}

        return _f

    for _, _, _, funcion in RUTAS.values():
        monkeypatch.setattr(pa, funcion, doble(funcion))
    return vistas


async def _llamar(app, nombre, **token):
    metodo, ruta, cuerpo, _ = RUTAS[nombre]
    async with http(app) as c:
        return await c.request(metodo, ruta, json=cuerpo, headers=bearer(**token))


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_con_un_totp_reciente_se_ejecuta(llamadas, nombre):
    app, _, _ = app_de_prueba()
    r = await _llamar(app, nombre, totp_hace=5)
    assert r.status_code == 200, r.text
    assert llamadas == [RUTAS[nombre][3]]


@pytest.mark.parametrize("nombre", list(RUTAS))
@pytest.mark.parametrize("token", [{"totp_hace": None}, {"totp_hace": 24 * 3600}, {"totp_hace": -3600}])
async def test_sin_marca_vencida_o_en_el_futuro_responde_403_y_no_cambia_nada(llamadas, nombre, token):
    app, _, _ = app_de_prueba()
    r = await _llamar(app, nombre, **token)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == CODIGO
    assert llamadas == []


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_sin_aal2_responde_el_403_de_mfa(llamadas, nombre):
    app, _, _ = app_de_prueba()
    r = await _llamar(app, nombre, aal="aal1", totp_hace=0)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] != CODIGO
    assert llamadas == []


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_el_borde_de_la_ventana_es_300_vale_y_301_no(llamadas, nombre):
    ahora = int(time.time())
    reloj = {"t": float(ahora)}
    app, _, _ = app_de_prueba(config=config_prueba(reautenticacion_totp_seg=VENTANA, reloj_sesion=lambda: reloj["t"]))
    amr = [{"method": "totp", "timestamp": ahora}]
    reloj["t"] = ahora + 300
    assert (await _llamar(app, nombre, amr=amr)).status_code == 200
    reloj["t"] = ahora + 301
    r = await _llamar(app, nombre, amr=amr)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == CODIGO
    assert llamadas == [RUTAS[nombre][3]]


@pytest.mark.parametrize("nombre", list(RUTAS))
async def test_un_cuerpo_invalido_sin_totp_reciente_no_llega_al_dominio(llamadas, nombre):
    app, _, _ = app_de_prueba()
    metodo, ruta, _, _ = RUTAS[nombre]
    async with http(app) as c:
        r = await c.request(metodo, ruta, json={}, headers=bearer(totp_hace=None))
    assert r.status_code in (403, 422)
    assert llamadas == []


async def test_pedidos_simultaneos_con_y_sin_totp_reciente_no_se_mezclan(llamadas):
    app, _, _ = app_de_prueba()
    pedidos = [_llamar(app, "setting", totp_hace=None if i % 2 else 1) for i in range(20)]
    estados = [r.status_code for r in await asyncio.gather(*pedidos)]
    assert estados == [200 if i % 2 == 0 else 403 for i in range(20)]
    assert len(llamadas) == 10


async def test_las_lecturas_siguen_sin_pedir_reautenticacion(monkeypatch):
    async def listar(*args, **kwargs):
        return {}

    monkeypatch.setattr(pa, "listar_settings", listar)
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.get("/settings", headers=bearer(totp_hace=None))
    assert r.status_code == 200
