"""La baja de una cuenta puede desactivar además su perfil de profesional."""

import asyncio
import uuid

from dashboard_backend import baja_de_atencion as b
from dashboard_backend.esquemas_staff import BajaStaff


def test_desactiva_solo_el_perfil_vinculado_del_negocio_y_lo_audita(monkeypatch):
    perfil, tenant, cuenta = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pedidos, auditado = [], []

    class Conn:
        async def fetch(self, sql, *args):
            pedidos.append((sql, args))
            return [{"id": perfil}]

    async def registrar(conn, *args):
        auditado.append(args)

    monkeypatch.setattr(b, "registrar", registrar)

    asyncio.run(b.dejar_de_atender(Conn(), tenant, cuenta))

    assert pedidos == [(b.SQL_DESACTIVAR_PERFIL, (tenant, cuenta))]
    assert "tenant_id = $1 and tenant_user_id = $2" in b.SQL_DESACTIVAR_PERFIL
    assert auditado == [("professional_deactivated", "professionals", perfil, {"campos": ["is_active"]})]


def test_sin_el_dato_no_deja_de_atender():
    assert BajaStaff().deja_de_atender is False
