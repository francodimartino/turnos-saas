"""Las rutas que escriben una ficha no sirven para leerla: sin cambios no entregan nada, sin `view_bookings` no traen
teléfono, email, notas ni campos extra, y lo que sí entrega la ficha cuenta como lectura."""

import uuid

import pytest
from turnos_observabilidad.testing import capturar_eventos

from dashboard_backend.tests.soporte import PoolFalso
from dashboard_backend.tests.soporte_clientes import ConnClientes, app_clientes
from dashboard_backend.tests.soporte_idempotencia import ClavesEnMemoria
from dashboard_backend.tests.test_clientes_unitario import TENANT, _h, http

PRIVADOS = ("phone", "email", "notas", "extra_data")
EXTRA = {"alergias": "latex"}
ALTA = {"phone": "+54 9 11 5550-0101", "name": "Ana", "email": "ana@ejemplo.test", "extra_data": EXTRA}


class ConnClientesConClaves(ClavesEnMemoria, ConnClientes):
    pass


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


def _sin_ver(conn_base):
    """El empleado gestiona clientes pero no puede ver turnos."""
    original = conn_base.fetchrow

    async def fetchrow(sql, *args):
        if "tenant_user_permissions" in sql:
            return {**conn_base.estado_staff, "tiene": args[2] != "view_bookings"}
        return await original(sql, *args)

    conn_base.fetchrow = fetchrow


def _app(conn=None, *, ve: bool):
    conn = conn or ConnClientes()
    conn.settings = {"end_customer_extra_fields": list(EXTRA)}
    if not ve:
        _sin_ver(conn)
    pool = PoolFalso()
    pool.conn = conn
    app, _, _ = app_clientes(pool=pool)
    return app, conn


def _ficha(conn, **datos):
    fila = conn._fila(
        tenant_id=TENANT,
        phone="+5491155500102",
        name="Cai",
        email="cai@ejemplo.test",
        notas="alérgica",
        extra_data='{"alergias": "latex"}',
        **datos,
    )
    conn.clientes[fila["id"]] = fila
    return fila["id"]


def _escrituras(conn):
    ficha = _ficha(conn)
    conn.clientes[ficha]["telefono_confiable"] = False
    otra = str(uuid.uuid4())
    return ficha, [
        ("patch", f"/clientes/{ficha}", {"name": "Bea"}, 200),
        ("post", f"/clientes/{ficha}/unir", {"absorber_id": otra, "email_mostrado": "cai@ejemplo.test"}, 200),
        ("post", "/clientes", {**ALTA}, 201),
        ("post", f"/clientes/{ficha}/telefono/confirmar", {"telefono": "+5491155500102"}, 200),
    ]


@pytest.mark.parametrize("cual", range(4), ids=["editar", "unir", "alta", "confirmar_telefono"])
@pytest.mark.parametrize("ve", [True, False], ids=["ve", "no_ve"])
async def test_alta_edicion_union_y_confirmacion_entregan_los_datos_privados_solo_a_quien_ve_turnos(eventos, cual, ve):
    app, conn = _app(ve=ve)
    ficha, escrituras = _escrituras(conn)
    metodo, ruta, cuerpo, estado = escrituras[cual]

    r = await getattr(http(app), metodo)(ruta, json=cuerpo, headers=_h(escribe=True))

    assert r.status_code == estado, r.text
    entregada = r.json().get("cliente", r.json())
    lecturas = [e["recurso"] for e in eventos.de("lectura_cliente")]
    if ve:
        assert entregada["phone"] is not None and entregada["extra_data"] == EXTRA
        assert lecturas == [f"cliente:{entregada['id']}"]
    else:
        assert [entregada[campo] for campo in PRIVADOS] == [None] * len(PRIVADOS)
        assert entregada["name"] is not None
        assert lecturas == []


@pytest.mark.parametrize("cuerpo", [{}, {"otra_cosa": 1}, {"extra_data": None}])
@pytest.mark.parametrize("ve", [True, False], ids=["ve", "no_ve"])
async def test_editar_sin_mandar_cambios_es_422_sin_datos(eventos, cuerpo, ve):
    app, conn = _app(ve=ve)
    ficha = _ficha(conn)

    r = await http(app).patch(f"/clientes/{ficha}", json=cuerpo, headers=_h(escribe=True))

    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "sin_cambios"), r.text
    assert "5550" not in r.text and "alérgica" not in r.text
    assert conn.auditoria == [] and eventos.de("lectura_cliente") == []


async def test_editar_sin_cambios_responde_igual_exista_o_no_la_ficha(eventos):
    """El 422 sale antes de buscar la ficha: no sirve para saber si un id existe ni de qué negocio es."""
    app, conn = _app(ve=True)
    propia = _ficha(conn)
    ajena = conn._fila(tenant_id=uuid.uuid4(), phone="+5491155500103", name="Eva")
    conn.clientes[ajena["id"]] = ajena

    respuestas = [
        await http(app).patch(f"/clientes/{ficha}", json={}, headers=_h(escribe=True))
        for ficha in (propia, ajena["id"], uuid.uuid4())
    ]

    assert {(r.status_code, r.content, r.headers["content-length"]) for r in respuestas} == {
        (422, respuestas[0].content, respuestas[0].headers["content-length"])
    }
    assert not conn.sentencias_que_contienen("end_customers")


async def test_una_edicion_que_falla_no_cuenta_como_lectura(eventos):
    app, _ = _app(ve=True)

    r = await http(app).patch(f"/clientes/{uuid.uuid4()}", json={"name": "Bea"}, headers=_h(escribe=True))

    assert r.status_code == 404
    assert eventos.de("lectura_cliente") == []


@pytest.mark.parametrize("ve", [True, False], ids=["ve", "perdio_el_permiso"])
async def test_el_alta_repetida_sigue_el_permiso_de_quien_la_repite(eventos, ve):
    conn = ConnClientesConClaves()
    app, conn = _app(conn, ve=True)
    cabeceras = {**_h(escribe=True), "Idempotency-Key": str(uuid.uuid4())}
    cuerpo = {**ALTA}
    primera = await http(app).post("/clientes", json=cuerpo, headers=cabeceras)
    assert primera.status_code == 201, primera.text
    if not ve:
        _sin_ver(conn)

    r = await http(app).post("/clientes", json=cuerpo, headers=cabeceras)

    assert r.status_code == 201 and r.headers["idempotent-replayed"] == "true", r.text
    assert r.json()["id"] == primera.json()["id"]
    assert [r.json()[c] is None for c in ("phone", "email", "extra_data")] == [not ve] * 3
    assert len(eventos.de("lectura_cliente")) == (2 if ve else 1)
