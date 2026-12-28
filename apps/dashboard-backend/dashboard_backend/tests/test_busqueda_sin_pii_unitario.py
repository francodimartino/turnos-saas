"""La búsqueda de clientes (`GET /clientes?busqueda=<nombre>`) no deja el nombre buscado en ninguna salida del proceso.

Se arma el dashboard-backend con el logging real y Sentry real (transporte que captura), se hace la búsqueda con éxito
y con fallas, y se revisan stdout, stderr, todos los registros de logging y los eventos de Sentry.
"""

import io
import logging
import uuid
from contextlib import redirect_stderr, redirect_stdout

import httpx
import pytest
import sentry_sdk
from sentry_sdk.transport import Transport
from turnos_observabilidad import configurar_logging, iniciar_sentry

from dashboard_backend.tests.soporte import BASE, ORIGEN, token
from dashboard_backend.tests.soporte_clientes import app_clientes

TENANT = uuid.uuid4()
STAFF = uuid.uuid4()
NOMBRE = "Zoilo Pereyra Quintana"
DSN = "https://" + "0123456789abcdef" * 2 + "@o1.ingest.sentry.io/1"


def _h():
    return {"Cookie": "dash_acceso=" + token(user_id=STAFF, tenant_id=TENANT), "Origin": ORIGEN}


@pytest.fixture
def salidas():
    """Logging real del servicio + Sentry real con transporte que captura. Devuelve `(buffer_de_logs, eventos)`."""
    eventos: list[dict] = []
    registros: list[logging.LogRecord] = []

    class Captura(Transport):
        def capture_envelope(self, envelope):
            if envelope.get_event() is not None:
                eventos.append(envelope.get_event())

    class Recolector(logging.Handler):
        def emit(self, record):
            registros.append(record)

    buffer = io.StringIO()
    configurar_logging(stream=buffer)
    recolector = Recolector(level=logging.DEBUG)
    logging.getLogger().addHandler(recolector)
    iniciar_sentry(DSN, "turnos-dashboard-backend")
    cliente = sentry_sdk.get_client()
    opciones = {**cliente.options, "transport": Captura()}
    sentry_sdk.init(
        **{
            k: v
            for k, v in opciones.items()
            if k in ("dsn", "before_send", "send_default_pii", "server_name", "transport", "include_local_variables")
        }
    )
    yield buffer, eventos, registros
    sentry_sdk.get_client().close()
    sentry_sdk.init()
    logging.getLogger().removeHandler(recolector)


def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url=BASE)


def _nada_con_el_nombre(buffer, eventos, registros, capturado):
    assert NOMBRE not in buffer.getvalue()
    assert NOMBRE not in capturado.getvalue()
    for r in registros:
        assert NOMBRE not in r.getMessage() and NOMBRE not in str(r.__dict__)
    for e in eventos:
        assert NOMBRE not in repr(e) and NOMBRE.replace(" ", "%20") not in repr(e) and "Zoilo" not in repr(e)


async def test_la_busqueda_exitosa_no_deja_el_nombre_en_ninguna_salida(salidas, capsys):
    buffer, eventos, registros = salidas
    app, conn, _ = app_clientes()
    conn.settings = {}
    capturado = io.StringIO()
    with redirect_stdout(capturado), redirect_stderr(capturado):
        r = await _cliente(app).get("/clientes", params={"busqueda": NOMBRE}, headers=_h())
    assert r.status_code == 200, r.text
    salida = capsys.readouterr()
    assert NOMBRE not in salida.out and NOMBRE not in salida.err
    _nada_con_el_nombre(buffer, eventos, registros, capturado)


async def test_una_falla_del_servicio_en_la_busqueda_no_manda_el_nombre_a_sentry(salidas, capsys):
    from asyncpg.exceptions import TooManyConnectionsError
    from turnos_queries.consultas import SQL_LISTAR_CLIENTES

    buffer, eventos, registros = salidas
    app, conn, _ = app_clientes()
    conn.settings = {}

    async def falla(sql, *args):
        if sql == SQL_LISTAR_CLIENTES:
            raise TooManyConnectionsError("sin conexiones")
        return []

    conn.fetch = falla
    capturado = io.StringIO()
    with redirect_stdout(capturado), redirect_stderr(capturado):
        r = await _cliente(app).get("/clientes", params={"busqueda": NOMBRE}, headers=_h())
    assert r.status_code == 503, r.text
    assert eventos, "la falla tiene que llegar a Sentry para que la prueba sea real"
    salida = capsys.readouterr()
    assert NOMBRE not in salida.out and NOMBRE not in salida.err
    _nada_con_el_nombre(buffer, eventos, registros, capturado)


async def test_un_error_inesperado_en_la_busqueda_no_manda_el_nombre_a_sentry(salidas, capsys):
    from turnos_queries.consultas import SQL_LISTAR_CLIENTES

    buffer, eventos, registros = salidas
    app, conn, _ = app_clientes()
    conn.settings = {}

    async def falla(sql, *args):
        if sql == SQL_LISTAR_CLIENTES:
            raise RuntimeError("fallo inesperado")
        return []

    conn.fetch = falla
    capturado = io.StringIO()
    with redirect_stdout(capturado), redirect_stderr(capturado):
        r = await _cliente(app).get("/clientes", params={"busqueda": NOMBRE}, headers=_h())
    assert r.status_code == 500, r.text
    assert eventos, "el error tiene que llegar a Sentry para que la prueba sea real"
    salida = capsys.readouterr()
    assert NOMBRE not in salida.out and NOMBRE not in salida.err
    _nada_con_el_nombre(buffer, eventos, registros, capturado)
