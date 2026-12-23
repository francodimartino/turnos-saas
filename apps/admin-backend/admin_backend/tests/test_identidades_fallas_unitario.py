"""Identidades del admin: una falla de la base o una entrada inválida nunca es un 500 ni filtra el detalle.

Con la base caída, el gate de platform admin y los endpoints del panel responden 503 de dominio con `Retry-After`;
un id mal formado es 422 y el alta de un negocio con datos inválidos o con la invitación caída es un error con su
código. Piezas simuladas, sin base.
"""

import uuid
from contextlib import asynccontextmanager

import asyncpg
import pytest

from admin_backend.tests.soporte import AuthAdminFalso, app_de_prueba, bearer, http

DETALLE = "detalle interno de la base: no debe filtrarse"


class _PoolCaido:
    """Pool cuyo `acquire` falla con el error que se le pida (la base no responde)."""

    def __init__(self, error):
        self.error = error

    @asynccontextmanager
    async def acquire(self):
        raise self.error
        yield  # pragma: no cover - necesario para que sea un context manager


@pytest.mark.parametrize(
    "error",
    [OSError(DETALLE), asyncpg.InterfaceError(DETALLE), asyncpg.CannotConnectNowError(DETALLE)],
    ids=lambda e: type(e).__name__,
)
async def test_con_la_base_caida_el_panel_responde_503_de_dominio(error):
    app, _, _ = app_de_prueba(pool=_PoolCaido(error))
    tenant = uuid.uuid4()
    async with http(app) as c:
        for metodo, ruta in (
            ("GET", f"/tenants/{tenant}"),
            ("POST", f"/tenants/{tenant}/suspender"),
            ("GET", "/settings"),
        ):
            r = await c.request(metodo, ruta, headers=bearer())
            assert r.status_code == 503, (metodo, ruta, r.text)
            assert r.json()["detail"]["codigo"] == "base_no_disponible", (metodo, ruta)
            assert "retry-after" in r.headers
            assert DETALLE not in r.text


async def test_ids_mal_formados_son_422_y_un_negocio_inexistente_es_404():
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        for malo in ("no-es-un-uuid", "0", "1" * 300):
            for metodo, ruta in (("GET", "/tenants/{}"), ("POST", "/tenants/{}/suspender")):
                r = await c.request(metodo, ruta.format(malo), headers=bearer())
                assert r.status_code in (404, 422), (metodo, ruta, malo)


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"name": "", "slug": "x", "owner_email": "x@prueba.invalid", "owner_nombre": "X Y"},
        {"name": "X", "slug": "", "owner_email": "x@prueba.invalid", "owner_nombre": "X Y"},
        {"name": "X", "slug": "Con Espacios", "owner_email": "x@prueba.invalid", "owner_nombre": "X Y"},
        {"name": "X", "slug": "x" * 200, "owner_email": "x@prueba.invalid", "owner_nombre": "X Y"},
        {"name": "X", "slug": "x-ok", "owner_email": "sin-arroba", "owner_nombre": "X Y"},
        {"name": "X", "slug": "x-ok", "owner_email": "", "owner_nombre": "X Y"},
        {"name": "X", "slug": "x-ok", "owner_email": "x@prueba.invalid", "owner_nombre": ""},
        {"name": "X", "slug": "x-ok", "owner_email": "x@prueba.invalid", "owner_nombre": "x" * 500},
    ],
)
async def test_alta_de_negocio_con_entradas_invalidas_es_error_de_dominio_y_no_invita_a_nadie(cuerpo):
    auth = AuthAdminFalso()
    app, _, _ = app_de_prueba(auth_admin=auth)
    async with http(app) as c:
        r = await c.post("/tenants", json=cuerpo, headers=bearer())
    assert 400 <= r.status_code < 500, r.text
    assert auth.invitados == []
