"""Un destino prohibido de la Auth Admin API (por `TransporteSeguro`) es un 503 de dominio al invitar, nunca un 500."""

import logging
import secrets

import httpx
import pytest
from platform_auth import SupabaseAuthAdmin
from turnos_seguridad_http import TransporteSeguro

from dashboard_backend.tests.soporte_staff import app_staff
from dashboard_backend.tests.test_servicios_externos_fallas_unitario import (
    CUERPO_INVITACION,
    _cookie_owner,
    _error_de_dominio,
    _sin_fuga,
    http,
)

DESTINOS = ["https://10.0.0.5", "https://169.254.169.254", "https://otro-host.ejemplo.test", "http://abc.supabase.co"]


@pytest.mark.parametrize("destino", DESTINOS)
async def test_la_invitacion_con_la_auth_admin_en_un_destino_prohibido_es_503_de_dominio(destino, caplog):
    llamadas: list = []

    def sin_red(pedido: httpx.Request) -> httpx.Response:
        llamadas.append(pedido)
        return httpx.Response(200, json={})

    transporte = TransporteSeguro(httpx.MockTransport(sin_red), hosts_extra=["abc.supabase.co"])
    auth = SupabaseAuthAdmin(
        destino, "service-role-" + secrets.token_hex(6), http=httpx.AsyncClient(transport=transporte)
    )
    app, conn = app_staff(cliente_admin=auth)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    with caplog.at_level(logging.DEBUG):
        r = await http(app).post("/staff/invitaciones", json=CUERPO_INVITACION, headers=_cookie_owner())
    assert r.status_code == 503, r.text
    assert _error_de_dominio(r, (503,)) == "invitacion_no_enviada"
    assert llamadas == []
    assert not [s for s in conn.sentencias_de_escritura() if "tenant_users" in s or "tenant_user_permissions" in s]
    _sin_fuga(r, caplog)
