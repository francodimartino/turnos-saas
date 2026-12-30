"""Datos de visitas en `GET /clientes` y `GET /clientes/{id}` sobre la conexión falsa."""

import uuid
from datetime import datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)

from turnos_dominio.visitas import SQL_TURNOS_DE_CLIENTES

from dashboard_backend.tests.soporte import http, token
from dashboard_backend.tests.soporte_clientes import app_clientes

UTC = timezone.utc  # noqa: UP017
CAMPOS_FILA = {"ultima_visita", "proximo_turno", "para_recuperar"}


def _ahora():
    return datetime.now(UTC)


def _preparar(conn, cantidad_de_fichas):
    tenant = uuid.uuid4()
    conn.estado_tenant = {**conn.estado_tenant, "is_owner": True}
    fichas = []
    for _ in range(cantidad_de_fichas):
        fila = conn._fila(tenant_id=tenant, name="Ficha inventada")
        conn.clientes[fila["id"]] = fila
        fichas.append(fila["id"])
    headers = {"Cookie": "__Host-dash_acceso=" + token(tenant_id=tenant, is_owner=True, aal="aal2")}
    return tenant, fichas, headers


def _turno(conn, tenant, cliente, hace_dias, status="confirmed"):
    inicio = _ahora() - timedelta(days=hace_dias)
    conn.turnos.append(
        {
            "tenant_id": tenant,
            "end_customer_id": cliente,
            "inicio": inicio,
            "fin": inicio + timedelta(hours=1),
            "status": status,
            "pending_expires_at": None,
        }
    )


async def test_la_lista_resuelve_las_visitas_con_una_sola_consulta_para_toda_la_pagina():
    app, conn, _ = app_clientes()
    tenant, fichas, headers = _preparar(conn, 5)
    for hace in (140, 120, 100):
        _turno(conn, tenant, fichas[0], hace)
    _turno(conn, tenant, fichas[1], -3)

    r = await http(app).get("/clientes", params={"limite": 4}, headers=headers)

    assert r.status_code == 200
    filas = {f["id"]: f for f in r.json()["clientes"]}
    consultas = [args for sql, args in conn.ejecutado if sql == SQL_TURNOS_DE_CLIENTES]
    assert len(consultas) == 1
    assert consultas[0][0] == tenant
    assert consultas[0][1] == fichas[:4]
    assert all(set(f) >= CAMPOS_FILA for f in filas.values())
    assert filas[str(fichas[0])]["para_recuperar"] is True
    assert filas[str(fichas[0])]["ultima_visita"] is not None
    assert filas[str(fichas[1])]["proximo_turno"].endswith("+00:00")
    assert filas[str(fichas[1])]["ultima_visita"] is None
    assert {k: filas[str(fichas[2])][k] for k in CAMPOS_FILA} == {
        "ultima_visita": None,
        "proximo_turno": None,
        "para_recuperar": False,
    }


async def test_una_pagina_vacia_no_consulta_turnos():
    app, conn, _ = app_clientes()
    _, _, headers = _preparar(conn, 0)
    r = await http(app).get("/clientes", headers=headers)
    assert r.json()["clientes"] == []
    assert SQL_TURNOS_DE_CLIENTES not in conn.sentencias()


async def test_la_ficha_trae_cantidad_ultima_proximo_e_intervalo():
    app, conn, _ = app_clientes()
    tenant, (cliente,), headers = _preparar(conn, 1)
    for hace in (60, 40, 20):
        _turno(conn, tenant, cliente, hace)
    _turno(conn, tenant, cliente, -7)

    ficha = (await http(app).get(f"/clientes/{cliente}", headers=headers)).json()

    assert (ficha["visitas"], ficha["intervalo_dias"], ficha["para_recuperar"]) == (3, 20, False)
    assert ficha["ultima_visita"] is not None and ficha["proximo_turno"] is not None
    assert "extra_data" in ficha


async def test_la_ficha_con_dos_visitas_no_tiene_intervalo():
    app, conn, _ = app_clientes()
    tenant, (cliente,), headers = _preparar(conn, 1)
    for hace in (40, 20):
        _turno(conn, tenant, cliente, hace)
    ficha = (await http(app).get(f"/clientes/{cliente}", headers=headers)).json()
    assert (ficha["visitas"], ficha["intervalo_dias"]) == (2, None)
