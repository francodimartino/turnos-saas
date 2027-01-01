"""Quitar un permiso o el rol de owner se repite si la base corta la transacción por un cruce de candados.

Guardar una conexión de Calendar y estas quitas toman los candados en el mismo orden (ARCHITECTURE.md §7.1), pero borrar
o desactivar un perfil a la vez todavía puede cruzarse con ellas. La ruta repite la operación entera; si no puede,
responde un error, nunca un éxito.
"""

import uuid

import pytest
from asyncpg.exceptions import DeadlockDetectedError, SerializationError

from dashboard_backend import staff as s
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_staff import ConnStaff, app_staff

TENANT = uuid.uuid4()
YO = uuid.uuid4()


class ConnQueCorta(ConnStaff):
    """Corta con `error` las primeras `cortes` veces que se escribe el cambio de permisos o de owner."""

    def __init__(self, cortes: int, error: type[Exception] = DeadlockDetectedError):
        super().__init__()
        self.cortes = cortes
        self.error = error
        self.intentos = 0

    def _cortar(self) -> None:
        self.intentos += 1
        if self.intentos <= self.cortes:
            raise self.error("deadlock detected")

    async def execute(self, sql, *args):
        if sql == s.SQL_QUITAR_PERMISOS:
            self._cortar()
        await super().execute(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == s.SQL_CAMBIAR_OWNER:
            self._cortar()
        return await super().fetchrow(sql, *args)


def _entorno(cortes: int, error: type[Exception] = DeadlockDetectedError):
    conn = ConnQueCorta(cortes, error)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    pool = PoolFalso()
    pool.conn = conn
    app, _ = app_staff(pool=pool)
    return app, conn


def _h():
    return {
        "Origin": ORIGEN,
        "Cookie": "__Host-dash_acceso=" + token(user_id=YO, tenant_id=TENANT, is_owner=True, aal="aal2", totp_hace=0),
    }


def _quitar_ver_turnos(app, persona):
    return http(app).put(f"/staff/{persona}/permisos", json={"permission_keys": []}, headers=_h())


def _quitar_owner(app, persona):
    return http(app).put(f"/staff/{persona}/owner", json={"is_owner": False}, headers=_h())


@pytest.mark.parametrize("error", [DeadlockDetectedError, SerializationError])
async def test_la_quita_de_permisos_cortada_por_la_base_se_repite_y_queda_hecha(error):
    app, conn = _entorno(1, error)
    persona = conn.agregar(permisos=("view_bookings",))
    r = await _quitar_ver_turnos(app, persona)
    assert r.status_code == 200, r.text
    assert conn.intentos == 2
    assert conn.staff[persona]["permission_keys"] == []
    # La primera es la del chequeo previo; después, la cortada y la que queda.
    assert [x for x in conn.sentencias() if x in ("COMMIT", "ROLLBACK")] == ["COMMIT", "ROLLBACK", "COMMIT"]
    assert len(conn.auditoria) == 1


async def test_la_quita_de_owner_cortada_por_la_base_se_repite_y_queda_hecha():
    app, conn = _entorno(1)
    persona = conn.agregar(is_owner=True)
    r = await _quitar_owner(app, persona)
    assert r.status_code == 200, r.text
    assert conn.intentos == 2 and conn.staff[persona]["is_owner"] is False


@pytest.mark.parametrize("pedir", [_quitar_ver_turnos, _quitar_owner])
async def test_si_la_base_corta_siempre_responde_conflicto_y_no_exito(pedir):
    app, conn = _entorno(99)
    persona = conn.agregar(is_owner=pedir is _quitar_owner, permisos=("view_bookings",))
    r = await pedir(app, persona)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "conflicto_concurrente"
    assert conn.intentos == 3
    assert conn.sentencias().count("COMMIT") == 1  # solo la del chequeo previo
    assert conn.auditoria == []
