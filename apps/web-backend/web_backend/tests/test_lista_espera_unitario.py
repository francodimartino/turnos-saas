"""Anotarse en la lista de espera, ver y borrar los pedidos propios, con el doble en memoria de la base."""

import uuid
from datetime import date

import pytest

from web_backend.lista_espera import MAX_PEDIDOS_ACTIVOS, MAX_PEDIDOS_IP_HORA
from web_backend.politica import VERSION_POLITICA
from web_backend.tests.soporte import PROFESIONAL_1, SERVICIO_1, SERVICIO_2, TENANT_B, http
from web_backend.tests.test_reservas_unitario import (
    EMAIL,
    NOMBRE,
    OTRO_EMAIL,
    TELEFONO,
    TELEFONO_E164,
    _encabezados,
    _entrar,
    _escenario,
    _ficha,
)

LUNES = "2026-11-09"


def _cuerpo(**cambios) -> dict:
    base = {
        "servicio_id": str(SERVICIO_1),
        "profesional_id": str(PROFESIONAL_1),
        "dia": LUNES,
        "franja": "manana",
        "nombre": NOMBRE,
        "telefono": TELEFONO,
        "acepta_politica": True,
        "version_politica": VERSION_POLITICA,
    }
    base.update(cambios)
    return {k: v for k, v in base.items() if v is not ...}


async def _anotar(app, cookie, slug="sol", **cambios):
    return await http(app).post(
        f"/negocios/{slug}/lista-espera", json=_cuerpo(**cambios), headers={**_encabezados(), **cookie}
    )


async def _listar(app, cookie, slug="sol"):
    return await http(app).get(f"/negocios/{slug}/lista-espera", headers=cookie)


async def _borrar(app, cookie, pedido_id, slug="sol"):
    return await http(app).delete(f"/negocios/{slug}/lista-espera/{pedido_id}", headers={**_encabezados(), **cookie})


def _codigo(r) -> str:
    return r.json()["detail"]["codigo"]


@pytest.mark.parametrize("metodo", ["anotar", "listar", "borrar"])
async def test_sin_sesion_es_401(metodo):
    app, pool = _escenario()
    r = await {"anotar": lambda: _anotar(app, {}), "listar": lambda: _listar(app, {})}.get(
        metodo, lambda: _borrar(app, {}, uuid.uuid4())
    )()
    assert r.status_code == 401 and _codigo(r) == "sesion_invalida"
    assert pool.conn.reservas.pedidos == []


async def test_anotarse_crea_el_pedido_completa_la_ficha_y_audita_sin_datos_personales():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _anotar(app, cookie)
    assert r.status_code == 201, r.text
    cuerpo = r.json()
    assert {k: v for k, v in cuerpo.items() if k != "id"} == {
        "servicio_id": str(SERVICIO_1),
        "servicio": "Corte",
        "profesional_id": str(PROFESIONAL_1),
        "profesional": "Ana",
        "dia": LUNES,
        "franja": "manana",
        "estado": "activo",
    }
    ficha = _ficha(pool)
    assert (ficha["name"], ficha["phone"], ficha["politica_version"]) == (NOMBRE, TELEFONO_E164, VERSION_POLITICA)
    filas = [a for a in pool.conn.acceso.auditoria if a["accion"] == "web_lista_espera_anotada"]
    assert len(filas) == 1
    for dato in (NOMBRE, TELEFONO_E164, EMAIL):
        assert dato not in str(filas[0])


async def test_con_cualquiera_el_profesional_queda_nulo():
    app, _ = _escenario()
    r = await _anotar(app, await _entrar(app), profesional_id=None, franja="cualquiera")
    assert r.status_code == 201, r.text
    assert r.json()["profesional_id"] is None and r.json()["profesional"] is None


@pytest.mark.parametrize(
    ("cambios", "estado", "codigo"),
    [
        ({"acepta_politica": False}, 422, "consentimiento_requerido"),
        ({"version_politica": "vieja"}, 409, "politica_desactualizada"),
        ({"telefono": ...}, 422, "datos_requeridos"),
        ({"telefono": "abc"}, 422, "telefono_invalido"),
        ({"nombre": "   "}, 422, "nombre_invalido"),
        ({"servicio_id": str(SERVICIO_2)}, 404, "no_encontrado"),
        ({"servicio_id": str(SERVICIO_2), "profesional_id": None}, 404, "no_encontrado"),
        ({"dia": "2026-11-01"}, 422, "fecha_fuera_de_rango"),
        ({"dia": "2027-11-09"}, 422, "fecha_fuera_de_rango"),
        ({"dia": "2026-11-31"}, 422, "fecha_invalida"),
        ({"franja": "noche"}, 422, "parametros_invalidos"),
        ({"otro": 1}, 422, "parametros_invalidos"),
    ],
)
async def test_un_pedido_que_no_cumple_no_escribe_nada(cambios, estado, codigo):
    app, pool = _escenario()
    r = await _anotar(app, await _entrar(app), **cambios)
    assert (r.status_code, _codigo(r)) == (estado, codigo), r.text
    ficha = _ficha(pool)
    assert pool.conn.reservas.pedidos == [] and ficha["name"] is None and ficha["politica_version"] is None


async def test_un_pedido_repetido_no_duplica_ni_gasta_cupo():
    app, pool = _escenario()
    cookie = await _entrar(app)
    primero = await _anotar(app, cookie)
    for _ in range(MAX_PEDIDOS_IP_HORA + 1):
        repetido = await _anotar(app, cookie)
        assert repetido.status_code == 200, repetido.text
        assert repetido.json()["id"] == primero.json()["id"]
    assert len(pool.conn.reservas.pedidos) == 1


async def test_hay_tope_de_pedidos_activos_y_borrar_uno_libera_el_lugar():
    app, pool = _escenario()
    cookie = await _entrar(app)
    ids = []
    for n in range(MAX_PEDIDOS_ACTIVOS):
        r = await _anotar(app, cookie, dia=date(2026, 11, 9 + n).isoformat())
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    r = await _anotar(app, cookie, dia="2026-11-20")
    assert (r.status_code, _codigo(r)) == (409, "tope_de_pedidos_activos")
    assert (await _borrar(app, cookie, ids[0])).status_code == 204
    assert (await _anotar(app, cookie, dia="2026-11-20")).status_code == 201


async def test_hay_tope_de_pedidos_por_ip():
    app, pool = _escenario()
    cookie = await _entrar(app)
    for n in range(MAX_PEDIDOS_IP_HORA):
        r = await _anotar(app, cookie, dia=date(2026, 11, 9 + n).isoformat())
        assert r.status_code == 201, r.text
        assert (await _borrar(app, cookie, r.json()["id"])).status_code == 204
    r = await _anotar(app, cookie, dia="2026-11-30")
    assert (r.status_code, _codigo(r)) == (429, "demasiados_pedidos")
    assert int(r.headers["retry-after"]) > 0


async def test_listar_y_borrar_solo_alcanzan_los_pedidos_propios():
    app, pool = _escenario()
    cookie = await _entrar(app)
    otra = await _entrar(app, email=OTRO_EMAIL, ip="203.0.113.11")
    pedido = (await _anotar(app, cookie)).json()["id"]
    assert [p["id"] for p in (await _listar(app, cookie)).json()["pedidos"]] == [pedido]
    assert (await _listar(app, otra)).json() == {"pedidos": []}
    for ajeno in (pedido, str(uuid.uuid4()), "no-es-un-id"):
        r = await _borrar(app, otra, ajeno)
        assert (r.status_code, _codigo(r)) == (404, "no_encontrado")
    assert (await _borrar(app, cookie, pedido)).status_code == 204
    assert (await _listar(app, cookie)).json() == {"pedidos": []}
    assert (await _borrar(app, cookie, pedido)).status_code == 404
    acciones = [a["accion"] for a in pool.conn.acceso.auditoria]
    assert acciones.count("web_lista_espera_borrada") == 1


async def test_una_sesion_de_otro_negocio_no_vale():
    app, pool = _escenario()
    cookie = await _entrar(app, slug="luna", tenant=TENANT_B)
    assert (await _listar(app, cookie)).status_code == 401


async def test_los_pedidos_aparecen_en_mis_datos():
    app, _ = _escenario()
    cookie = await _entrar(app)
    pedido = (await _anotar(app, cookie)).json()
    r = await http(app).get("/negocios/sol/mis-datos", headers=cookie)
    assert r.status_code == 200, r.text
    assert r.json()["lista_espera"] == [pedido]
