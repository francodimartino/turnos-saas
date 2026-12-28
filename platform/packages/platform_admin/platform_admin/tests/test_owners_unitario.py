"""Listado de los owners de un negocio (puede haber varios) con base simulada."""

import uuid

import pytest

from platform_admin import OwnerDelNegocio, TenantNoEncontrado, listar_owners
from platform_admin.tests.falsos import ConexionFalsa, PoolFalso

TENANT = uuid.uuid4()
ACTOR = uuid.uuid4()
UNO = uuid.uuid4()
OTRO = uuid.uuid4()


def _pool(filas, tenant=1):
    return PoolFalso(ConexionFalsa(respuestas={"from public.tenants": tenant, "from public.tenant_users": filas}))


async def test_devuelve_cada_owner_con_su_id_y_si_tiene_cuenta():
    filas = [
        {"usuario_id": UNO, "nombre": "Ana Gomez", "email": "ana@correo.invalid", "tiene_cuenta": True},
        {"usuario_id": OTRO, "nombre": None, "email": "luis@correo.invalid", "tiene_cuenta": False},
    ]
    res = await listar_owners(_pool(filas), TENANT, actor_id=ACTOR)
    assert res == [
        OwnerDelNegocio(usuario_id=UNO, nombre="Ana Gomez", email="ana@correo.invalid", tiene_cuenta=True),
        OwnerDelNegocio(usuario_id=OTRO, nombre=None, email="luis@correo.invalid", tiene_cuenta=False),
    ]


async def test_sin_owners_devuelve_lista_vacia():
    assert await listar_owners(_pool([]), TENANT, actor_id=ACTOR) == []


async def test_un_negocio_inexistente_es_error_de_dominio():
    with pytest.raises(TenantNoEncontrado):
        await listar_owners(_pool([], tenant=None), TENANT, actor_id=ACTOR)


async def test_la_consulta_filtra_por_negocio_y_solo_owners():
    pool = _pool([])
    await listar_owners(pool, TENANT, actor_id=ACTOR)
    sql, args = next((s, a) for s, a in pool.usadas[0].comandos if "get_tenant_staff_identity" in s)
    assert "u.tenant_id = $1 and u.is_owner" in sql and args == (TENANT,)
