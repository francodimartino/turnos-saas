"""Fallas de la base y carreras al editar un cliente (PATCH /clientes/{id}), sin base real.

Una falla del servicio (conexión, recursos, apagado, E/S: clases 08, 53, 57 y 58, interfaz y red) en cualquier punto del
recorrido responde 503 con código y llega a Sentry; un error de dato nunca es 503 (reintentar no lo arregla); una ficha
anonimizada o unida entre la lectura y la escritura es 409 con código.
"""

import uuid

import pytest
from asyncpg.exceptions import (
    CharacterNotInRepertoireError,
    CrashShutdownError,
    InterfaceError,
    TooManyConnectionsError,
)

from dashboard_backend import app as modulo_app
from dashboard_backend import clientes as c
from dashboard_backend.tests.soporte import ORIGEN, http, token
from dashboard_backend.tests.soporte_clientes import app_clientes

TENANT = uuid.uuid4()
STAFF = uuid.uuid4()


def _h():
    return {"Cookie": "__Host-dash_acceso=" + token(user_id=STAFF, tenant_id=TENANT), "Origin": ORIGEN}


def _ficha(conn):
    fila = conn._fila(tenant_id=TENANT, phone="+5491155500101", name="Cliente", email="viejo@correo.com")
    conn.clientes[fila["id"]] = fila
    return fila


def _fallar_en(conn, objetivo, error):
    """Hace que la sentencia `objetivo` (texto exacto o fragmento) lance `error`; todo lo demás sigue igual."""

    def _coincide(sql):
        return sql == objetivo or objetivo in sql

    for nombre in ("fetchrow", "fetchval", "fetch", "execute"):
        original = getattr(conn, nombre)

        async def envuelta(sql, *args, _original=original):
            if _coincide(sql):
                raise error
            return await _original(sql, *args)

        setattr(conn, nombre, envuelta)


@pytest.fixture
def capturadas(monkeypatch):
    lista = []
    monkeypatch.setattr(modulo_app.sentry_sdk, "capture_exception", lista.append)
    return lista


async def _patch(app, ficha, cuerpo):
    return await http(app).patch(f"/clientes/{ficha['id']}", json=cuerpo, headers=_h())


# (qué sentencia falla, cuerpo del PATCH que la recorre)
LECTURAS_PREVIAS = {
    "sesion_y_permiso": ("from public.tenants t", {"name": "Otro"}),
    "ficha_actual": (c.SQL_DETALLE, {"name": "Otro"}),
    "configuracion_de_campos": (c.SQL_SETTINGS, {"extra_data": {"a": "b"}}),
    "bloqueo_por_email": (c.SQL_BLOQUEO_ALTA, {"email": "nuevo@correo.com"}),
    "busqueda_de_email_repetido": (c.SQL_EMAIL_DUPLICADO, {"email": "nuevo@correo.com"}),
    "busqueda_de_telefono_repetido": (c.SQL_DUPLICADO, {"phone": "+54 9 11 5550-0199"}),
    "escritura": (c.SQL_ACTUALIZAR, {"email": "nuevo@correo.com"}),
    "auditoria": ("write_audit_log", {"email": "nuevo@correo.com"}),
    "lectura_de_canales": (c.SQL_CANALES, {"email": "nuevo@correo.com"}),
}


@pytest.mark.parametrize("paso", list(LECTURAS_PREVIAS), ids=list(LECTURAS_PREVIAS))
async def test_una_falla_del_servicio_en_cualquier_paso_responde_503_con_codigo_y_llega_a_sentry(paso, capturadas):
    objetivo, cuerpo = LECTURAS_PREVIAS[paso]
    app, conn, _ = app_clientes()
    conn.settings = {}
    ficha = _ficha(conn)
    _fallar_en(conn, objetivo, TooManyConnectionsError("detalle interno de la base"))

    r = await _patch(app, ficha, cuerpo)

    assert r.status_code == 503, r.text
    assert r.json()["detail"]["codigo"] == "servicio_no_disponible"
    assert "detalle interno" not in r.text
    assert [type(e) for e in capturadas] == [TooManyConnectionsError]


@pytest.mark.parametrize(
    "error",
    [
        TooManyConnectionsError("x"),
        CrashShutdownError("x"),
        InterfaceError("x"),
        ConnectionResetError("x"),
        OSError("x"),
    ],
    ids=["53", "57", "interfaz", "red", "os"],
)
async def test_los_errores_de_servicio_son_503(error, capturadas):
    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    _fallar_en(conn, c.SQL_DETALLE, error)
    r = await _patch(app, ficha, {"name": "Otro"})
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "servicio_no_disponible"
    assert capturadas == [error]


async def test_un_error_de_dato_de_la_base_no_es_503_y_sale_como_422_con_codigo():
    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    _fallar_en(conn, c.SQL_ACTUALIZAR, CharacterNotInRepertoireError("detalle interno"))
    r = await _patch(app, ficha, {"name": "Otro"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "valor_invalido"
    assert "detalle interno" not in r.text


@pytest.mark.parametrize("campo", ["name", "phone"])
async def test_un_nul_en_el_nombre_es_422_en_el_dominio_antes_de_tocar_la_base(campo):
    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    antes = len(conn.ejecutado)
    valor = "a\u0000b" if campo == "name" else "+54 9 11 5550\u00000199"
    r = await _patch(app, ficha, {campo: valor})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] in ("nombre_invalido", "telefono_invalido")
    assert not [s for s, _ in conn.ejecutado[antes:] if "update public.end_customers" in s]


async def test_el_nul_en_el_nombre_tambien_se_rechaza_en_el_alta():
    app, conn, _ = app_clientes()
    r = await http(app).post("/clientes", json={"phone": "+54 9 11 5550-0101", "name": "a\u0000b"}, headers=_h())
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "nombre_invalido"
    assert not conn.sentencias_que_contienen("insert into public.end_customers")


async def test_si_la_ficha_se_anonimiza_entre_la_lectura_y_la_escritura_es_409_con_codigo():
    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    original = conn.fetchrow

    async def sin_fila(sql, *args):
        if sql == c.SQL_ACTUALIZAR:
            return None  # otro request la anonimizó o la unió y confirmó antes de este UPDATE
        return await original(sql, *args)

    conn.fetchrow = sin_fila
    r = await _patch(app, ficha, {"name": "Otro"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "cliente_anonimizado"
    assert not conn.auditoria


# --- el COMMIT ocurre antes de responder --------------------------------------------------------------------------


async def test_si_falla_el_commit_el_panel_no_ve_un_200_y_responde_503_resultado_incierto(capturadas):
    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    _fallar_en(conn, "COMMIT", TooManyConnectionsError("detalle interno de la base"))

    r = await _patch(app, ficha, {"name": "Otro"})

    assert r.status_code == 503, r.text
    assert r.json()["detail"]["codigo"] == "resultado_incierto"
    assert "detalle interno" not in r.text
    assert "nada se modificó" not in r.text.lower() and "revirtió" not in r.text.lower()
    assert [type(e) for e in capturadas] == [TooManyConnectionsError]


async def test_el_commit_fallido_tambien_se_informa_en_los_endpoints_de_lectura(capturadas):
    app, conn, _ = app_clientes()
    _fallar_en(conn, "COMMIT", ConnectionResetError("x"))
    r = await http(app).get("/clientes", headers=_h())
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "resultado_incierto"


async def test_todo_endpoint_que_abre_una_transaccion_la_confirma_antes_de_enviar_la_respuesta():
    """La dependencia con `yield` hace el COMMIT al cerrarse: con el alcance por defecto cierra después de responder."""
    import inspect
    from typing import get_type_hints

    app, _, _ = app_clientes()
    incorrectas = []

    def recorrer(dependiente, ruta):
        for dep in dependiente.dependencies:
            llamada = dep.call
            abre_transaccion = inspect.isasyncgenfunction(llamada) and "Transaccion" in str(
                get_type_hints(llamada).get("return")
            )
            if abre_transaccion and getattr(dep, "scope", None) != "function":
                incorrectas.append((ruta, llamada.__name__))
            recorrer(dep, ruta)

    rutas_con_transaccion = 0
    for incluida in app.routes:
        # Los routers incluidos conservan sus rutas (y el alcance de cada dependencia) en `original_router`.
        origen = getattr(incluida, "original_router", None)
        for ruta in origen.routes if origen is not None else [incluida]:
            dependiente = getattr(ruta, "dependant", None)
            if dependiente is not None:
                recorrer(dependiente, ruta.path)
                rutas_con_transaccion += 1
    assert rutas_con_transaccion > 10
    assert incorrectas == []


# --- errores del cliente y conflictos de concurrencia -------------------------------------------------------------


async def test_un_dato_que_asyncpg_no_puede_enviar_es_422_con_codigo_y_no_503():
    # `asyncpg.exceptions.DataError` es la clase 22 (datos): hereda de PostgresError, no de InterfaceError.
    from asyncpg.exceptions import DataError

    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    _fallar_en(conn, c.SQL_ACTUALIZAR, DataError("detalle interno"))
    r = await _patch(app, ficha, {"name": "Otro"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "valor_invalido"
    assert "detalle interno" not in r.text


def test_los_errores_de_programacion_o_configuracion_del_cliente_no_son_fallas_del_servicio():
    from asyncpg.exceptions import ClientConfigurationError, DataError

    from dashboard_backend.errores_db import es_falla_del_servicio

    assert not es_falla_del_servicio(ClientConfigurationError("x"))
    assert not es_falla_del_servicio(DataError("x"))
    assert es_falla_del_servicio(InterfaceError("x")) and es_falla_del_servicio(OSError("x"))


@pytest.mark.parametrize("donde", [c.SQL_ACTUALIZAR, "COMMIT"], ids=["escritura", "commit"])
@pytest.mark.parametrize("error", ["deadlock", "serializacion"])
async def test_un_deadlock_o_conflicto_de_serializacion_es_409_con_codigo_y_se_puede_reintentar(
    donde, error, capturadas
):
    from asyncpg.exceptions import DeadlockDetectedError, SerializationError

    app, conn, _ = app_clientes()
    ficha = _ficha(conn)
    _fallar_en(conn, donde, DeadlockDetectedError("x") if error == "deadlock" else SerializationError("x"))
    r = await _patch(app, ficha, {"name": "Otro"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["codigo"] == "conflicto_concurrente"
    assert capturadas == []
