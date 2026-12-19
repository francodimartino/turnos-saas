"""Al desconectar el calendario de un profesional o borrar al profesional, el refresh_token se revoca en Google
además de borrarse de la base. Una falla de la revocación nunca impide la desconexión local ni termina en 500, y el
token no aparece en logs ni en la auditoría. Google va simulado: ningún test sale a la red."""

import json
import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from urllib.parse import parse_qs

import pytest
from platform_calendar import ErrorConfiguracionCalendar

from dashboard_backend import catalogo_profesionales as cp
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_calendar import ConnCalendar, GoogleSimulado, app_calendar

TENANT = uuid.uuid4()
OTRO_TENANT = uuid.uuid4()
YO = uuid.uuid4()
ACCION_FALLO = "google_calendar_revocation_failed"


class ConnConProfesionales(ConnCalendar):
    """ConnCalendar que además borra profesionales (el SQL de `catalogo_profesionales`)."""

    async def fetchval(self, sql, *args):
        if sql == cp.SQL_EXISTE_PROFESIONAL:
            self.ejecutado.append((sql, args))
            tenant_id, professional_id = args
            p = self.profesionales.get(professional_id)
            return 1 if p is not None and p["tenant_id"] == tenant_id else None
        return await super().fetchval(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql == cp.SQL_BORRAR_PROFESIONAL:
            self.ejecutado.append((sql, args))
            tenant_id, professional_id = args
            p = self.profesionales.get(professional_id)
            if p is None or p["tenant_id"] != tenant_id:
                return None
            del self.profesionales[professional_id]
            return {"id": professional_id}
        return await super().fetchrow(sql, *args)


def _entorno(google=None, fabrica=None):
    conn = ConnConProfesionales()
    pool = PoolFalso()
    pool.conn = conn
    app, _, google = app_calendar(pool=pool, google=google, fabrica=fabrica)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    return app, conn, google


def _h():
    return {"Origin": ORIGEN, "Cookie": "dash_acceso=" + token(user_id=YO, tenant_id=TENANT, is_owner=True, aal="aal2")}


def _fallos(conn):
    return [a for a in conn.auditoria if isinstance(a, tuple) and len(a) == 5 and a[0] == ACCION_FALLO]


def _desconectar(app, prof):
    return http(app).delete(f"/profesionales/{prof}/calendar", headers=_h())


def _borrar(app, prof):
    return http(app).delete(f"/profesionales/{prof}", headers=_h())


async def test_desconectar_revoca_el_refresh_token_en_google_y_borra_la_integracion():
    app, conn, google = _entorno()
    refresh = "rt-" + secrets.token_urlsafe(12)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, refresh)
    r = await _desconectar(app, prof)
    assert r.status_code == 200 and r.json()["habia_conexion"] is True
    assert len(google.revocaciones) == 1
    revocacion = google.revocaciones[0]
    assert revocacion.method == "POST"
    assert parse_qs(revocacion.content.decode()) == {"token": [refresh]}
    assert conn.integraciones == {}
    assert _fallos(conn) == []


@pytest.mark.parametrize("variante", ["http_400", "http_503", "red"])
async def test_si_la_revocacion_falla_la_desconexion_local_se_completa_y_queda_registrada(variante, caplog):
    modos = {"http_400": {"estado": 400}, "http_503": {"estado": 503}, "red": {"red": True}}
    google = GoogleSimulado(**modos[variante])
    app, conn, google = _entorno(google)
    refresh = "rt-" + secrets.token_urlsafe(12)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, refresh)
    with caplog.at_level(logging.DEBUG):
        r = await _desconectar(app, prof)
    assert r.status_code == 200 and r.json() == {
        "profesional_id": str(prof),
        "conectado": False,
        "habia_conexion": True,
    }
    assert conn.integraciones == {}
    fallos = _fallos(conn)
    assert len(fallos) == 1 and fallos[0][2] == prof
    assert refresh not in json.dumps(fallos[0][3]) and refresh not in str(fallos)
    assert refresh not in caplog.text and refresh not in r.text
    assert any(getattr(x, "resultado", None) == "revocacion_fallida" for x in caplog.records)


async def test_una_excepcion_inesperada_al_revocar_tampoco_es_500():
    @asynccontextmanager
    async def fabrica(_conn):
        class Roto:
            def descartar_token(self, _id):
                return None

            async def revocar_acceso(self, _id):
                raise RuntimeError("falla interna con detalle que no debe salir")

        yield Roto()

    app, conn, _ = _entorno(fabrica=fabrica)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    r = await _desconectar(app, prof)
    assert r.status_code == 200 and conn.integraciones == {}
    assert "falla interna" not in r.text and len(_fallos(conn)) == 1


async def test_sin_credenciales_legibles_no_hay_nada_que_revocar():
    app, conn, google = _entorno()
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof)  # integración sin secret
    otra = conn.agregar_profesional(TENANT)
    conn.conectar(otra, "rt-x")
    conn.integraciones[otra]["secret"] = "no-es-json"
    for p in (prof, otra):
        r = await _desconectar(app, p)
        assert r.status_code == 200 and r.json()["habia_conexion"] is True
    assert google.revocaciones == [] and _fallos(conn) == []


async def test_desconectar_dos_veces_revoca_una_sola_vez():
    app, conn, google = _entorno()
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    assert (await _desconectar(app, prof)).json()["habia_conexion"] is True
    assert (await _desconectar(app, prof)).json()["habia_conexion"] is False
    assert len(google.revocaciones) == 1


async def test_sin_conexion_no_se_llama_a_google():
    app, conn, google = _entorno()
    prof = conn.agregar_profesional(TENANT)
    r = await _desconectar(app, prof)
    assert r.status_code == 200 and r.json()["habia_conexion"] is False
    assert google.pedidos == []


async def test_con_google_sin_configurar_desconecta_sin_revocar_y_sin_500():
    @asynccontextmanager
    async def fabrica(_conn):
        raise ErrorConfiguracionCalendar("Calendar no configurado")
        yield  # pragma: no cover

    app, conn, _ = _entorno(fabrica=fabrica)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    r = await _desconectar(app, prof)
    assert r.status_code == 200 and conn.integraciones == {}


async def test_borrar_un_profesional_revoca_su_token_y_borra_la_integracion():
    app, conn, google = _entorno()
    refresh = "rt-" + secrets.token_urlsafe(12)
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, refresh)
    r = await _borrar(app, prof)
    assert r.status_code == 204, r.text
    assert prof not in conn.profesionales and conn.integraciones == {}
    assert [parse_qs(p.content.decode()) for p in google.revocaciones] == [{"token": [refresh]}]
    assert ("disconnect_google_calendar", prof) in conn.auditoria


async def test_borrar_un_profesional_sin_calendario_no_llama_a_google():
    app, conn, google = _entorno()
    prof = conn.agregar_profesional(TENANT)
    assert (await _borrar(app, prof)).status_code == 204
    assert google.pedidos == []


@pytest.mark.parametrize("estado,red", [(400, False), (200, True)])
async def test_borrar_un_profesional_con_revocacion_fallida_igual_lo_borra(estado, red):
    app, conn, google = _entorno(GoogleSimulado(estado=estado, red=red))
    prof = conn.agregar_profesional(TENANT)
    conn.conectar(prof, "rt-" + secrets.token_urlsafe(8))
    r = await _borrar(app, prof)
    assert r.status_code == 204
    assert prof not in conn.profesionales and conn.integraciones == {} and len(_fallos(conn)) == 1


async def test_borrar_un_profesional_inexistente_o_de_otro_negocio_es_404_y_no_revoca():
    app, conn, google = _entorno()
    ajeno = conn.agregar_profesional(OTRO_TENANT)
    conn.conectar(ajeno, "rt-" + secrets.token_urlsafe(8))
    assert (await _borrar(app, ajeno)).status_code == 404
    assert (await _borrar(app, uuid.uuid4())).status_code == 404
    assert google.pedidos == [] and ajeno in conn.integraciones and ajeno in conn.profesionales


async def test_desconectar_el_de_otro_negocio_es_404_y_no_revoca():
    app, conn, google = _entorno()
    ajeno = conn.agregar_profesional(OTRO_TENANT)
    conn.conectar(ajeno, "rt-" + secrets.token_urlsafe(8))
    assert (await _desconectar(app, ajeno)).status_code == 404
    assert google.pedidos == [] and ajeno in conn.integraciones
