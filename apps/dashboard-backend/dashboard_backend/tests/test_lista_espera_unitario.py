"""`/lista-espera`: listado y baja de pedidos sobre la conexión falsa."""

import uuid
from datetime import date, timedelta

from dashboard_backend import eventos
from dashboard_backend import lista_espera as le
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_agenda import LUNES, ConnEspera, armar

PROXIMO = date.today() + timedelta(days=30)


async def test_lista_los_pedidos_activos_del_dia_con_sus_datos():
    conn = ConnEspera()
    pedido = conn.pedido(dia=LUNES)
    conn.pedido(dia=LUNES, estado="cancelado")
    conn.pedido(dia=LUNES + timedelta(days=1))
    app, headers = armar(conn, permisos=("view_bookings",))

    r = await http(app).get("/lista-espera", params={"dia": "2030-03-04"}, headers=headers)

    assert r.status_code == 200, r.text
    assert r.json() == {
        "pedidos": [
            {
                "id": str(pedido["id"]),
                "end_customer_id": str(pedido["end_customer_id"]),
                "customer_name": "Persona inventada",
                "customer_phone": "+5491155500101",
                "service_id": str(pedido["service_id"]),
                "service_name": "Corte",
                "professional_id": None,
                "professional_name": None,
                "dia": "2030-03-04",
                "franja": "tarde",
                "created_at": "2030-03-03T08:00:00-03:00",
            }
        ],
        "limite": 100,
        "offset": 0,
    }


async def test_sin_filtro_de_dia_no_trae_los_pasados():
    conn = ConnEspera()
    conn.pedido(dia=date(2020, 1, 1))
    vigente = conn.pedido(dia=PROXIMO)
    app, headers = armar(conn)

    r = await http(app).get("/lista-espera", headers=headers)

    assert [p["id"] for p in r.json()["pedidos"]] == [str(vigente["id"])]


async def test_entregar_nombres_y_telefonos_cuenta_para_la_alerta_de_lectura_masiva(monkeypatch):
    conn = ConnEspera()
    pedido = conn.pedido()
    app, headers = armar(conn)
    leidas = []
    monkeypatch.setattr(eventos, "lectura_clientes", lambda sesion, ids: leidas.append(list(ids)))
    await http(app).get("/lista-espera", params={"dia": "2030-03-04"}, headers=headers)
    assert leidas == [[pedido["end_customer_id"]]]


async def test_parametros_con_tope():
    conn = ConnEspera()
    app, headers = armar(conn)
    for params in ({"limite": 201}, {"limite": 0}, {"offset": -1}, {"dia": "1999-12-31"}, {"dia": "mañana"}):
        r = await http(app).get("/lista-espera", params=params, headers=headers)
        assert r.status_code == 422, params
    assert le.SQL_LISTAR not in conn.sentencias()


async def test_dar_de_baja_cancela_el_pedido_y_audita_sin_datos_personales():
    conn = ConnEspera()
    pedido = conn.pedido()
    app, headers = armar(conn)

    r = await http(app).delete(f"/lista-espera/{pedido['id']}", headers=headers)

    assert r.status_code == 204, r.text
    assert pedido["estado"] == "cancelado"
    (auditoria,) = conn.auditoria
    assert auditoria[:3] == ("waitlist_entry_cancelled", "lista_espera", pedido["id"])
    assert "Persona" not in repr(auditoria) and "5491155500101" not in repr(auditoria)


async def test_un_pedido_ajeno_responde_igual_que_uno_inexistente_y_no_cambia():
    conn = ConnEspera()
    ajeno = ConnEspera()
    pedido_ajeno = ajeno.pedido()
    conn.pedidos.append(pedido_ajeno)
    propio_tenant = conn.tenant
    app, headers = armar(conn)
    original = conn._propio
    conn._propio = lambda tenant, pid: None if pid == pedido_ajeno["id"] else original(tenant, pid)

    a_ajeno = await http(app).delete(f"/lista-espera/{pedido_ajeno['id']}", headers=headers)
    a_nada = await http(app).delete(f"/lista-espera/{uuid.uuid4()}", headers=headers)

    assert a_ajeno.status_code == a_nada.status_code == 404
    assert a_ajeno.json() == a_nada.json()
    assert pedido_ajeno["estado"] == "activo" and not conn.auditoria
    assert all(args[0] == propio_tenant for sql, args in conn.ejecutado if sql in (le.SQL_DAR_DE_BAJA, le.SQL_EXISTE))


async def test_un_pedido_ya_cerrado_es_409():
    conn = ConnEspera()
    pedido = conn.pedido(estado="cumplido")
    app, headers = armar(conn)
    r = await http(app).delete(f"/lista-espera/{pedido['id']}", headers=headers)
    assert r.status_code == 409
    assert r.json()["detail"]["codigo"] == "pedido_cerrado"
    assert pedido["estado"] == "cumplido" and not conn.auditoria


async def test_la_baja_exige_approve_bookings_y_el_listado_view_bookings():
    conn = ConnEspera()
    pedido = conn.pedido()
    app, headers = armar(conn, permisos=("view_bookings",))
    assert (await http(app).delete(f"/lista-espera/{pedido['id']}", headers=headers)).status_code == 403
    app, headers = armar(conn, permisos=("approve_bookings",))
    assert (await http(app).get("/lista-espera", headers=headers)).status_code == 403
    assert pedido["estado"] == "activo"
