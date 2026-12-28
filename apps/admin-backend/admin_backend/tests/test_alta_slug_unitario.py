"""POST /tenants: el slug del alta se valida con el dominio real (3 a 40 caracteres) y responde 422 con su código."""

import pytest

from admin_backend.tests.soporte import app_de_prueba, bearer, http

BASE = {"name": "Sol", "owner_email": "dueña@ejemplo.test", "owner_nombre": "Lucía Gómez"}


@pytest.mark.parametrize(
    ("slug", "codigo"),
    [
        ("admin\n", "slug_invalido"),
        ("mi-negocio\n", "slug_invalido"),
        (" mi-negocio", "slug_invalido"),
        ("Mi-Negocio", "slug_invalido"),
        ("ab", "slug_invalido"),
        ("", "slug_invalido"),
        ("a" * 41, "slug_invalido"),
        ("a" * 100, "slug_invalido"),
        ("negocío", "slug_invalido"),
        ("admin", "slug_reservado"),
        ("banco-nacion", "slug_reservado"),
        ("www", "slug_reservado"),
    ],
)
async def test_el_alta_rechaza_un_slug_invalido_o_reservado_con_422_y_su_codigo(slug, codigo):
    # sin monkeypatch: el dominio real valida antes de tocar la base
    app, _, _ = app_de_prueba()
    async with http(app) as c:
        r = await c.post("/tenants", json={**BASE, "slug": slug}, headers=bearer())
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == codigo
