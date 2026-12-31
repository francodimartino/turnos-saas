"""Ninguna ruta de la administración que recibe una fecha o una hora responde 500 ante un año o un desfase extremo.

Las consultas se reemplazan por una que hace con cada instante lo mismo que el controlador de la base (pasarlo a UTC):
así un valor que allá no se puede codificar falla acá también.
"""

import uuid
from datetime import datetime, timezone

import platform_admin as pa
import pytest
import turnos_queries as tq

from admin_backend import rutas_impersonacion
from admin_backend.tests.soporte import MOTIVO, app_de_prueba, bearer, http

TENANT = uuid.uuid4()
NORMAL = "2030-03-04T10:00:00Z"
INSTANTES = [
    "0001-01-01T00:00:00+14:00",
    "0001-01-01T00:00:00Z",
    "9999-12-31T23:59:59-12:00",
    "9999-12-31T23:59:59+14:00",
]


@pytest.fixture
def escenario(monkeypatch):
    """La app con las tres consultas que reciben fechas anotando qué les llegó."""
    llegaron: list[dict] = []

    async def consulta(*_args, **kwargs):
        for valor in kwargs.values():
            if isinstance(valor, datetime) and valor.tzinfo is not None:
                valor.astimezone(timezone.utc)  # noqa: UP017 - datetime.UTC no existe en Python 3.10
        llegaron.append(kwargs)
        return []

    async def registrar(*_args, **_kwargs):
        return None

    monkeypatch.setattr(rutas_impersonacion, "registrar", registrar)
    monkeypatch.setattr(tq, "listar_bookings", consulta)
    monkeypatch.setattr(pa, "listar_audit_log", consulta)
    monkeypatch.setattr(pa, "editar_facturacion", consulta)
    app, _, _ = app_de_prueba()
    return app, llegaron


async def _pedir(app, metodo, ruta, **opciones):
    async with http(app, raise_app_exceptions=False) as c:
        return await c.request(metodo, ruta, headers=bearer(), **opciones)


def _es_parametros_invalidos(r, llegaron):
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert llegaron == []


@pytest.mark.parametrize("valor", INSTANTES)
@pytest.mark.parametrize("campo", ["desde", "hasta"])
async def test_el_registro_de_auditoria_con_un_instante_extremo_es_422(escenario, campo, valor):
    app, llegaron = escenario

    r = await _pedir(app, "GET", f"/tenants/{TENANT}/audit-log", params={campo: valor})

    _es_parametros_invalidos(r, llegaron)


@pytest.mark.parametrize("valor", INSTANTES)
@pytest.mark.parametrize("campo", ["desde", "hasta"])
async def test_los_turnos_vistos_en_nombre_del_negocio_con_un_instante_extremo_son_422(escenario, campo, valor):
    app, llegaron = escenario
    params = {"motivo": MOTIVO, "desde": NORMAL, "hasta": NORMAL, campo: valor}

    r = await _pedir(app, "POST", f"/tenants/{TENANT}/impersonar/bookings", params=params)

    _es_parametros_invalidos(r, llegaron)


@pytest.mark.parametrize("valor", ["0001-01-01", "9999-12-31"])
async def test_la_facturacion_con_una_fecha_extrema_es_422(escenario, valor):
    app, llegaron = escenario

    r = await _pedir(app, "PUT", f"/tenants/{TENANT}/facturacion", json={"paid_until": valor})

    _es_parametros_invalidos(r, llegaron)
