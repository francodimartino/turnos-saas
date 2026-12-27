"""Identidades del dashboard: una falla de la base o de Supabase Auth nunca es un 500 ni filtra el detalle.

Una conexión que se corta, un timeout o un error de interfaz responden 503 `servicio_no_disponible` con `Retry-After`,
en el endpoint de sesión, en los de staff (lectura y escritura) y al invitar; la Auth Admin API caída al invitar es
un error de dominio (503 reintentable o 502). Ningún caso deja una transacción a medias. Piezas simuladas, sin base.
"""

import uuid
from contextlib import asynccontextmanager

import asyncpg
import pytest

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, http, token
from dashboard_backend.tests.soporte_staff import app_staff, auth_admin_http

TENANT = uuid.uuid4()
DETALLE = "detalle interno de la base: no debe filtrarse"


class _PoolCaido:
    """Pool cuyo `acquire` falla con el error que se le pida (la base no responde)."""

    def __init__(self, error):
        self.error = error
        self.intentos = 0

    @asynccontextmanager
    async def acquire(self):
        self.intentos += 1
        raise self.error
        yield  # pragma: no cover - necesario para que sea un context manager


def _cookie(**kw):
    return {"Cookie": f"dash_acceso={token(tenant_id=TENANT, is_owner=True, aal='aal2', **kw)}"}


ERRORES = [
    OSError(DETALLE),
    TimeoutError(DETALLE),
    asyncpg.InterfaceError(DETALLE),
    asyncpg.CannotConnectNowError(DETALLE),
    asyncpg.ConnectionDoesNotExistError(DETALLE),
]


@pytest.mark.parametrize("error", ERRORES, ids=lambda e: type(e).__name__)
async def test_con_la_base_caida_sesion_y_staff_responden_503_de_dominio(error):
    pool = _PoolCaido(error)
    app, _, _ = app_de_prueba(pool=pool)
    async with http(app) as c:
        for metodo, ruta in (
            ("GET", "/auth/sesion"),
            ("GET", "/staff"),
            ("POST", f"/staff/{uuid.uuid4()}/desactivar"),
            ("PUT", f"/staff/{uuid.uuid4()}/owner"),
        ):
            r = await c.request(
                metodo,
                ruta,
                json={"is_owner": False} if ruta.endswith("/owner") else None,
                headers={**_cookie(), "Origin": ORIGEN},
            )
            assert r.status_code == 503, (metodo, ruta, r.text)
            # un timeout del pool es "servicio_ocupado"; el resto, "servicio_no_disponible"
            esperado = "servicio_ocupado" if isinstance(error, TimeoutError) else "servicio_no_disponible"
            assert r.json()["detail"]["codigo"] == esperado, (metodo, ruta)
            assert "retry-after" in r.headers
            assert DETALLE not in r.text


@pytest.mark.parametrize("estado", [500, 502, 503, 429, 401])
async def test_invitar_con_la_auth_admin_api_caida_es_error_de_dominio_y_no_deja_filas(estado):
    app, conn = app_staff(cliente_admin=auth_admin_http(uuid.uuid4(), estado=estado))
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    async with http(app) as c:
        r = await c.post(
            "/staff/invitaciones",
            json={"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []},
            headers={**_cookie(), "Origin": ORIGEN},
        )
    # Lo transitorio es 503 (reintentable); lo que la API rechaza de forma definitiva sale con la respuesta neutra de
    # "no se pudo agregar", la misma que la de una cuenta ya existente: no revela si el email tiene cuenta.
    if estado == 401:
        assert r.status_code == 409 and r.json()["detail"]["codigo"] == "staff_ya_existe", r.text
    else:
        assert r.status_code in (502, 503), r.text
        assert r.json()["detail"]["codigo"] in ("invitacion_no_enviada", "invitacion_rechazada")
    assert not any("insert into public.tenant_users" in s for s in conn.sentencias())


async def test_invitar_sin_cliente_de_auth_admin_es_503_de_dominio():
    app, conn = app_staff(cliente_admin=None)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    async with http(app) as c:
        r = await c.post(
            "/staff/invitaciones",
            json={"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []},
            headers={**_cookie(), "Origin": ORIGEN},
        )
    assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "invitaciones_no_configuradas")


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"email": ""},
        {"email": "sin-arroba", "nombre": "Ana"},
        {"email": "a@" + "x" * 300 + ".invalid", "nombre": "Ana"},
        {"email": "nuevo@ejemplo.invalid", "nombre": ""},
        {"email": "nuevo@ejemplo.invalid", "nombre": "x" * 121},
        {"email": "nuevo@ejemplo.invalid", "nombre": "Ana", "permission_keys": ["clave_inventada"]},
        {"email": "nuevo@ejemplo.invalid", "nombre": "Ana", "permission_keys": ["view_bookings"] * 51},
        {"email": "nuevo@ejemplo.invalid", "nombre": "Ana", "permission_keys": [""]},
    ],
)
async def test_invitar_con_entradas_invalidas_es_422_con_codigo_y_no_toca_la_api(cuerpo):
    peticiones: list = []
    app, conn = app_staff(cliente_admin=auth_admin_http(uuid.uuid4(), peticiones=peticiones))
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    async with http(app) as c:
        r = await c.post("/staff/invitaciones", json=cuerpo, headers={**_cookie(), "Origin": ORIGEN})
    assert r.status_code == 422, r.text
    assert peticiones == []
    assert not any("insert into public.tenant_users" in s for s in conn.sentencias())
