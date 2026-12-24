"""Un destino prohibido de la Auth Admin API (por `TransporteSeguro`) es un error de dominio, nunca un 500."""

import logging

import httpx
import pytest
from platform_auth import SupabaseAuthAdmin
from turnos_seguridad_http import TransporteSeguro

from admin_backend.tests.soporte import bearer, http
from admin_backend.tests.test_servicios_externos_fallas_unitario import (
    CLAVE_DE_SERVICIO,
    CUERPO_ALTA,
    MOTIVO,
    AuthAdminSimulada,
    _app_panel,
    _error_de_dominio,
    _ruta_reset,
    _sin_fuga,
)

DESTINOS = ["https://10.0.0.5", "https://169.254.169.254", "https://otro-host.ejemplo.test", "http://abc.supabase.co"]


def _auth_con_destino_prohibido(destino: str, llamadas: list) -> AuthAdminSimulada:
    def sin_red(pedido: httpx.Request) -> httpx.Response:
        llamadas.append(pedido)
        return httpx.Response(200, json={})

    auth = AuthAdminSimulada()
    transporte = TransporteSeguro(httpx.MockTransport(sin_red), hosts_extra=["abc.supabase.co"])
    auth.cliente = SupabaseAuthAdmin(destino, CLAVE_DE_SERVICIO, http=httpx.AsyncClient(transport=transporte))
    return auth


@pytest.mark.parametrize("destino", DESTINOS)
async def test_alta_con_la_auth_admin_en_un_destino_prohibido_deja_la_invitacion_pendiente(destino, caplog):
    llamadas: list = []
    app, conn, _, _ = _app_panel(_auth_con_destino_prohibido(destino, llamadas))
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/tenants", json=CUERPO_ALTA, headers=bearer())
    assert r.status_code == 201, r.text
    assert r.json()["estado_invitacion"] == "invite_pendiente"
    assert conn.acciones() == ["tenant_create", "tenant_invite_failed"]
    assert llamadas == []
    _sin_fuga(r, caplog)


@pytest.mark.parametrize("destino", DESTINOS)
async def test_reset_con_la_auth_admin_en_un_destino_prohibido_es_502_de_dominio(destino, caplog):
    llamadas: list = []
    app, conn, _, _ = _app_panel(_auth_con_destino_prohibido(destino, llamadas))
    tenant, _ = conn.crear_negocio()
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post(_ruta_reset(tenant), json=MOTIVO, headers=bearer(totp_hace=5))
    assert _error_de_dominio(r, (502, 503)) == "auth_no_disponible"
    assert llamadas == []
    _sin_fuga(r, caplog)
