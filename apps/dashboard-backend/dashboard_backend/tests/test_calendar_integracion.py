"""Conexión de Google Calendar contra Postgres real con el rol `dashboard_service`: guardado por la función
SECURITY DEFINER, permisos por profesional, auditoría, Vault y aislamiento entre tenants. Google va con el HTTP
mockeado (sin credenciales reales); datos ficticios.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import ORIGEN, http, token  # noqa: E402
from dashboard_backend.tests.soporte_calendar import GoogleSimulado, app_calendar  # noqa: E402


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


async def _borrar(conn, sql, *args):
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


@pytest.fixture
async def escenario(db_superuser):
    """Tenant A: owner, gestor (manage_staff), el profesional pA1 (con su cuenta y solo `view_bookings`),
    staff con `view_bookings` y sin otros permisos
    y un profesional pA2 sin cuenta. Tenant B: owner y pB1."""
    await db_superuser.execute("delete from public.calendar_retiros")  # el reclamo es de todos los negocios
    sufijo = uuid.uuid4().hex[:8]
    ta, tb = uuid.uuid4(), uuid.uuid4()
    for t, n in ((ta, "a"), (tb, "b")):
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-cal-{n}-{sufijo}"
        )
    quienes = {
        "owner": (ta, None),
        "gestor": (ta, ("manage_staff",)),
        "profesional": (ta, ("view_bookings",)),
        "sin_permisos": (ta, ("view_bookings",)),
        "b_owner": (tb, None),
    }
    auth, filas = {}, {}
    for nombre, (tenant, claves) in quienes.items():
        auth_id = uuid.uuid4()
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", auth_id, f"{auth_id.hex[:12]}@prueba.invalid"
        )
        tu = await db_superuser.fetchval(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
            "values ($1, $2, $3, now()) returning id",
            tenant,
            auth_id,
            claves is None,
        )
        for clave in claves or ():
            await db_superuser.execute(
                "insert into public.tenant_user_permissions (tenant_user_id, permission_key) values ($1, $2)", tu, clave
            )
        auth[nombre], filas[nombre] = auth_id, tu
    profesionales = {}
    for nombre, tenant, vinculado in (
        ("pa1", ta, filas["profesional"]),
        ("pa2", ta, None),
        ("pb1", tb, None),
    ):
        profesionales[nombre] = await db_superuser.fetchval(
            "insert into public.professionals (tenant_id, name, tenant_user_id) values ($1, $2, $3) returning id",
            tenant,
            f"Profesional {nombre}",
            vinculado,
        )
    tenants = [ta, tb]
    try:
        yield {"a": ta, "b": tb, "auth": auth, "prof": profesionales}
    finally:
        secretos = [
            f["secret_id"]
            for f in await db_superuser.fetch(
                "select secret_id from public.tenant_integrations where tenant_id = any($1::uuid[]) "
                "and secret_id is not null",
                tenants,
            )
        ]
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("set local session_replication_role = origin")
            await db_superuser.execute(
                "delete from public.tenant_user_permissions where tenant_id = any($1::uuid[])", tenants
            )
        await _borrar(db_superuser, "delete from public.tenant_integrations where tenant_id = any($1::uuid[])", tenants)
        # Los retiros (y sus secrets) antes que los negocios: con `replica` la cascada no corre.
        await db_superuser.execute("delete from public.calendar_retiros where tenant_id = any($1::uuid[])", tenants)
        await db_superuser.execute("delete from vault.secrets where id = any($1::uuid[])", secretos)
        await _borrar(db_superuser, "delete from public.professionals where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(auth.values()))


@pytest.fixture
async def dashboard(conectar_como):
    return await conectar_como("dashboard_service")


def _h(escenario, quien, escribe=True):
    owner = quien in ("owner", "b_owner")
    tenant = escenario["b"] if quien.startswith("b_") else escenario["a"]
    h = {
        "Cookie": "__Host-dash_acceso="
        + token(user_id=escenario["auth"][quien], tenant_id=tenant, is_owner=owner, aal="aal2" if owner else "aal1")
    }
    if escribe:
        h["Origin"] = ORIGEN
    return h


def _app(dashboard, google=None):
    app, _, google = app_calendar(pool=_PoolDeUnaConexion(dashboard), google=google)
    return app, google


async def _retiros(db, profesional):
    return await db.fetch(
        "select estado, secret_id, sin_eventos from public.calendar_retiros where professional_id = $1", profesional
    )


def _resultado(respuesta) -> str:
    """El resultado del POST del callback: `ok` o el código del error."""
    if respuesta.status_code == 200:
        return respuesta.json()["resultado"]
    assert respuesta.status_code >= 400, respuesta.text
    return respuesta.json()["detail"]["codigo"]


async def _volver_de_google(app, google, escenario, quien, tenant, profesional, **extra):
    state = extra.pop("state", None) or google.state_de(tenant, profesional, escenario["auth"][quien])
    return await http(app).post(
        "/calendar/callback", json={"code": "codigo-de-google", "state": state}, headers=_h(escenario, quien)
    )


async def _integraciones(db, profesional):
    return await db.fetch(
        "select id, tenant_id, secret_id, config::text as config from public.tenant_integrations "
        "where professional_id = $1 and integration_type = 'google_calendar'",
        profesional,
    )


async def _auditoria(db, tenant):
    filas = await db.fetch(
        "select action, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action like '%google_calendar' order by created_at, id",
        tenant,
    )
    return [(f["action"], json.loads(f["metadata"] or "{}")) for f in filas]


async def _auditoria_con_actor(db, tenant):
    """(acción, actor_id, metadata) de las filas de Calendar; cada operación es su propia transacción."""
    filas = await db.fetch(
        "select action, actor_id, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action like '%google_calendar' order by created_at, id",
        tenant,
    )
    return [(f["action"], f["actor_id"], json.loads(f["metadata"] or "{}")) for f in filas]


# --- el profesional conecta el suyo, de punta a punta ------------------------------------------------------------


async def test_sin_ver_turnos_el_profesional_recibe_403_y_no_se_guarda_nada(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    r = await http(app).post(f"/profesionales/{pa1}/calendar/conexion", headers=_h(escenario, "profesional"))
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
    # Se lo quitan con la ventana de Google abierta.
    await db_superuser.execute(
        "delete from public.tenant_user_permissions p using public.professionals f "
        "where f.id = $1 and p.tenant_user_id = f.tenant_user_id",
        pa1,
    )

    r = await http(app).post(
        "/calendar/callback", json={"code": "c", "state": state}, headers=_h(escenario, "profesional")
    )
    assert r.status_code == 403 and _resultado(r) == "sin_permiso", r.text
    r = await http(app).post(f"/profesionales/{pa1}/calendar/conexion", headers=_h(escenario, "profesional"))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso_denegado", r.text
    assert google.pedidos == [] and await _integraciones(db_superuser, pa1) == []


async def test_el_profesional_conecta_su_calendario_y_solo_se_guarda_el_refresh_token(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]

    r = await http(app).post(f"/profesionales/{pa1}/calendar/conexion", headers=_h(escenario, "profesional"))
    assert r.status_code == 200, r.text
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]

    r = await http(app).post(
        "/calendar/callback",
        json={"code": "codigo-de-google", "state": state},
        headers=_h(escenario, "profesional"),
    )
    assert _resultado(r) == "ok"
    assert len(google.pedidos) == 1

    filas = await _integraciones(db_superuser, pa1)
    assert len(filas) == 1 and filas[0]["tenant_id"] == escenario["a"]
    secreto = await db_superuser.fetchval(
        "select decrypted_secret from vault.decrypted_secrets where id = $1", filas[0]["secret_id"]
    )
    assert json.loads(secreto) == {"refresh_token": google.refresh_token}
    assert "access_token" not in secreto

    assert await _auditoria(db_superuser, escenario["a"]) == [
        ("connect_google_calendar", {"professional_id": str(pa1)})
    ]

    r = await http(app).get(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional", escribe=False))
    assert r.json()["conectado"] is True and r.json()["conectado_desde"] is not None
    assert "secret" not in r.text and google.refresh_token not in r.text

    # Reconectar (otro consentimiento) actualiza la misma integración: no duplica filas ni secrets.
    r = await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1)
    assert _resultado(r) == "ok"
    otra = await _integraciones(db_superuser, pa1)
    assert [f["id"] for f in otra] == [filas[0]["id"]] and otra[0]["secret_id"] == filas[0]["secret_id"]
    prof = escenario["auth"]["profesional"]
    assert await _auditoria_con_actor(db_superuser, escenario["a"]) == [
        ("connect_google_calendar", prof, {"professional_id": str(pa1)}),
        ("connect_google_calendar", prof, {"professional_id": str(pa1)}),
    ]


async def test_quien_no_es_el_profesional_ni_gestiona_staff_no_conecta_a_otro(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa2 = escenario["prof"]["pa2"]
    for quien in ("profesional", "sin_permisos"):
        r = await http(app).post(f"/profesionales/{pa2}/calendar/conexion", headers=_h(escenario, quien))
        assert r.status_code == 403, (quien, r.text)
        r = await _volver_de_google(app, google, escenario, quien, escenario["a"], pa2)
        assert _resultado(r) == "sin_permiso"
        assert (
            await http(app).delete(f"/profesionales/{pa2}/calendar", headers=_h(escenario, quien))
        ).status_code == 403
    # y tampoco el profesional ajeno ve su estado
    r = await http(app).get(f"/profesionales/{pa2}/calendar", headers=_h(escenario, "sin_permisos", escribe=False))
    assert r.status_code == 403
    assert google.pedidos == [] and await _integraciones(db_superuser, pa2) == []


async def test_el_gestor_no_conecta_ni_reemplaza_el_calendario_de_otro_y_el_owner_si(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa1, pa2 = escenario["prof"]["pa1"], escenario["prof"]["pa2"]
    r = await http(app).post(f"/profesionales/{pa2}/calendar/conexion", headers=_h(escenario, "owner"))
    assert r.status_code == 200, r.text
    assert _resultado(await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa2)) == "ok"
    antes = await _integraciones(db_superuser, pa2)
    assert len(antes) == 1
    pedidos = len(google.pedidos)

    for prof in (pa1, pa2):
        r = await http(app).post(f"/profesionales/{prof}/calendar/conexion", headers=_h(escenario, "gestor"))
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "sin_permiso_calendar", r.text
        r = await _volver_de_google(app, google, escenario, "gestor", escenario["a"], prof)
        assert _resultado(r) == "sin_permiso"
    assert len(google.pedidos) == pedidos
    assert await _integraciones(db_superuser, pa2) == antes
    assert await _integraciones(db_superuser, pa1) == []

    r = await http(app).get(f"/profesionales/{pa2}/calendar", headers=_h(escenario, "gestor", escribe=False))
    assert r.status_code == 200 and r.json()["puede_conectar"] is False
    r = await http(app).get(f"/profesionales/{pa2}/calendar", headers=_h(escenario, "owner", escribe=False))
    assert r.json()["puede_conectar"] is True

    # desconectar sigue con `manage_staff`: el gestor (que no es owner ni el profesional) lo logra
    r = await http(app).delete(f"/profesionales/{pa2}/calendar", headers=_h(escenario, "gestor"))
    assert r.status_code == 200 and r.json()["habia_conexion"] is True, r.text
    assert await _integraciones(db_superuser, pa2) == []
    assert await _auditoria_con_actor(db_superuser, escenario["a"]) == [
        ("connect_google_calendar", escenario["auth"]["owner"], {"professional_id": str(pa2)}),
        ("disconnect_google_calendar", escenario["auth"]["gestor"], {"professional_id": str(pa2)}),
    ]


async def test_el_owner_reemplaza_la_conexion_de_otro_profesional_y_queda_auditado_con_cada_actor(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    auth = escenario["auth"]
    assert _resultado(await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1)) == "ok"
    antes = await _integraciones(db_superuser, pa1)
    assert len(antes) == 1

    assert _resultado(await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa1)) == "ok"
    despues = await _integraciones(db_superuser, pa1)
    assert [f["id"] for f in despues] == [antes[0]["id"]]

    r = await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "gestor"))
    assert r.status_code == 200 and r.json()["habia_conexion"] is True, r.text
    metadata = {"professional_id": str(pa1)}
    assert await _auditoria_con_actor(db_superuser, escenario["a"]) == [
        ("connect_google_calendar", auth["profesional"], metadata),
        ("connect_google_calendar", auth["owner"], metadata),
        ("disconnect_google_calendar", auth["gestor"], metadata),
    ]


# --- desconectar -------------------------------------------------------------------------------------------------


async def test_desconectar_borra_la_integracion_anota_la_revocacion_y_audita_una_vez(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    r = await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1)
    assert _resultado(r) == "ok"
    secret_id = (await _integraciones(db_superuser, pa1))[0]["secret_id"]

    r = await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional"))
    assert r.status_code == 200 and r.json() == {
        "profesional_id": str(pa1),
        "conectado": False,
        "habia_conexion": True,
    }
    assert await _integraciones(db_superuser, pa1) == []
    # La credencial queda en la cola hasta que el enviador revoca; el panel no habla con Google.
    assert [dict(f) for f in await _retiros(db_superuser, pa1)] == [
        {"estado": "pendiente", "secret_id": secret_id, "sin_eventos": True}
    ]
    assert google.revocaciones == []

    r = await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional"))
    assert r.json()["habia_conexion"] is False
    assert [a for a, _ in await _auditoria(db_superuser, escenario["a"])] == [
        "connect_google_calendar",
        "disconnect_google_calendar",
    ]
    r = await http(app).get(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional", escribe=False))
    assert r.json()["conectado"] is False and r.json()["retiro"] is None


async def test_desconectar_anota_su_revocacion_y_la_conexion_de_otro_negocio_no_se_toca(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa1, pb1 = escenario["prof"]["pa1"], escenario["prof"]["pb1"]
    assert _resultado(await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1)) == "ok"
    assert _resultado(await _volver_de_google(app, google, escenario, "b_owner", escenario["b"], pb1)) == "ok"

    # El owner de B no puede desconectar ni revocar al profesional de A.
    r = await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "b_owner"))
    assert r.status_code == 404
    assert google.revocaciones == [] and len(await _integraciones(db_superuser, pa1)) == 1

    r = await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional"))
    assert r.status_code == 200 and r.json()["habia_conexion"] is True
    assert google.revocaciones == []
    assert [f["estado"] for f in await _retiros(db_superuser, pa1)] == ["pendiente"]
    assert await _retiros(db_superuser, pb1) == []
    assert await _integraciones(db_superuser, pa1) == []
    assert len(await _integraciones(db_superuser, pb1)) == 1  # la del otro negocio sigue intacta


async def test_borrar_un_profesional_con_calendario_deja_la_revocacion_y_su_secret_en_la_cola(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa2 = escenario["prof"]["pa2"]
    assert _resultado(await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa2)) == "ok"
    secret_id = (await _integraciones(db_superuser, pa2))[0]["secret_id"]
    r = await http(app).delete(f"/profesionales/{pa2}", headers=_h(escenario, "owner"))
    assert r.status_code == 204, r.text
    assert google.revocaciones == [] and await _integraciones(db_superuser, pa2) == []
    assert await db_superuser.fetchval("select count(*) from public.professionals where id = $1", pa2) == 0
    assert [(f["estado"], f["secret_id"]) for f in await _retiros(db_superuser, pa2)] == [("pendiente", secret_id)]


async def test_dos_desconexiones_simultaneas_anotan_una_sola_revocacion(
    dashboard, conectar_como, escenario, db_superuser
):
    otro = await conectar_como("dashboard_service")
    google = GoogleSimulado()
    app_a, _ = _app(dashboard, google)
    app_b, _ = _app(otro, google)
    pa1 = escenario["prof"]["pa1"]
    assert _resultado(await _volver_de_google(app_a, google, escenario, "profesional", escenario["a"], pa1)) == "ok"

    r1, r2 = await asyncio.gather(
        http(app_a).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional")),
        http(app_b).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "profesional")),
    )
    assert (r1.status_code, r2.status_code) == (200, 200)
    assert sorted([r1.json()["habia_conexion"], r2.json()["habia_conexion"]]) == [False, True]
    assert len(await _retiros(db_superuser, pa1)) == 1
    assert await _integraciones(db_superuser, pa1) == []
    assert [a for a, _ in await _auditoria(db_superuser, escenario["a"])] == [
        "connect_google_calendar",
        "disconnect_google_calendar",
    ]
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 "
            "and action = 'google_calendar_revocation_failed'",
            escenario["a"],
        )
        == 0
    )


async def test_desconectar_mientras_se_borra_el_profesional_anota_una_sola_vez(
    dashboard, conectar_como, escenario, db_superuser
):
    otro = await conectar_como("dashboard_service")
    google = GoogleSimulado()
    app_a, _ = _app(dashboard, google)
    app_b, _ = _app(otro, google)
    pa2 = escenario["prof"]["pa2"]
    assert _resultado(await _volver_de_google(app_a, google, escenario, "owner", escenario["a"], pa2)) == "ok"

    r1, r2 = await asyncio.gather(
        http(app_a).delete(f"/profesionales/{pa2}/calendar", headers=_h(escenario, "owner")),
        http(app_b).delete(f"/profesionales/{pa2}", headers=_h(escenario, "owner")),
    )
    assert r1.status_code == 200 and r2.status_code in (204, 404), (r1.text, r2.text)
    assert len(await _retiros(db_superuser, pa2)) == 1
    assert await _integraciones(db_superuser, pa2) == []
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 "
            "and action = 'google_calendar_revocation_failed'",
            escenario["a"],
        )
        == 0
    )


# --- aislamiento entre tenants ----------------------------------------------------------------------------------


async def test_otro_tenant_no_ve_conecta_ni_desconecta_y_su_state_no_sirve(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1, pb1 = escenario["prof"]["pa1"], escenario["prof"]["pb1"]
    r = await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa1)
    assert _resultado(r) == "ok"
    antes = await _integraciones(db_superuser, pa1)
    pedidos = len(google.pedidos)

    # El owner de B no ve ni toca al profesional de A.
    assert (
        await http(app).get(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "b_owner", escribe=False))
    ).status_code == 404
    assert (
        await http(app).post(f"/profesionales/{pa1}/calendar/conexion", headers=_h(escenario, "b_owner"))
    ).status_code == 404
    assert (
        await http(app).delete(f"/profesionales/{pa1}/calendar", headers=_h(escenario, "b_owner"))
    ).status_code == 404
    assert [f["id"] for f in await _integraciones(db_superuser, pa1)] == [f["id"] for f in antes]

    # Un state emitido para A, usado con la sesión de B (dos veces): rechazado sin llamar a Google ni guardar.
    state_de_a = google.state_de(escenario["a"], pa1, escenario["auth"]["owner"])
    r = await http(app).post(
        "/calendar/callback",
        json={"code": "c", "state": state_de_a},
        headers=_h(escenario, "b_owner"),
    )
    assert _resultado(r) == "state_invalido"
    r = await http(app).post(
        "/calendar/callback", json={"code": "c", "state": state_de_a}, headers=_h(escenario, "b_owner")
    )
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "state_invalido"
    # ... y al revés: el state de B con la sesión de A.
    r = await _volver_de_google(app, google, escenario, "owner", escenario["b"], pb1)
    assert _resultado(r) == "state_invalido"
    assert await _integraciones(db_superuser, pb1) == []
    assert len(google.pedidos) == pedidos

    # Un state con el tenant de la sesión pero el profesional de otro tenant: la base lo oculta (RLS).
    r = await _volver_de_google(app, google, escenario, "owner", escenario["a"], pb1)
    assert _resultado(r) == "profesional_invalido"
    assert await _integraciones(db_superuser, pb1) == []

    # Cada tenant conecta a los suyos.
    r = await _volver_de_google(app, google, escenario, "b_owner", escenario["b"], pb1)
    assert _resultado(r) == "ok"
    assert (await _integraciones(db_superuser, pb1))[0]["tenant_id"] == escenario["b"]
    assert (
        await http(app).get(f"/profesionales/{pb1}/calendar", headers=_h(escenario, "owner", escribe=False))
    ).status_code == 404


async def test_state_vencido_o_de_otra_firma_no_conecta(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    owner = escenario["auth"]["owner"]
    for state in (
        google.state_de(escenario["a"], pa1, owner, antes_seg=3600),
        GoogleSimulado().state_de(escenario["a"], pa1, owner),
    ):
        r = await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa1, state=state)
        assert _resultado(r) == "state_invalido"
    assert google.pedidos == [] and await _integraciones(db_superuser, pa1) == []


# --- profesional inactivo y escritura directa -------------------------------------------------------------------


async def test_profesional_inactivo_no_se_conecta(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    await db_superuser.execute("update public.professionals set is_active = false where id = $1", pa1)
    r = await http(app).post(f"/profesionales/{pa1}/calendar/conexion", headers=_h(escenario, "owner"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "profesional_inactivo"
    r = await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa1)
    assert _resultado(r) == "profesional_invalido"
    assert google.pedidos == [] and await _integraciones(db_superuser, pa1) == []


async def test_dashboard_service_no_puede_escribir_tenant_integrations_directo(dashboard, escenario):
    pa1 = escenario["prof"]["pa1"]
    for sql in (
        "insert into public.tenant_integrations (tenant_id, integration_type, professional_id) "
        "values ($1, 'google_calendar', $2)",
        "update public.tenant_integrations set config = '{}' where tenant_id = $1 and professional_id = $2",
        "delete from public.tenant_integrations where tenant_id = $1 and professional_id = $2",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with dashboard.transaction():
                await dashboard.execute(sql, escenario["a"], pa1)


# --- state atado al usuario, de un solo uso, y callback GET sin escritura ----------------------------------------


async def test_state_de_otro_usuario_del_mismo_tenant_no_conecta_ni_gasta_el_nonce(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    # Lo inicia el owner (A); lo intenta completar el gestor (B), del mismo tenant y con permiso sobre el profesional.
    state = google.state_de(escenario["a"], pa1, escenario["auth"]["owner"])
    r = await _volver_de_google(app, google, escenario, "gestor", escenario["a"], pa1, state=state)
    assert _resultado(r) == "state_invalido"
    assert google.pedidos == [] and await _integraciones(db_superuser, pa1) == []
    # El dueño legítimo del state todavía puede completarlo: el intento ajeno no gastó el nonce.
    r = await _volver_de_google(app, google, escenario, "owner", escenario["a"], pa1, state=state)
    assert _resultado(r) == "ok"


async def test_reusar_el_mismo_state_es_state_invalido_y_no_vuelve_a_llamar_a_google(
    dashboard, escenario, db_superuser
):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    r = await http(app).post(f"/profesionales/{pa1}/calendar/conexion", headers=_h(escenario, "profesional"))
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
    r = await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1, state=state)
    assert _resultado(r) == "ok"
    r = await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1, state=state)
    assert _resultado(r) == "state_invalido"
    assert len(google.pedidos) == 1
    assert len(await _integraciones(db_superuser, pa1)) == 1


async def test_callback_get_no_crea_ni_modifica_la_integracion(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    state = google.state_de(escenario["a"], pa1, escenario["auth"]["profesional"])
    r = await http(app).get(
        "/calendar/callback",
        params={"code": "codigo-de-google", "state": state},
        headers=_h(escenario, "profesional", escribe=False),
    )
    assert r.status_code == 303 and "codigo-de-google" not in r.headers["location"]
    assert google.pedidos == [] and await _integraciones(db_superuser, pa1) == []
    assert await _auditoria(db_superuser, escenario["a"]) == []
    # El state sigue sin usar: el POST legítimo lo completa.
    r = await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1, state=state)
    assert _resultado(r) == "ok"


async def test_la_conexion_queda_auditada_con_quien_la_hizo_y_solo_ids(dashboard, escenario, db_superuser):
    app, google = _app(dashboard)
    pa1 = escenario["prof"]["pa1"]
    r = await _volver_de_google(app, google, escenario, "profesional", escenario["a"], pa1)
    assert _resultado(r) == "ok"
    fila = await db_superuser.fetchrow(
        "select actor_id, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 and action = 'connect_google_calendar'",
        escenario["a"],
    )
    assert fila["actor_id"] == escenario["auth"]["profesional"]
    assert json.loads(fila["metadata"]) == {"professional_id": str(pa1)}
