"""Al desconectar el calendario de un profesional o borrar al profesional, la revocación del permiso de Google queda
anotada en la cola de retiros, en la misma transacción que borra la conexión: el panel no lee el token ni habla con
Google, así que un proceso que se reinicia no la pierde. La termina el enviador (`retiro_calendario`), y cuándo se
revoca lo decide la base. Google va simulado: ningún test sale a la red."""

import json
import secrets
import uuid
from contextlib import asynccontextmanager

import asyncpg.exceptions as pgx
import pytest
from platform_calendar import ErrorConfiguracionCalendar

from dashboard_backend import catalogo_profesionales as cp
from dashboard_backend import conexion_calendar as rc
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_calendar import ConnCalendar, app_calendar

TENANT = uuid.uuid4()
OTRO_TENANT = uuid.uuid4()
YO = uuid.uuid4()


class ConnConProfesionales(ConnCalendar):
    """ConnCalendar que además borra profesionales (el SQL de `catalogo_profesionales`).

    `borrado_bloqueado` simula que la base rechaza el DELETE por una FK (p. ej. con turnos).
    """

    def __init__(self):
        super().__init__()
        self.borrado_bloqueado = False

    async def fetchval(self, sql, *args):
        if "pg_advisory_xact_lock" in sql:
            self.ejecutado.append((sql, args))
            return None
        if sql == cp.SQL_EXISTE_PROFESIONAL:
            self.ejecutado.append((sql, args))
            tenant_id, professional_id = args
            p = self.profesionales.get(professional_id)
            return 1 if p is not None and p["tenant_id"] == tenant_id else None
        return await super().fetchval(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == cp.SQL_BORRAR_PROFESIONAL:
            self.ejecutado.append((sql, args))
            if self.borrado_bloqueado:
                raise pgx.ForeignKeyViolationError("detalle interno")
            tenant_id, professional_id = args
            p = self.profesionales.get(professional_id)
            if p is None or p["tenant_id"] != tenant_id:
                return None
            del self.profesionales[professional_id]
            return {"id": professional_id}
        return await super().fetchrow(sql, *args)


def _entorno(fabrica=None):
    conn = ConnConProfesionales()
    pool = PoolFalso()
    pool.conn = conn
    app, _, google = app_calendar(pool=pool, fabrica=fabrica)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    return app, conn, google


def _h():
    return {
        "Origin": ORIGEN,
        "Cookie": "__Host-dash_acceso=" + token(user_id=YO, tenant_id=TENANT, is_owner=True, aal="aal2"),
    }


def _desconectar(app, prof):
    return http(app).delete(f"/profesionales/{prof}/calendar", headers=_h())


def _borrar(app, prof):
    return http(app).delete(f"/profesionales/{prof}", headers=_h())


def _anotados(conn):
    return [(f["professional_id"], f["secret"]) for f in conn.en_cola]


def _confirmado_con_la_anotacion(conn) -> bool:
    """La anotación y el borrado van en una sola sentencia; entre ella y su COMMIT no hay ningún ROLLBACK."""
    sentencias = conn.sentencias()
    i = sentencias.index(rc.SQL_DESCONECTAR_EN_COLA)
    fin = next(s for s in sentencias[i:] if s in ("COMMIT", "ROLLBACK"))
    return fin == "COMMIT"


@pytest.mark.parametrize("via", [_desconectar, _borrar])
async def test_la_revocacion_queda_anotada_en_la_transaccion_que_borra_la_conexion(via):
    app, conn, google = _entorno()
    refresh = "rt-" + secrets.token_urlsafe(12)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, refresh)
    r = await via(app, prof)
    assert r.status_code in (200, 204), r.text
    assert conn.integraciones == {}
    assert _anotados(conn) == [(prof, json.dumps({"refresh_token": refresh}))]
    assert _confirmado_con_la_anotacion(conn)
    # Nada queda en la memoria del proceso: ni se lee el token ni se habla con Google, tampoco después de responder.
    assert google.pedidos == []
    assert not any("get_integration_secret" in s or "delete_professional_integration" in s for s in conn.sentencias())
    assert ("disconnect_google_calendar", prof) in conn.auditoria
    assert refresh not in r.text


async def test_la_respuesta_de_desconectar_no_cambia():
    app, conn, _ = _entorno()
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    r = await _desconectar(app, prof)
    assert r.json() == {"profesional_id": str(prof), "conectado": False, "habia_conexion": True}
    assert (await _desconectar(app, prof)).json()["habia_conexion"] is False
    assert len(conn.en_cola) == 1


@pytest.mark.parametrize("via", [_desconectar, _borrar])
async def test_sin_conexion_no_se_anota_nada(via):
    app, conn, google = _entorno()
    prof = conn.agregar_profesional(TENANT)
    assert (await via(app, prof)).status_code in (200, 204)
    assert conn.en_cola == [] and google.pedidos == []


@pytest.mark.parametrize("via", [_desconectar, _borrar])
async def test_con_google_sin_configurar_igual_queda_anotada(via):
    @asynccontextmanager
    async def fabrica(_conn):
        raise ErrorConfiguracionCalendar("Calendar no configurado")
        yield  # pragma: no cover

    app, conn, _ = _entorno(fabrica=fabrica)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    assert (await via(app, prof)).status_code in (200, 204)
    assert conn.integraciones == {} and len(conn.en_cola) == 1


async def test_se_olvida_el_token_de_acceso_que_este_proceso_tenia_en_memoria():
    olvidados = []

    @asynccontextmanager
    async def fabrica(_conn):
        class Servicio:
            def descartar_token(self, integracion):
                olvidados.append(integracion)

        yield Servicio()

    app, conn, _ = _entorno(fabrica=fabrica)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    integracion = conn.integraciones[prof]["id"]
    assert (await _desconectar(app, prof)).status_code == 200
    assert olvidados == [integracion]


async def test_si_olvidar_el_token_falla_la_desconexion_se_completa_igual():
    @asynccontextmanager
    async def fabrica(_conn):
        raise RuntimeError("falla interna con detalle que no debe salir")
        yield  # pragma: no cover

    app, conn, _ = _entorno(fabrica=fabrica)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    r = await _desconectar(app, prof)
    assert r.status_code == 200 and "falla interna" not in r.text
    assert len(conn.en_cola) == 1


async def test_borrar_un_profesional_inexistente_o_de_otro_negocio_es_404_y_no_anota_nada():
    app, conn, google = _entorno()
    ajeno = conn.agregar_profesional(OTRO_TENANT)
    conn.conectar(ajeno, "rt-" + secrets.token_urlsafe(8))
    assert (await _borrar(app, ajeno)).status_code == 404
    assert (await _borrar(app, uuid.uuid4())).status_code == 404
    assert conn.en_cola == [] and ajeno in conn.integraciones and ajeno in conn.profesionales


async def test_desconectar_el_de_otro_negocio_es_404_y_no_anota_nada():
    app, conn, _ = _entorno()
    ajeno = conn.agregar_profesional(OTRO_TENANT)
    conn.conectar(ajeno, "rt-" + secrets.token_urlsafe(8))
    assert (await _desconectar(app, ajeno)).status_code == 404
    assert conn.en_cola == [] and ajeno in conn.integraciones


async def test_si_el_borrado_del_profesional_falla_la_anotacion_se_deshace_con_el_resto():
    app, conn, google = _entorno()
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    conn.borrado_bloqueado = True
    r = await _borrar(app, prof)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "en_uso"
    assert not _confirmado_con_la_anotacion(conn)
    assert google.pedidos == []
