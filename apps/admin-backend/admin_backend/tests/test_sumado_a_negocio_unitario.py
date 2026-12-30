"""Alta y reenvío con un email que ya tiene cuenta: en vez de la invitación sale el aviso 'te sumaron a un negocio'."""

import uuid

import platform_admin as pa
import pytest

from admin_backend.tests.soporte import app_de_prueba, bearer, http
from admin_backend.tests.test_reset_totp_aviso_unitario import CorreoFalso

TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
EMAIL = "duenia@ejemplo.test"
ALTA = {"name": "Estética Sol", "slug": "estetica-sol", "owner_email": EMAIL, "owner_nombre": "Ana"}


def _falsear(monkeypatch, avisar_a):
    async def crear(*args, **kwargs):
        return pa.ResultadoAlta(tenant_id=TENANT, owner_id=uuid.uuid4(), estado=pa.INVITE_OK, avisar_a=avisar_a)

    async def reenviar(*args, **kwargs):
        return pa.ResultadoInvitacion(tenant_id=TENANT, estado=pa.INVITE_OK, avisar_a=avisar_a)

    monkeypatch.setattr(pa, "create_tenant", crear)
    monkeypatch.setattr(pa, "reenviar_invitacion", reenviar)


async def _pedir(app, ruta):
    async with http(app) as c:
        if ruta == "alta":
            return await c.post("/tenants", json=ALTA, headers=bearer())
        return await c.post(f"/tenants/{TENANT}/reenviar-invitacion", json={}, headers=bearer())


@pytest.mark.parametrize("ruta", ["alta", "reenvio"])
async def test_con_cuenta_existente_manda_el_email_de_te_sumaron(monkeypatch, ruta):
    _falsear(monkeypatch, EMAIL)
    app, _, _ = app_de_prueba()
    app.state.cliente_email = correo = CorreoFalso()
    r = await _pedir(app, ruta)
    assert r.status_code in (200, 201) and r.json()["cuenta_existente"] is True
    [mensaje] = correo.enviados
    assert mensaje["destino"] == EMAIL and "sumaron a un negocio" in mensaje["asunto"].lower()
    texto = mensaje["texto"]
    assert "Estética Sol" not in texto and str(TENANT) not in texto and "otro negocio" not in texto


@pytest.mark.parametrize("ruta", ["alta", "reenvio"])
async def test_con_cuenta_nueva_no_manda_nada(monkeypatch, ruta):
    _falsear(monkeypatch, None)
    app, _, _ = app_de_prueba()
    app.state.cliente_email = correo = CorreoFalso()
    r = await _pedir(app, ruta)
    assert r.json()["cuenta_existente"] is False and correo.enviados == []


@pytest.mark.parametrize("caso", ["sin_cliente_de_email", "proveedor_caido"])
async def test_si_el_aviso_no_sale_el_alta_igual_se_responde(monkeypatch, caso):
    _falsear(monkeypatch, EMAIL)
    app, _, _ = app_de_prueba()
    app.state.cliente_email = None if caso == "sin_cliente_de_email" else CorreoFalso(falla=True)
    r = await _pedir(app, "alta")
    assert r.status_code == 201 and r.json()["cuenta_existente"] is True
