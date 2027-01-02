"""Alta y edición rechazadas porque el teléfono o el email ya es de otra ficha: la constancia en la auditoría.

El rechazo revela que el dato es de alguien del negocio, así que queda anotado aunque la respuesta sea un error. La base
es falsa: que lo escrito por el pedido se deshaga de verdad se prueba contra Postgres en la prueba de integración.
"""

import json
import logging
import uuid

import pytest
from turnos_observabilidad.testing import capturar_eventos

from dashboard_backend import clientes as c
from dashboard_backend import idempotencia
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_clientes import app_clientes
from dashboard_backend.tests.test_clientes_unitario import TENANT, _h
from dashboard_backend.tests.test_turnos_unitario import _con_permisos

ACCION = "customer_duplicate_rejected"
OTRA = uuid.uuid4()
PROPIA = uuid.uuid4()
TEL = "+5491155500101"
EMAIL = "ana@correo.com"
CUERPOS = {
    "phone": {"codigo": "cliente_duplicado", "mensaje": "Ya existe un cliente con ese teléfono"},
    "email": {"codigo": "cliente_existente", "mensaje": "Ya existe un cliente con ese email"},
}
# (operación, dato repetido, si el rechazo lo detecta el índice único y no la consulta previa)
CASOS = [
    ("alta", "phone", False),
    ("alta", "email", False),
    ("alta", "email", True),
    ("edicion", "phone", False),
    ("edicion", "email", False),
    ("edicion", "email", True),
]
IDS = [f"{o}-{campo}{'-indice' if indice else ''}" for o, campo, indice in CASOS]


def _app(campo, indice=False):
    app, conn, _ = app_clientes()
    conn.clientes[OTRA] = conn._fila(id=OTRA, tenant_id=TENANT, phone=TEL, name="Ana P.", email=EMAIL)
    conn.clientes[PROPIA] = conn._fila(id=PROPIA, tenant_id=TENANT, phone="+5491155500102", name="Propia")
    if campo == "phone":
        conn.duplicado = OTRA
        conn.clientes[OTRA]["email"] = None
    if indice:
        conn.choque_de_indice = OTRA
        anterior = conn.fetchval

        async def sin_ver_antes(sql, *args):
            if sql == c.SQL_EMAIL_DUPLICADO and not conn.sentencias_que_contienen("savepoint escritura_cliente"):
                return None
            return await anterior(sql, *args)

        conn.fetchval = sin_ver_antes
    return app, conn


async def _pedir(app, operacion, campo, *, clave=None):
    valor = {"phone": TEL} if campo == "phone" else {"email": EMAIL}
    cabeceras = _h(escribe=True) | ({} if clave is None else {"Idempotency-Key": clave})
    if operacion == "alta":
        cuerpo = {"phone": "+5491155500103", "name": "Nueva"} | valor
        return await http(app).post("/clientes", json=cuerpo, headers=cabeceras)
    return await http(app).patch(f"/clientes/{PROPIA}", json={"name": "Otro nombre"} | valor, headers=cabeceras)


def _rechazo(campo):
    return {"detail": CUERPOS[campo] | {"cliente_id": str(OTRA)}}


def _anotado(campo):
    return [(ACCION, "end_customers", OTRA, json.dumps({"campo": campo}))]


def _auditoria(conn):
    return [tuple(a[:4]) for a in conn.auditoria]


@pytest.mark.parametrize(("operacion", "campo", "indice"), CASOS, ids=IDS)
async def test_el_rechazo_queda_en_la_auditoria_y_se_confirma_sin_nada_del_pedido(operacion, campo, indice):
    app, conn = _app(campo, indice)
    r = await _pedir(app, operacion, campo)
    assert (r.status_code, r.json()) == (409, _rechazo(campo))
    assert _auditoria(conn) == _anotado(campo)
    orden = conn.sentencias()
    anotado = next(i for i, s in enumerate(orden) if "write_audit_log" in s)
    deshecho = orden.index("rollback to savepoint pedido_cliente")
    assert orden.index("savepoint pedido_cliente") < deshecho < anotado < orden.index("COMMIT")
    # Lo único escrito después de deshacer el pedido es la constancia.
    assert not [s for s in orden[deshecho + 1 :] if "end_customers" in s or "claves_idempotencia" in s]
    assert "ROLLBACK" not in orden


@pytest.mark.parametrize(("operacion", "campo", "indice"), CASOS, ids=IDS)
async def test_el_valor_repetido_no_queda_en_la_auditoria_ni_en_los_registros(operacion, campo, indice, caplog):
    app, conn = _app(campo, indice)
    with caplog.at_level(logging.DEBUG):
        await _pedir(app, operacion, campo)
    registros = "".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for valor in (TEL[-8:], EMAIL, "ana@"):
        assert valor not in str(conn.auditoria)
        assert valor not in registros


async def test_se_anota_igual_cuando_quien_pide_no_puede_ver_los_datos():
    app, conn = _app("phone")
    _con_permisos(conn, "manage_customers")
    r = await _pedir(app, "alta", "phone")
    assert (r.status_code, r.json()) == (409, _rechazo("phone"))
    assert _auditoria(conn) == _anotado("phone")


@pytest.mark.parametrize(("operacion", "campo", "indice"), CASOS, ids=IDS)
async def test_si_no_se_puede_anotar_no_se_revela_la_otra_ficha(operacion, campo, indice):
    app, conn = _app(campo, indice)
    anterior = conn.fetchval

    async def sin_auditoria(sql, *args):
        if "write_audit_log" in sql:
            raise OSError("sin base")
        return await anterior(sql, *args)

    conn.fetchval = sin_auditoria
    r = await _pedir(app, operacion, campo)
    assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "servicio_no_disponible")
    assert str(OTRA) not in r.text
    assert "COMMIT" not in conn.sentencias()


async def test_si_no_se_puede_confirmar_la_constancia_no_se_revela_la_otra_ficha():
    app, conn = _app("phone")
    anterior = conn.execute

    async def sin_commit(sql, *args):
        if sql == "COMMIT":
            raise OSError("sin base")
        return await anterior(sql, *args)

    conn.execute = sin_commit
    r = await _pedir(app, "alta", "phone")
    assert (r.status_code, r.json()["detail"]["codigo"]) == (503, "resultado_incierto")
    assert str(OTRA) not in r.text


async def test_con_clave_de_idempotencia_la_toma_se_deshace_y_reintentar_responde_lo_mismo():
    app, conn = _app("phone")
    anterior = conn.fetchrow

    async def con_toma(sql, *args):
        if sql == idempotencia.SQL_RECLAMAR:
            conn.ejecutado.append((sql, args))
            return {"clave": args[2]}
        return await anterior(sql, *args)

    conn.fetchrow = con_toma
    clave = str(uuid.uuid4())
    for vez in (1, 2):
        r = await _pedir(app, "alta", "phone", clave=clave)
        assert (r.status_code, r.json()) == (409, _rechazo("phone"))
        assert "idempotent-replayed" not in r.headers
        assert len(conn.auditoria) == vez
    orden = conn.sentencias()
    # La toma queda dentro de lo que se deshace: la clave no se confirma sin respuesta.
    assert orden.index("savepoint pedido_cliente") < orden.index(idempotencia.SQL_RECLAMAR)
    assert orden.index(idempotencia.SQL_RECLAMAR) < orden.index("rollback to savepoint pedido_cliente")
    assert idempotencia.SQL_GUARDAR not in orden


async def test_un_rechazo_por_otra_razon_no_confirma_nada():
    app, conn = _app("phone")
    r = await http(app).post("/clientes", json={"phone": TEL, "name": " "}, headers=_h(escribe=True))
    assert r.status_code == 422, r.text
    assert "ROLLBACK" in conn.sentencias() and "COMMIT" not in conn.sentencias()
    assert not conn.auditoria


async def test_un_alta_que_sale_bien_no_suma_constancias_de_rechazo():
    app, conn, _ = app_clientes()
    r = await http(app).post("/clientes", json={"phone": TEL, "name": "Nueva"}, headers=_h(escribe=True))
    assert r.status_code == 201, r.text
    assert [a[0] for a in conn.auditoria] == ["customer_created"]


async def test_comprobar_el_telefono_de_una_ficha_inexistente_sigue_dejando_el_acceso_denegado():
    app, conn, _ = app_clientes()
    with capturar_eventos() as eventos:
        r = await http(app).post(
            f"/clientes/{uuid.uuid4()}/telefono/confirmar", json={"telefono": TEL}, headers=_h(escribe=True)
        )
    assert r.status_code == 404, r.text
    assert eventos.tipos() == ["acceso_denegado"]
    assert not conn.auditoria


# Textos que la base no puede guardar: un NUL o un sustituto suelto.
NO_GUARDABLES = {"nul": "a\x00", "sustituto": "a\ud800"}
CAMPOS_CON_TEXTO = {
    "extra_data": ("extra_data_invalido", lambda malo: {"extra_data": {"apodo": malo}}),
    "extra_data-clave": ("extra_data_invalido", lambda malo: {"extra_data": {malo: "x"}}),
    "name": ("nombre_invalido", lambda malo: {"name": malo}),
    "notas": ("notas_invalidas", lambda malo: {"notas": malo}),
    "email": ("email_invalido", lambda malo: {"email": f"{malo}@correo.com"}),
    "phone": ("telefono_invalido", lambda malo: {"phone": malo}),
}


@pytest.mark.parametrize("malo", list(NO_GUARDABLES.values()), ids=list(NO_GUARDABLES))
@pytest.mark.parametrize("campo", list(CAMPOS_CON_TEXTO))
@pytest.mark.parametrize("operacion", ["alta", "edicion"])
@pytest.mark.parametrize("repetido", ["phone", "email"])
async def test_un_texto_que_la_base_no_guarda_responde_igual_exista_o_no_el_dato(operacion, campo, malo, repetido):
    # Las notas no se cargan en el alta, y un campo no se prueba como repetido y como inválido a la vez.
    if (operacion == "alta" and campo == "notas") or campo == repetido:
        pytest.skip("combinación que no aplica")
    codigo, cambios = CAMPOS_CON_TEXTO[campo]
    respuestas = []
    for existe in (True, False):
        app, conn = _app(repetido)
        conn.settings = {c.CAMPOS_EXTRA_SETTING: ["apodo"]}
        if not existe:
            conn.duplicado = None
            del conn.clientes[OTRA]
        valor = {"phone": TEL} if repetido == "phone" else {"email": EMAIL}
        base = {"phone": "+5491155500103", "name": "Nueva"} if operacion == "alta" else {}
        # `json.dumps` escapa el sustituto suelto; el cliente HTTP no podría codificarlo.
        cuerpo = json.dumps(base | valor | cambios(malo))
        cabeceras = _h(escribe=True) | {"Content-Type": "application/json"}
        if operacion == "alta":
            r = await http(app).post("/clientes", content=cuerpo, headers=cabeceras)
        else:
            r = await http(app).patch(f"/clientes/{PROPIA}", content=cuerpo, headers=cabeceras)
        assert r.status_code == 422, r.text
        assert not conn.sentencias_que_contienen(c.SQL_DUPLICADO)
        assert not conn.sentencias_que_contienen(c.SQL_EMAIL_DUPLICADO)
        assert not conn.auditoria
        respuestas.append(r.json())
    assert respuestas[0] == respuestas[1]
    detalle = respuestas[0]["detail"]
    # El esquema de entrada puede frenarlo antes que el dominio; si llega al dominio, el código es el del campo.
    assert detalle["codigo"] in (codigo, "parametros_invalidos")
