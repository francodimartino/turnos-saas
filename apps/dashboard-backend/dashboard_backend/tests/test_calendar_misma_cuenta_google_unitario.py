"""Desconectar a mano no corta el calendario de otra persona del negocio que conectó la misma cuenta de Google.

Revocar en Google anula el permiso de toda la cuenta de Google, así que dos cuentas del panel con el mismo Google
comparten el permiso, sean del mismo negocio o de otro. Con la cuenta de Google desconocida se decide solo por las
cuentas del panel.
"""

import logging
import uuid

import pytest

from dashboard_backend import conexion_calendar as rc
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, http, token
from dashboard_backend.tests.soporte_calendar import app_calendar
from dashboard_backend.tests.test_calendar_revocacion_unitario import ConnConProfesionales, _fallos

TENANT = uuid.uuid4()
OTRO_TENANT = uuid.uuid4()
YO = uuid.uuid4()
GOOGLE_DEL_LOCAL = "google-sub-118000000000000000001"


class Conn(ConnConProfesionales):
    consulta_falla = False

    async def fetchval(self, sql, *args):
        if self.consulta_falla and sql == rc.SQL_CUENTA_GOOGLE_EN_USO:
            raise ConnectionError("la base no responde")
        return await super().fetchval(sql, *args)


def _entorno():
    conn = Conn()
    pool = PoolFalso()
    pool.conn = conn
    app, _, google = app_calendar(pool=pool)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    return app, conn, google


def _persona(conn, cuenta_google, *, tenant=TENANT):
    """Un profesional con su propia cuenta del panel, conectado a `cuenta_google`."""
    prof = conn.agregar_profesional(tenant, vinculado_a=uuid.uuid4())
    conn.conectar(prof, "rt-" + uuid.uuid4().hex, cuenta_google=cuenta_google)
    return prof


def _h():
    return {
        "Origin": ORIGEN,
        "Cookie": "__Host-dash_acceso=" + token(user_id=YO, tenant_id=TENANT, is_owner=True, aal="aal2"),
    }


@pytest.mark.parametrize("ruta", ["/profesionales/{}/calendar", "/profesionales/{}"])
async def test_no_se_revoca_mientras_otra_persona_del_negocio_usa_la_misma_cuenta_de_google(ruta):
    app, conn, google = _entorno()
    ana, beto = _persona(conn, GOOGLE_DEL_LOCAL), _persona(conn, GOOGLE_DEL_LOCAL)
    r = await http(app).delete(ruta.format(ana), headers=_h())
    assert r.status_code in (200, 204), r.text
    assert google.revocaciones == []
    assert ana not in conn.integraciones and beto in conn.integraciones
    assert _fallos(conn) == []


async def test_se_revoca_al_desconectar_a_la_ultima_persona_con_esa_cuenta_de_google():
    app, conn, google = _entorno()
    ana, beto = _persona(conn, GOOGLE_DEL_LOCAL), _persona(conn, GOOGLE_DEL_LOCAL)
    for prof in (ana, beto):
        assert (await http(app).delete(f"/profesionales/{prof}/calendar", headers=_h())).status_code == 200
    assert len(google.revocaciones) == 1


@pytest.mark.parametrize(
    ("propia", "ajena"),
    [
        (GOOGLE_DEL_LOCAL, "google-sub-otra"),
        (None, GOOGLE_DEL_LOCAL),  # conexión sin cuenta conocida: como antes, por cuentas del panel
        (GOOGLE_DEL_LOCAL, None),
        (None, None),
    ],
)
async def test_con_otra_cuenta_de_google_o_sin_conocerla_se_revoca(propia, ajena):
    app, conn, google = _entorno()
    ana = _persona(conn, propia)
    _persona(conn, ajena)
    assert (await http(app).delete(f"/profesionales/{ana}/calendar", headers=_h())).status_code == 200
    assert len(google.revocaciones) == 1


async def test_tampoco_se_revoca_si_la_usa_otro_negocio_y_el_panel_no_lo_muestra():
    respuestas = []
    for otro_la_usa in (True, False):
        app, conn, google = _entorno()
        ana = _persona(conn, GOOGLE_DEL_LOCAL)
        _persona(conn, GOOGLE_DEL_LOCAL if otro_la_usa else "google-sub-otra", tenant=OTRO_TENANT)
        r = await http(app).delete(f"/profesionales/{ana}/calendar", headers=_h())
        assert len(google.revocaciones) == (0 if otro_la_usa else 1)
        cuerpo = {k: v for k, v in r.json().items() if k != "profesional_id"}
        respuestas.append((r.status_code, cuerpo, _fallos(conn), [a[0] for a in conn.auditoria]))
    assert respuestas[0] == respuestas[1]


async def test_si_no_se_puede_comprobar_no_se_revoca_y_queda_registrado():
    app, conn, google = _entorno()
    ana = _persona(conn, GOOGLE_DEL_LOCAL)
    conn.consulta_falla = True
    r = await http(app).delete(f"/profesionales/{ana}/calendar", headers=_h())
    assert r.status_code == 200, r.text
    assert google.revocaciones == [] and len(_fallos(conn)) == 1


async def test_el_identificador_de_google_no_sale_en_respuestas_logs_ni_auditoria(caplog):
    app, conn, google = _entorno()
    ana, _ = _persona(conn, GOOGLE_DEL_LOCAL), _persona(conn, GOOGLE_DEL_LOCAL)
    with caplog.at_level(logging.DEBUG):
        r = await http(app).delete(f"/profesionales/{ana}/calendar", headers=_h())
    assert GOOGLE_DEL_LOCAL not in r.text + caplog.text + str(conn.auditoria)
    assert GOOGLE_DEL_LOCAL not in " ".join(str(vars(x)) for x in caplog.records)


def test_el_retiro_no_muestra_la_cuenta_de_google_al_imprimirse():
    assert GOOGLE_DEL_LOCAL not in repr(rc.Retiro(uuid.uuid4(), cuenta_google=GOOGLE_DEL_LOCAL))


@pytest.mark.parametrize("ruta", ["/profesionales/{}/calendar", "/profesionales/{}"])
async def test_la_respuesta_sale_antes_de_hablar_con_google(ruta):
    """Lo que tarda la respuesta no depende de si hubo que revocar: eso diría si otro negocio usa esa cuenta."""
    app, conn, google = _entorno()
    ana = _persona(conn, GOOGLE_DEL_LOCAL)
    revocaciones_al_responder = []

    async def observada(scope, receive, send):
        async def enviar(mensaje):
            if mensaje["type"] == "http.response.body" and not mensaje.get("more_body"):
                revocaciones_al_responder.append(len(google.revocaciones))
            await send(mensaje)

        await app(scope, receive, enviar)

    observada.state = app.state  # el cliente de pruebas lee de ahí la configuración de cookies
    r = await http(observada).delete(ruta.format(ana), headers=_h())
    assert r.status_code in (200, 204), r.text
    assert revocaciones_al_responder == [0]
    assert len(google.revocaciones) == 1
