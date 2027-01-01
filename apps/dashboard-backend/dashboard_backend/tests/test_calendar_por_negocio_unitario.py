"""Una persona en dos negocios: su Google Calendar se conecta en cada uno por separado y lo de uno no aparece, no se usa
ni se rompe desde el otro. Google va simulado: ningún test sale a la red."""

import uuid

import pytest

from dashboard_backend import conexion_calendar as rc
from dashboard_backend import turnos as t
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_calendar import ConnCalendar, GoogleSimulado, app_calendar
from dashboard_backend.tests.soporte_turnos import ConnTurnos, app_turnos, fila_turno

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
        if sql == rc.SQL_CUENTAS_DE_LA_CONEXION and not self._del_contexto(args[0]):
            return None
        return await super().fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        if sql == rc.SQL_CUENTA_USA_CALENDAR and self.comprobacion_falla:
            raise ConnectionError("la base no responde")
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


@pytest.mark.parametrize("estado_en_b", ["persona desactivada", "negocio suspendido"])
async def test_la_conexion_de_b_protege_el_permiso_aunque_la_cuenta_no_pueda_entrar_a_b(estado_en_b):
    """Desactivar a alguien o suspender el negocio no quita su integración: al volver, el token tiene que servir."""
    app, conn, google, prof_a, prof_b = _entorno()
    conn.negocios = [A]  # `listar_negocios_de_cuenta` deja afuera a B en los dos casos
    conn.conectar(prof_a, "refresco-a")
    conn.conectar(prof_b, "refresco-b")
    r = await _pedir(app, "DELETE", f"/profesionales/{prof_a}/calendar", A)
    assert r.status_code == 200, estado_en_b
    assert google.revocaciones == [] and list(conn.integraciones) == [prof_b]


@pytest.mark.parametrize("respuesta", [None, 1, "f"])
async def test_una_respuesta_que_no_sea_un_no_claro_no_revoca(respuesta):
    app, conn, google, prof_a, _ = _entorno()
    conn.conectar(prof_a, "refresco-a")
    original = conn.fetchval

    async def fetchval(sql, *args):
        return respuesta if sql == rc.SQL_CUENTA_USA_CALENDAR else await original(sql, *args)

    conn.fetchval = fetchval
    await _pedir(app, "DELETE", f"/profesionales/{prof_a}/calendar", A)
    assert google.revocaciones == []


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


# --- la conexión de A no se usa en B ------------------------------------------------------------------------------


class ConnTurnosConCalendar(ConnTurnos):
    """La base de turnos con integraciones de Calendar por negocio, como las ve `find_integration` bajo la RLS."""

    def __init__(self):
        super().__init__()
        self.contexto: str | None = None
        self.integraciones: dict[tuple[str, uuid.UUID], tuple[uuid.UUID, str]] = {}  # (negocio, profesional)

    async def execute(self, sql, *args):
        if "set_config('app.current_tenant_id'" in sql:
            self.contexto = str(args[0])
        return await super().execute(sql, *args)

    async def fetchval(self, sql, *args):
        if "find_integration" in sql:
            encontrada = self.integraciones.get((self.contexto, args[1]))
            return None if encontrada is None else encontrada[0]
        if "get_integration_secret" in sql:
            return next((s for i, s in self.integraciones.values() if i == args[0]), None)
        return await super().fetchval(sql, *args)


@pytest.mark.parametrize("accion", ["aprobar", "mover", "cancelar"])
@pytest.mark.parametrize(("negocio", "usa_google"), [(B, False), (A, True)])
async def test_con_solo_a_conectado_los_turnos_de_b_no_llaman_a_google(accion, negocio, usa_google):
    """El mismo pedido en A, como control, sí llama a Google: el montaje distingue los dos casos."""
    google = GoogleSimulado(cuerpo={"access_token": "acceso-a", "expires_in": 3600, "id": "evt-nuevo"})
    conn = ConnTurnosConCalendar()
    profesional = {A: uuid.uuid4(), B: uuid.uuid4()}
    conn.integraciones[(str(A), profesional[A])] = (uuid.uuid4(), '{"refresh_token": "refresco-a"}')
    cambios = {"professional_id": profesional[negocio]}
    if accion != "aprobar":
        cambios |= {"status": "confirmed", "pending_expires_at": None, "google_calendar_event_id": "evt-1"}
    fila = fila_turno(negocio, **cambios)
    conn.turnos[fila["id"]] = fila
    app, _, _, _ = app_turnos(conn=conn, fabrica=google.fabrica())
    cuerpo = {"json": {"start_at": "2030-03-05T13:00:00+00:00"}} if accion == "mover" else {}
    r = await _pedir(app, "POST", f"/turnos/{fila['id']}/{accion}", negocio, **cuerpo)
    assert r.status_code == 200, r.text
    assert bool(google.pedidos) is usa_google, r.json()["calendario"]
    if not usa_google:
        assert r.json()["calendario"] == {"estado": "sin_conexion"}
    assert conn.ejecuciones(t.SQL_GUARDAR_EVENTO) == [] or usa_google
