"""Una persona en dos negocios: su Google Calendar se conecta en cada uno por separado y lo de uno no aparece, no se usa
ni se rompe desde el otro. Google va simulado: ningún test sale a la red."""

import uuid

import pytest

from dashboard_backend import conexion_calendar as rc
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_calendar import ConnCalendar, GoogleSimulado, app_calendar

YO, OTRA = uuid.uuid4(), uuid.uuid4()
A, B = uuid.UUID(int=0xA), uuid.UUID(int=0xB)


class ConnDosNegocios(ConnCalendar):
    """Como con la RLS: la integración solo se encuentra en el negocio fijado en la transacción."""

    def __init__(self):
        super().__init__()
        self.negocios = [A, B]
        self.contexto: str | None = None
        self.comprobacion_falla = False

    def _del_contexto(self, professional_id) -> bool:
        p = self.profesionales.get(professional_id)
        return p is not None and str(p["tenant_id"]) == self.contexto

    async def execute(self, sql, *args):
        await super().execute(sql, *args)
        if "set_config('app.current_tenant_id'" in sql:
            self.contexto = str(args[0])

    async def fetchrow(self, sql, *args):
        if sql == rc.SQL_INTEGRACION and not self._del_contexto(args[1]):
            return None
        return await super().fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        if sql == rc.SQL_CUENTA_VINCULADA and not self._del_contexto(args[0]):
            return None
        if sql == rc.SQL_CALENDAR_DE_LA_CUENTA:
            if self.comprobacion_falla:
                raise ConnectionError("la base no responde")
            assert str(args[0]) == self.contexto
        if "pg_advisory_xact_lock" in sql:
            return None
        if ("find_integration" in sql and not self._del_contexto(args[1])) or (
            "delete_professional_integration" in sql and not self._del_contexto(args[0])
        ):
            return None
        return await super().fetchval(sql, *args)


def _entorno():
    conn = ConnDosNegocios()
    pool = PoolFalso()
    pool.conn = conn
    google = GoogleSimulado()
    app, _, _ = app_calendar(pool=pool, google=google)
    prof_a = conn.agregar_profesional(A, vinculado_a=YO)
    prof_b = conn.agregar_profesional(B, vinculado_a=YO)
    return app, conn, google, prof_a, prof_b


def _cabeceras(negocio):
    acceso = token(user_id=YO, tenant_id=negocio)
    return {"Origin": ORIGEN, "Authorization": f"Bearer {acceso}", "X-Negocio-Id": str(negocio)}


async def _pedir(app, metodo, ruta, negocio, **kwargs):
    async with http(app) as c:
        return await c.request(metodo, ruta, headers=_cabeceras(negocio), **kwargs)


async def test_la_conexion_de_a_no_aparece_en_b():
    app, conn, _, prof_a, prof_b = _entorno()
    conn.conectar(prof_a, "refresco-a")
    r = await _pedir(app, "GET", f"/profesionales/{prof_b}/calendar", B)
    assert r.status_code == 200 and r.json()["conectado"] is False
    assert (await _pedir(app, "GET", f"/profesionales/{prof_a}/calendar", B)).status_code == 404
    r = await _pedir(app, "GET", f"/profesionales/{prof_a}/calendar", A)
    assert r.json()["conectado"] is True


async def test_el_state_de_a_no_conecta_nada_desde_b():
    app, conn, google, prof_a, _ = _entorno()
    state = google.state_de(A, prof_a, YO)
    r = await _pedir(app, "POST", "/calendar/callback", B, json={"code": "codigo", "state": state})
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "state_invalido"
    assert google.pedidos == [] and conn.integraciones == {} and conn.nonces_consumidos == set()


async def test_desvincular_en_a_no_toca_la_conexion_ni_el_permiso_de_google_que_usa_b():
    """Revocar en Google anula el permiso entero de esa cuenta de Google, también el token que usa B."""
    app, conn, google, prof_a, prof_b = _entorno()
    conn.conectar(prof_a, "refresco-a")
    conn.conectar(prof_b, "refresco-b")
    r = await _pedir(app, "DELETE", f"/profesionales/{prof_a}/calendar", A)
    assert r.status_code == 200 and r.json() == {
        "profesional_id": str(prof_a),
        "conectado": False,
        "habia_conexion": True,
    }
    assert list(conn.integraciones) == [prof_b]
    assert google.revocaciones == []
    assert [a for a, _ in conn.auditoria] == ["disconnect_google_calendar"]


async def test_al_desvincular_la_ultima_conexion_de_la_cuenta_se_revoca_en_google():
    app, conn, google, prof_a, prof_b = _entorno()
    conn.conectar(prof_a, "refresco-a")
    conn.conectar(prof_b, "refresco-b")
    await _pedir(app, "DELETE", f"/profesionales/{prof_a}/calendar", A)
    await _pedir(app, "DELETE", f"/profesionales/{prof_b}/calendar", B)
    assert len(google.revocaciones) == 1 and conn.integraciones == {}


async def test_la_conexion_de_otra_persona_en_b_no_impide_revocar():
    app, conn, google, prof_a, prof_b = _entorno()
    conn.profesionales[prof_b]["vinculado_a"] = OTRA
    conn.conectar(prof_a, "refresco-a")
    conn.conectar(prof_b, "refresco-b")
    await _pedir(app, "DELETE", f"/profesionales/{prof_a}/calendar", A)
    assert len(google.revocaciones) == 1


async def test_borrar_al_profesional_en_a_tampoco_rompe_el_calendar_de_b(monkeypatch):
    app, conn, google, prof_a, prof_b = _entorno()
    conn.estado_staff = {"is_owner": False, "is_active": True, "tiene": True}
    conn.conectar(prof_a, "refresco-a")
    conn.conectar(prof_b, "refresco-b")

    async def borrar(_conn, _tenant, profesional_id):
        del conn.profesionales[profesional_id]

    async def existe(*_):
        return None

    monkeypatch.setattr("dashboard_backend.catalogo_profesionales.borrar_profesional", borrar)
    monkeypatch.setattr("dashboard_backend.catalogo_profesionales.existe_profesional", existe)
    r = await _pedir(app, "DELETE", f"/profesionales/{prof_a}", A)
    assert r.status_code == 204, r.text
    assert google.revocaciones == [] and list(conn.integraciones) == [prof_b]


@pytest.mark.parametrize("conectado_en_b", [True, False])
async def test_si_no_se_puede_comprobar_no_se_revoca_y_queda_para_hacerlo_a_mano(conectado_en_b):
    app, conn, google, prof_a, prof_b = _entorno()
    conn.conectar(prof_a, "refresco-a")
    if conectado_en_b:
        conn.conectar(prof_b, "refresco-b")
    conn.comprobacion_falla = True
    r = await _pedir(app, "DELETE", f"/profesionales/{prof_a}/calendar", A)
    assert r.status_code == 200
    assert google.revocaciones == []
    assert [a[0] for a in _filas_de_auditoria(conn)] == ["google_calendar_revocation_failed"]


def _filas_de_auditoria(conn):
    return [args for sql, args in conn.ejecutado if "write_audit_log" in sql]
