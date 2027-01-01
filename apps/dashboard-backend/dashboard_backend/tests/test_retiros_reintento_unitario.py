"""Las demás rutas que retiran un Google Calendar también repiten si la base las corta, y quien no puede usarlas sigue
recibiendo 403 antes de que se mire lo que mandó.
"""

import uuid

import pytest
from asyncpg.exceptions import DeadlockDetectedError

from dashboard_backend import catalogo_profesionales as cp
from dashboard_backend import staff as s
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_calendar import app_calendar
from dashboard_backend.tests.soporte_staff import app_staff
from dashboard_backend.tests.test_calendar_revocacion_unitario import ConnConProfesionales
from dashboard_backend.tests.test_staff_reintento_unitario import ConnQueCorta

TENANT = uuid.uuid4()
YO = uuid.uuid4()


def _h(*, owner: bool = True):
    return {
        "Origin": ORIGEN,
        "Cookie": "__Host-dash_acceso="
        + token(user_id=YO, tenant_id=TENANT, is_owner=owner, aal="aal2" if owner else "aal1", totp_hace=0),
    }


class ConnBajaCortada(ConnQueCorta):
    async def fetchrow(self, sql, *args):
        if sql == s.SQL_CAMBIAR_ACTIVO:
            self._cortar()
        return await super().fetchrow(sql, *args)


def _staff(conn, *, owner=True, tiene_permiso=True):
    conn.estado_staff = {"is_owner": owner, "is_active": True, "tiene": tiene_permiso}
    pool = PoolFalso()
    pool.conn = conn
    return app_staff(pool=pool)[0]


@pytest.mark.parametrize("ruta", ["/staff/{}/permisos", "/staff/{}/owner"])
async def test_quien_no_es_owner_recibe_403_aunque_el_cuerpo_sea_invalido(ruta):
    conn = ConnQueCorta(0)
    app = _staff(conn, owner=False)
    persona = conn.agregar()
    r = await http(app).put(ruta.format(persona), json={"otra_cosa": 1}, headers=_h(owner=False))
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["codigo"] == "no_es_owner"


async def test_sin_manage_staff_desactivar_da_403_aunque_el_cuerpo_sea_invalido():
    conn = ConnBajaCortada(0)
    app = _staff(conn, owner=False, tiene_permiso=False)
    persona = conn.agregar()
    r = await http(app).post(
        f"/staff/{persona}/desactivar", json={"deja_de_atender": "quizás"}, headers=_h(owner=False)
    )
    assert r.status_code == 403, r.text


async def test_la_baja_cortada_por_la_base_se_repite_y_queda_hecha():
    conn = ConnBajaCortada(1)
    app = _staff(conn)
    persona = conn.agregar()
    r = await http(app).post(f"/staff/{persona}/desactivar", headers=_h())
    assert r.status_code == 200, r.text
    assert conn.intentos == 2 and conn.staff[persona]["is_active"] is False
    assert len(conn.auditoria) == 1


async def test_si_la_base_corta_siempre_la_baja_responde_conflicto():
    conn = ConnBajaCortada(99)
    app = _staff(conn)
    persona = conn.agregar()
    r = await http(app).post(f"/staff/{persona}/desactivar", headers=_h())
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "conflicto_concurrente"
    assert conn.intentos == 3


class ConnProfesionalCortado(ConnConProfesionales):
    """Corta la primera escritura del profesional (borrarlo o desactivarlo)."""

    cortes = 1

    def __init__(self):
        super().__init__()
        self.intentos = 0

    async def fetchrow(self, sql, *args):
        if sql == cp.SQL_BORRAR_PROFESIONAL or sql.lstrip().lower().startswith("update public.professionals"):
            self.intentos += 1
            if self.intentos <= self.cortes:
                raise DeadlockDetectedError("deadlock detected")
            if sql != cp.SQL_BORRAR_PROFESIONAL:
                return {
                    "id": args[1],
                    "tenant_id": args[0],
                    "name": "Ana",
                    "tenant_user_id": None,
                    "is_active": False,
                    "created_at": "2030-01-01T00:00:00+00:00",
                    "conectado": False,
                }
        return await super().fetchrow(sql, *args)


def _catalogo(**estado):
    conn = ConnProfesionalCortado()
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True, **estado}
    pool = PoolFalso()
    pool.conn = conn
    return app_calendar(pool=pool)[0], conn


async def test_borrar_un_profesional_cortado_por_la_base_se_repite():
    app, conn = _catalogo()
    prof = conn.agregar_profesional(TENANT)
    r = await http(app).delete(f"/profesionales/{prof}", headers=_h())
    assert r.status_code == 204, r.text
    assert conn.intentos == 2


async def test_modificar_un_profesional_cortado_por_la_base_se_repite():
    app, conn = _catalogo()
    prof = conn.agregar_profesional(TENANT)
    r = await http(app).patch(f"/profesionales/{prof}", json={"is_active": False}, headers=_h())
    assert conn.intentos == 2, r.text
    assert r.status_code == 200, r.text


async def test_sin_manage_staff_modificar_un_profesional_da_403_aunque_el_cuerpo_sea_invalido():
    app, conn = _catalogo(is_owner=False, tiene=False)
    prof = conn.agregar_profesional(TENANT)
    r = await http(app).patch(f"/profesionales/{prof}", json={"is_active": "quizás"}, headers=_h(owner=False))
    assert r.status_code == 403, r.text
