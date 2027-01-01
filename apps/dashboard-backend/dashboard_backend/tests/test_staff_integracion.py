"""/staff contra Postgres real con el rol `dashboard_service`: escalación de privilegios, último owner, auditoría
y aislamiento entre tenants. La API de Auth Admin va con el HTTP mockeado; datos y emails ficticios.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager

import pytest
from platform_auth import ErrorInvitacion
from platform_auth.invitaciones import _SQL_BLOQUEAR_CUENTA

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import ORIGEN, http, token  # noqa: E402
from dashboard_backend.tests.soporte_staff import (  # noqa: E402
    AuthAdminSimulado,
    CorreoSimulado,
    app_staff,
    auth_admin_http,
)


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
    """Tenant A: owner, gestor (manage_staff), lectura (view_bookings). Tenant B: owner y un empleado."""
    sufijo = uuid.uuid4().hex[:8]
    ta, tb = uuid.uuid4(), uuid.uuid4()
    for t, n in ((ta, "a"), (tb, "b")):
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-stf-{n}-{sufijo}"
        )
    quienes = {
        "owner": (ta, None),
        "gestor": (ta, ("manage_staff", "view_bookings")),
        "lectura": (ta, ("view_bookings",)),
        "b_owner": (tb, None),
        "b_staff": (tb, ("view_bookings",)),
    }
    auth, filas, correos = {}, {}, {}
    for nombre, (tenant, claves) in quienes.items():
        auth_id = uuid.uuid4()
        correo = f"{auth_id.hex[:12]}@prueba.invalid"
        await db_superuser.execute(
            "insert into auth.users (id, email, raw_user_meta_data) values ($1, $2, $3::jsonb)",
            auth_id,
            correo,
            json.dumps({"full_name": f"Persona {nombre}"}),
        )
        correos[nombre] = correo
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
    # Cuenta de Auth que "creará" la API de invitaciones (la fila de tenant_users la crea el endpoint).
    invitado = uuid.uuid4()
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", invitado, f"{invitado.hex[:12]}@prueba.invalid"
    )
    auth["invitado"] = invitado
    try:
        yield {"a": ta, "b": tb, "auth": auth, "fila": filas, "correo": correos}
    finally:
        tenants = [ta, tb]
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("set local session_replication_role = origin")
            await db_superuser.execute(
                "delete from public.tenant_user_permissions where tenant_id = any($1::uuid[])", tenants
            )
            await db_superuser.execute(
                "delete from public.claves_idempotencia_panel where tenant_id = any($1::uuid[])", tenants
            )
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
        + token(
            user_id=escenario["auth"][quien],
            tenant_id=tenant,
            is_owner=owner,
            aal="aal2" if owner else "aal1",
            totp_hace=0,
        )
    }
    if escribe:
        h["Origin"] = ORIGEN
    return h


def _app(dashboard, **kw):
    app, _ = app_staff(pool=_PoolDeUnaConexion(dashboard), **kw)
    return app


async def _estado(db, fila):
    r = await db.fetchrow("select is_owner, is_active from public.tenant_users where id = $1", fila)
    return r["is_owner"], r["is_active"]


async def _permisos(db, fila):
    filas = await db.fetch(
        "select permission_key from public.tenant_user_permissions where tenant_user_id = $1 order by 1", fila
    )
    return [f["permission_key"] for f in filas]


async def _auditoria(db, tenant):
    filas = await db.fetch(
        "select action, entity, entity_id, metadata::text as metadata from public.audit_log "
        "where tenant_id = $1 order by created_at, id",
        tenant,
    )
    return [(f["action"], f["entity"], f["entity_id"], json.loads(f["metadata"] or "{}")) for f in filas]


# --- listar y aislamiento -------------------------------------------------------------------------------------


async def test_listar_devuelve_solo_el_staff_del_tenant_con_sus_permisos(dashboard, escenario):
    app = _app(dashboard)
    r = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
    assert r.status_code == 200, r.text
    por_id = {f["id"]: f for f in r.json()["staff"]}
    assert set(por_id) == {str(escenario["fila"][n]) for n in ("owner", "gestor", "lectura")}
    assert por_id[str(escenario["fila"]["gestor"])]["permission_keys"] == ["manage_staff", "view_bookings"]
    assert por_id[str(escenario["fila"]["owner"])]["is_owner"] is True
    assert por_id[str(escenario["fila"]["owner"])]["es_yo"] is True
    assert all("auth_user_id" not in f and "pending_invite_email" not in f for f in por_id.values())
    # el gestor lista; quien solo ve turnos, no
    assert (await http(app).get("/staff", headers=_h(escenario, "gestor", escribe=False))).status_code == 200
    assert (await http(app).get("/staff", headers=_h(escenario, "lectura", escribe=False))).status_code == 403


async def test_owner_de_un_tenant_no_ve_ni_modifica_staff_de_otro(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    ajeno = escenario["fila"]["b_staff"]
    antes = (await _estado(db_superuser, ajeno), await _permisos(db_superuser, ajeno))
    h = _h(escenario, "owner")
    assert (
        await http(app).put(f"/staff/{ajeno}/permisos", json={"permission_keys": ["manage_staff"]}, headers=h)
    ).status_code == 404
    assert (await http(app).put(f"/staff/{ajeno}/owner", json={"is_owner": True}, headers=h)).status_code == 404
    assert (await http(app).post(f"/staff/{ajeno}/desactivar", headers=h)).status_code == 404
    assert (await http(app).post(f"/staff/{escenario['fila']['b_owner']}/desactivar", headers=h)).status_code == 404
    assert (await http(app).post(f"/staff/{ajeno}/reactivar", headers=h)).status_code == 404
    assert antes == (await _estado(db_superuser, ajeno), await _permisos(db_superuser, ajeno))
    assert await _estado(db_superuser, escenario["fila"]["b_owner"]) == (True, True)
    assert await _auditoria(db_superuser, escenario["b"]) == []


# --- escalación de privilegios --------------------------------------------------------------------------------


async def test_gestor_con_manage_staff_no_puede_autopromoverse_ni_dar_permisos(dashboard, escenario, db_superuser):
    app = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"]))
    h = _h(escenario, "gestor")
    yo = escenario["fila"]["gestor"]
    r = await http(app).put(f"/staff/{yo}/owner", json={"is_owner": True}, headers=h)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "no_es_owner"
    r = await http(app).put(
        f"/staff/{yo}/permisos", json={"permission_keys": ["manage_staff", "edit_prices"]}, headers=h
    )
    assert r.status_code == 403
    r = await http(app).put(
        f"/staff/{escenario['fila']['lectura']}/permisos", json={"permission_keys": ["edit_prices"]}, headers=h
    )
    assert r.status_code == 403
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []},
        headers=h,
    )
    assert r.status_code == 403
    assert await _estado(db_superuser, yo) == (False, True)
    assert await _permisos(db_superuser, yo) == ["manage_staff", "view_bookings"]
    assert await _permisos(db_superuser, escenario["fila"]["lectura"]) == ["view_bookings"]
    assert await _auditoria(db_superuser, escenario["a"]) == []


async def test_gestor_no_desactiva_a_un_owner_pero_si_a_un_empleado(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    h = _h(escenario, "gestor")
    r = await http(app).post(f"/staff/{escenario['fila']['owner']}/desactivar", headers=h)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "no_es_owner"
    assert await _estado(db_superuser, escenario["fila"]["owner"]) == (True, True)
    r = await http(app).post(f"/staff/{escenario['fila']['lectura']}/desactivar", headers=h)
    assert r.status_code == 200 and r.json()["is_active"] is False


async def test_gestor_reactiva_a_quien_dio_de_baja_el_owner_y_vuelve_sin_permisos(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    lectura = escenario["fila"]["lectura"]
    assert await _permisos(db_superuser, lectura) == ["view_bookings"]
    r = await http(app).post(f"/staff/{lectura}/desactivar", headers=_h(escenario, "owner"))
    assert r.status_code == 200 and r.json()["is_active"] is False
    r = await http(app).post(f"/staff/{lectura}/reactivar", headers=_h(escenario, "gestor"))
    assert r.status_code == 200 and r.json()["is_active"] is True, r.text
    assert await _permisos(db_superuser, lectura) == []
    audit = await _auditoria(db_superuser, escenario["a"])
    # Las dos últimas filas nacen en la misma transacción (mismo created_at): no se asume su orden relativo.
    assert sorted(a[0] for a in audit) == ["staff_deactivated", "staff_permissions_changed", "staff_reactivated"]
    assert audit[0][0] == "staff_deactivated"
    permisos = [a for a in audit if a[0] == "staff_permissions_changed"]
    assert len(permisos) == 1
    assert permisos[0][2] == lectura and permisos[0][3] == {"agregados": [], "quitados": ["view_bookings"]}


async def test_el_owner_reactiva_y_la_persona_conserva_sus_permisos_en_la_base(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    lectura = escenario["fila"]["lectura"]
    h = _h(escenario, "owner")
    await http(app).post(f"/staff/{lectura}/desactivar", headers=h)
    r = await http(app).post(f"/staff/{lectura}/reactivar", headers=h)
    assert r.status_code == 200 and r.json()["is_active"] is True
    assert await _permisos(db_superuser, lectura) == ["view_bookings"]


async def test_dos_reactivaciones_simultaneas_de_un_gestor_auditan_cada_cosa_una_sola_vez(
    dashboard, conectar_como, escenario, db_superuser
):
    otro = await conectar_como("dashboard_service")
    lectura = escenario["fila"]["lectura"]
    assert (
        await http(_app(dashboard)).post(f"/staff/{lectura}/desactivar", headers=_h(escenario, "owner"))
    ).status_code == 200
    h = _h(escenario, "gestor")
    r1, r2 = await asyncio.gather(
        http(_app(dashboard)).post(f"/staff/{lectura}/reactivar", headers=h),
        http(_app(otro)).post(f"/staff/{lectura}/reactivar", headers=h),
    )
    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    assert await _estado(db_superuser, lectura) == (False, True)
    assert await _permisos(db_superuser, lectura) == []
    acciones = [a[0] for a in await _auditoria(db_superuser, escenario["a"])]
    assert acciones.count("staff_reactivated") == 1 and acciones.count("staff_permissions_changed") == 1


# --- último owner ---------------------------------------------------------------------------------------------


async def test_el_ultimo_owner_no_se_desactiva_ni_pierde_is_owner_409(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    h = _h(escenario, "owner")
    yo = escenario["fila"]["owner"]
    r = await http(app).post(f"/staff/{yo}/desactivar", headers=h)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "ultimo_owner"
    assert "owner" in r.json()["detail"]["mensaje"]
    r = await http(app).put(f"/staff/{yo}/owner", json={"is_owner": False}, headers=h)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "ultimo_owner"
    assert await _estado(db_superuser, yo) == (True, True)
    assert await _auditoria(db_superuser, escenario["a"]) == []  # lo rechazado hizo ROLLBACK, sin audit


async def test_con_dos_owners_uno_puede_dejar_de_serlo_y_el_otro_queda_protegido(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    gestor = escenario["fila"]["gestor"]
    r = await http(app).put(f"/staff/{gestor}/owner", json={"is_owner": True}, headers=_h(escenario, "owner"))
    assert r.status_code == 200 and r.json()["is_owner"] is True
    # el primer owner se baja a sí mismo (ahora hay otro)
    yo = escenario["fila"]["owner"]
    r = await http(app).put(f"/staff/{yo}/owner", json={"is_owner": False}, headers=_h(escenario, "owner"))
    assert r.status_code == 200 and r.json()["is_owner"] is False
    # el que queda es el último: no se puede tocar
    nuevo_owner = {
        "Cookie": "__Host-dash_acceso="
        + token(user_id=escenario["auth"]["gestor"], tenant_id=escenario["a"], is_owner=True, aal="aal2", totp_hace=0),
        "Origin": ORIGEN,
    }
    r = await http(app).post(f"/staff/{gestor}/desactivar", headers=nuevo_owner)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "ultimo_owner"
    assert [a[0] for a in await _auditoria(db_superuser, escenario["a"])] == [
        "staff_owner_granted",
        "staff_owner_revoked",
    ]


# --- permisos, baja y auditoría -------------------------------------------------------------------------------


async def test_owner_cambia_permisos_y_queda_en_audit_log_sin_pii(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    destino = escenario["fila"]["lectura"]
    r = await http(app).put(
        f"/staff/{destino}/permisos",
        json={"permission_keys": ["view_bookings", "edit_prices"]},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 200, r.text
    assert await _permisos(db_superuser, destino) == ["edit_prices", "view_bookings"]
    r = await http(app).put(
        f"/staff/{destino}/permisos", json={"permission_keys": ["clave_inventada"]}, headers=_h(escenario, "owner")
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "permiso_desconocido"
    assert await _permisos(db_superuser, destino) == ["edit_prices", "view_bookings"]
    audit = await _auditoria(db_superuser, escenario["a"])
    assert len(audit) == 1
    accion, entidad, entidad_id, metadata = audit[0]
    assert (accion, entidad, entidad_id) == ("staff_permissions_changed", "tenant_user", destino)
    assert metadata == {"agregados": ["edit_prices"], "quitados": []}


async def test_baja_y_reactivacion_conservan_la_fila_y_cortan_el_acceso(dashboard, escenario, db_superuser):
    app = _app(dashboard)
    destino = escenario["fila"]["lectura"]
    filas_antes = await db_superuser.fetchval(
        "select count(*) from public.tenant_users where tenant_id = $1", escenario["a"]
    )
    r = await http(app).post(f"/staff/{destino}/desactivar", headers=_h(escenario, "owner"))
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert (
        await db_superuser.fetchval("select count(*) from public.tenant_users where tenant_id = $1", escenario["a"])
        == filas_antes
    )
    assert (await _estado(db_superuser, destino))[1] is False
    # el desactivado ya no entra (estado leído en vivo)
    assert (await http(app).get("/staff", headers=_h(escenario, "lectura", escribe=False))).status_code == 403
    r = await http(app).post(f"/staff/{destino}/reactivar", headers=_h(escenario, "owner"))
    assert r.status_code == 200 and r.json()["is_active"] is True
    assert await _permisos(db_superuser, destino) == ["view_bookings"]
    assert [a[0] for a in await _auditoria(db_superuser, escenario["a"])] == ["staff_deactivated", "staff_reactivated"]
    # reactivada queda como invitación pendiente: no entra hasta que la acepta ella
    listado = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
    assert {f["id"]: f for f in listado.json()["staff"]}[str(destino)]["invitacion_pendiente"] is True
    r = await http(app).get("/staff", headers=_h(escenario, "lectura", escribe=False))
    assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "negocio_no_disponible")
    r = await http(app).post(f"/auth/invitaciones/{destino}/aceptar", headers=_h(escenario, "lectura"))
    assert r.status_code == 200, r.text
    assert await db_superuser.fetchval("select aceptada_at is not null from public.tenant_users where id = $1", destino)


async def test_owner_invita_y_el_nuevo_staff_queda_con_sus_permisos(dashboard, escenario, db_superuser):
    invitado = escenario["auth"]["invitado"]
    # como en Supabase: la cuenta que devuelve la API tiene el email invitado
    correo = await db_superuser.fetchval("select email from auth.users where id = $1", invitado)
    app = _app(dashboard, cliente_admin=auth_admin_http(invitado))
    r = await http(app).post(
        "/staff/invitaciones",
        json={
            "email": correo,
            "nombre": "Ana Pérez",
            "permission_keys": ["view_bookings", "manage_schedule"],
        },
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 201, r.text
    nuevo = uuid.UUID(r.json()["tenant_user_id"])
    assert "prueba.invalid" not in r.text
    assert await _estado(db_superuser, nuevo) == (False, True)
    assert await _permisos(db_superuser, nuevo) == ["manage_schedule", "view_bookings"]
    audit = await _auditoria(db_superuser, escenario["a"])
    assert [a[0] for a in audit] == ["staff_invited"]
    assert "prueba.invalid" not in json.dumps(audit, default=str)
    # reintentar la misma invitación no duplica ni cambia permisos
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": correo, "nombre": "Ana Pérez", "permission_keys": []},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 200 and r.json()["creado"] is False
    assert await _permisos(db_superuser, nuevo) == ["manage_schedule", "view_bookings"]

    # La API resuelve un email que el negocio no conoce a una cuenta que ya está en el equipo: se ve como alguien nuevo
    otro = f"otro-{invitado.hex[:12]}@prueba.invalid"
    cuerpo = {"email": otro, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
    assert r.status_code == 201 and r.json()["creado"] is True, r.text
    sin_cuenta = uuid.UUID(r.json()["tenant_user_id"])
    fila = await db_superuser.fetchrow(
        "select auth_user_id, aceptada_at, pending_invite_email from public.tenant_users where id = $1", sin_cuenta
    )
    assert (fila["auth_user_id"], fila["aceptada_at"], fila["pending_invite_email"]) == (None, None, otro)
    lista = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
    persona = {f["id"]: f for f in lista.json()["staff"]}[str(sin_cuenta)]
    assert (persona["email"], persona["invitacion_pendiente"], persona["es_yo"]) == (otro, True, False)
    r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
    assert r.status_code == 200 and r.json() == {"tenant_user_id": str(sin_cuenta), "creado": False}


async def test_invitar_con_la_api_de_auth_caida_no_deja_filas(dashboard, escenario, db_superuser):
    app = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"], estado=500))
    antes = await db_superuser.fetchval("select count(*) from public.tenant_users where tenant_id = $1", escenario["a"])
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 503 and r.json()["detail"]["reintentable"] is True
    assert (
        await db_superuser.fetchval("select count(*) from public.tenant_users where tenant_id = $1", escenario["a"])
        == antes
    )


# --- identidad (nombre y email) -------------------------------------------------------------------------------


async def test_listar_trae_nombre_y_email_de_cada_persona_y_nunca_los_de_otro_tenant(dashboard, escenario):
    app = _app(dashboard)
    for quien in ("owner", "gestor"):  # owner y quien tiene manage_staff
        r = await http(app).get("/staff", headers=_h(escenario, quien, escribe=False))
        assert r.status_code == 200, r.text
        por_id = {f["id"]: f for f in r.json()["staff"]}
        for n in ("owner", "gestor", "lectura"):
            f = por_id[str(escenario["fila"][n])]
            assert (f["nombre"], f["email"]) == (f"Persona {n}", escenario["correo"][n])
        assert "Persona b_" not in r.text and escenario["correo"]["b_owner"] not in r.text
    assert (await http(app).get("/staff", headers=_h(escenario, "lectura", escribe=False))).status_code == 403


async def test_staff_con_invitacion_pendiente_sale_con_email_y_nombre_null(dashboard, escenario, db_superuser):
    pendiente = await db_superuser.fetchval(
        "insert into public.tenant_users (tenant_id, pending_invite_email) values ($1, $2) returning id",
        escenario["a"],
        "pendiente@ejemplo.invalid",
    )
    r = await http(_app(dashboard)).get("/staff", headers=_h(escenario, "owner", escribe=False))
    fila = {f["id"]: f for f in r.json()["staff"]}[str(pendiente)]
    assert (fila["nombre"], fila["email"]) == (None, "pendiente@ejemplo.invalid")


async def test_la_funcion_de_identidad_rechaza_pedir_otro_tenant_desde_el_dashboard(dashboard, escenario):
    tx = dashboard.transaction()
    await tx.start()
    try:
        await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["a"]))
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await dashboard.fetch("select * from public.get_tenant_staff_identity($1)", escenario["b"])
    finally:
        await tx.rollback()


async def test_invitar_envia_el_nombre_a_la_api_y_exige_nombre_sin_dejar_filas(dashboard, escenario, db_superuser):
    peticiones: list = []
    app = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"], peticiones=peticiones))
    antes = await db_superuser.fetchval("select count(*) from public.tenant_users where tenant_id = $1", escenario["a"])
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": "nuevo@ejemplo.invalid", "permission_keys": []},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "nombre_invalido"
    assert peticiones == []
    assert (
        await db_superuser.fetchval("select count(*) from public.tenant_users where tenant_id = $1", escenario["a"])
        == antes
    )
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": "nuevo@ejemplo.invalid", "nombre": "  Nuevo   Nombre ", "permission_keys": []},
        headers=_h(escenario, "owner"),
    )
    assert r.status_code == 201, r.text
    assert peticiones == [{"email": "nuevo@ejemplo.invalid", "data": {"full_name": "Nuevo Nombre"}}]
    assert "Nuevo" not in json.dumps(await _auditoria(db_superuser, escenario["a"]), default=str)


# --- invitaciones con Idempotency-Key ------------------------------------------------------------------------


def _invitacion(escenario, **cambios):
    cuerpo = {"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    cuerpo.update(cambios)
    return cuerpo


async def test_invitar_con_la_misma_clave_manda_un_solo_mail_y_repite_la_respuesta(dashboard, escenario, db_superuser):
    peticiones: list = []
    app = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"], peticiones=peticiones))
    clave = str(uuid.uuid4())
    h = {**_h(escenario, "owner"), "Idempotency-Key": clave}
    primera = await http(app).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    segunda = await http(app).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    assert (primera.status_code, segunda.status_code) == (201, 201), (primera.text, segunda.text)
    assert segunda.json() == primera.json()
    assert segunda.headers["Idempotent-Replayed"] == "true"
    assert len(peticiones) == 1
    fila = await db_superuser.fetchrow(
        "select auth_user_id, operacion, estado_http, respuesta is not null as con_respuesta "
        "from public.claves_idempotencia_panel where tenant_id = $1 and clave = $2",
        escenario["a"],
        clave,
    )
    assert dict(fila) == {
        "auth_user_id": escenario["auth"]["owner"],
        "operacion": "invitacion",
        "estado_http": 201,
        "con_respuesta": True,
    }
    assert [a[0] for a in await _auditoria(db_superuser, escenario["a"])] == ["staff_invited"]
    otra = await http(app).post("/staff/invitaciones", json=_invitacion(escenario, nombre="Otra"), headers=h)
    assert otra.status_code == 409 and otra.json()["detail"]["codigo"] == "clave_reutilizada"
    assert len(peticiones) == 1


async def test_una_invitacion_que_falla_suelta_la_clave_y_el_reintento_funciona(dashboard, escenario, db_superuser):
    clave = str(uuid.uuid4())
    h = {**_h(escenario, "owner"), "Idempotency-Key": clave}
    caida = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"], estado=500))
    r = await http(caida).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    assert r.status_code == 503
    assert (
        await db_superuser.fetchval("select count(*) from public.claves_idempotencia_panel where clave = $1", clave)
        == 0
    )
    peticiones: list = []
    sana = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"], peticiones=peticiones))
    r = await http(sana).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    assert r.status_code == 201 and len(peticiones) == 1


async def test_una_invitacion_en_curso_es_409_y_pasada_la_espera_se_retoma(dashboard, escenario, db_superuser):
    clave = str(uuid.uuid4())
    h = {**_h(escenario, "owner"), "Idempotency-Key": clave}
    peticiones: list = []
    app = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"], peticiones=peticiones))
    # El pedido original queda en curso: se toma la clave a mano con la huella real, sin respuesta.
    from dashboard_backend import idempotencia as idem  # noqa: PLC0415

    huella = idem.huella_del_pedido(clave, "invitacion", _invitacion(escenario))
    await db_superuser.execute(
        "insert into public.claves_idempotencia_panel (tenant_id, auth_user_id, clave, operacion, huella) "
        "values ($1, $2, $3, 'invitacion', $4)",
        escenario["a"],
        escenario["auth"]["owner"],
        clave,
        huella,
    )
    r = await http(app).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "pedido_en_curso"
    assert peticiones == []
    await db_superuser.execute(
        "update public.claves_idempotencia_panel set created_at = now() - interval '3 minutes' where clave = $1", clave
    )
    r = await http(app).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    assert r.status_code == 201 and len(peticiones) == 1
    assert (
        await db_superuser.fetchval("select estado_http from public.claves_idempotencia_panel where clave = $1", clave)
        == 201
    )


async def test_un_gestor_sin_owner_no_deja_ninguna_clave(dashboard, escenario, db_superuser):
    clave = str(uuid.uuid4())
    app = _app(dashboard, cliente_admin=auth_admin_http(escenario["auth"]["invitado"]))
    h = {**_h(escenario, "gestor"), "Idempotency-Key": clave}
    r = await http(app).post("/staff/invitaciones", json=_invitacion(escenario), headers=h)
    assert r.status_code == 403
    assert (
        await db_superuser.fetchval("select count(*) from public.claves_idempotencia_panel where clave = $1", clave)
        == 0
    )


# --- la misma cuenta en dos negocios --------------------------------------------------------------------------


def _como_en(escenario, quien, negocio):
    """La cuenta `quien` pidiendo operar en `negocio` (`"a"` o `"b"`)."""
    cookie = token(user_id=escenario["auth"][quien], tenant_id=escenario[negocio], aal="aal1")
    return {"Cookie": f"__Host-dash_acceso={cookie}", "Origin": ORIGEN}


async def test_invitar_desde_a_una_cuenta_de_b_queda_pendiente_hasta_que_la_acepta(dashboard, escenario, db_superuser):
    correo = CorreoSimulado()
    confirmada = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
    app = _app(dashboard, cliente_admin=AuthAdminSimulado(error=confirmada), cliente_email=correo)
    cuerpo = {"email": escenario["correo"]["b_staff"], "nombre": "Nombre en A", "permission_keys": ["view_bookings"]}
    r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
    assert r.status_code == 201, r.text
    en_a = uuid.UUID(r.json()["tenant_user_id"])
    assert [m["destino"] for m in correo.enviados] == [escenario["correo"]["b_staff"]]

    lista = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
    por_id = {f["id"]: f for f in lista.json()["staff"]}
    assert por_id[str(en_a)]["invitacion_pendiente"] is True and por_id[str(en_a)]["nombre"] == "Nombre en A"
    for texto in (r.text, lista.text):  # nada de su otro negocio
        assert "Persona b_staff" not in texto and str(escenario["fila"]["b_staff"]) not in texto
        assert str(escenario["b"]) not in texto

    # Sin aceptar no hay acceso ni figura entre sus negocios.
    antes = await http(app).get("/auth/negocios", headers=_como_en(escenario, "b_staff", "b"))
    assert [n["id"] for n in antes.json()["negocios"]] == [str(escenario["b"])]
    entrar = f"/auth/negocios/{escenario['a']}/entrar"
    assert (await http(app).post(entrar, headers=_como_en(escenario, "b_staff", "b"))).status_code == 403

    # Otra cuenta no puede aceptarla.
    aceptar = f"/auth/invitaciones/{en_a}/aceptar"
    assert (await http(app).post(aceptar, headers=_h(escenario, "lectura"))).status_code == 404
    r = await http(app).post(aceptar, headers=_como_en(escenario, "b_staff", "b"))
    assert r.status_code == 200 and r.json() == {"tenant_id": str(escenario["a"]), "ya_era_parte": False}, r.text
    assert (await http(app).post(aceptar, headers=_como_en(escenario, "b_staff", "b"))).status_code == 200
    assert (await http(app).post(entrar, headers=_como_en(escenario, "b_staff", "a"))).status_code == 200
    acciones = [a[0] for a in await _auditoria(db_superuser, escenario["a"])]
    assert acciones == ["staff_invited", "staff_invitation_accepted", "auth_negocio_seleccionado"]
    assert await _auditoria(db_superuser, escenario["b"]) == []

    # La baja en A no toca su acceso en B.
    assert (await http(app).post(f"/staff/{en_a}/desactivar", headers=_h(escenario, "owner"))).status_code == 200
    assert await _estado(db_superuser, escenario["fila"]["b_staff"]) == (False, True)
    assert (await http(app).post(entrar, headers=_como_en(escenario, "b_staff", "a"))).status_code == 403
    entrar_b = f"/auth/negocios/{escenario['b']}/entrar"
    assert (await http(app).post(entrar_b, headers=_como_en(escenario, "b_staff", "b"))).status_code == 200
    r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "staff_ya_en_este_negocio"


async def test_cuenta_nueva_y_existente_se_ven_igual_y_la_nueva_queda_activa_al_confirmar(
    dashboard, escenario, db_superuser
):
    nueva = escenario["auth"]["invitado"]
    correo_nueva = await db_superuser.fetchval("select email from auth.users where id = $1", nueva)
    confirmada = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
    casos = {
        correo_nueva: _app(dashboard, cliente_admin=auth_admin_http(nueva)),
        escenario["correo"]["b_staff"]: _app(dashboard, cliente_admin=AuthAdminSimulado(error=confirmada)),
    }
    filas = {}
    for correo, app in casos.items():
        cuerpo = {"email": correo, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
        r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
        assert r.status_code == 201 and r.json()["creado"] is True, r.text
        filas[correo] = r.json()["tenant_user_id"]

    app = casos[correo_nueva]
    lista = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
    por_id = {f["id"]: f for f in lista.json()["staff"]}
    # Solo difiere lo que identifica a cada persona.
    propio = ("id", "email", "created_at")
    vistas = [{k: v for k, v in por_id[f].items() if k not in propio} for f in filas.values()]
    assert vistas[0] == vistas[1] and vistas[0]["invitacion_pendiente"] is True

    fila_nueva = filas[correo_nueva]
    ruta_owner = f"/staff/{fila_nueva}/owner"
    r = await http(app).put(ruta_owner, json={"is_owner": True}, headers=_h(escenario, "owner"))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "invitacion_pendiente"
    entrar = f"/auth/negocios/{escenario['a']}/entrar"
    assert (await http(app).post(entrar, headers=_como_en(escenario, "invitado", "a"))).status_code == 403

    # Confirmar el email (lo hace Supabase Auth al canjear el enlace) la deja activa, sin ningún otro paso.
    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", nueva)
    assert (await http(app).post(entrar, headers=_como_en(escenario, "invitado", "a"))).status_code == 200
    lista = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
    por_id = {f["id"]: f for f in lista.json()["staff"]}
    assert por_id[fila_nueva]["invitacion_pendiente"] is False
    assert por_id[filas[escenario["correo"]["b_staff"]]]["invitacion_pendiente"] is True


async def test_el_recorrido_entero_no_dice_si_el_email_nuevo_es_de_alguien_del_equipo(
    dashboard, escenario, db_superuser
):
    """Invitar, listar, reinvitar, retirar, volver a invitar y reactivar: igual para el email nuevo de alguien que ya
    tiene una fila en el negocio y para el de alguien sin relación."""
    invitado = escenario["auth"]["invitado"]
    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2)", escenario["a"], invitado
    )
    cambiado = f"cambiado-{invitado.hex[:12]}@prueba.invalid"
    await db_superuser.execute("update auth.users set email = $2 where id = $1", invitado, cambiado)

    async def _recorrido(correo):
        confirmada = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
        app = _app(dashboard, cliente_admin=AuthAdminSimulado(error=confirmada))
        cuerpo = {"email": correo, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
        h = _h(escenario, "owner")

        async def _invitar():
            return await http(app).post("/staff/invitaciones", json=cuerpo, headers=h)

        alta = await _invitar()
        fila = alta.json()["tenant_user_id"]

        def _sin_id(valor):
            return {k: ("<fila>" if v == fila else v) for k, v in valor.items()}

        async def _listado():
            r = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
            [persona] = [f for f in r.json()["staff"] if f["id"] == fila]
            return {k: v for k, v in persona.items() if k not in ("id", "email", "created_at")}

        vistas = [(alta.status_code, _sin_id(alta.json())), await _listado()]
        for accion in (None, "desactivar", None, "reactivar", None):
            r = await (_invitar() if accion is None else http(app).post(f"/staff/{fila}/{accion}", headers=h))
            vistas.append((r.status_code, _sin_id(r.json())))
            vistas.append(await _listado())
        return vistas

    relacionada = await _recorrido(cambiado)
    ajena = await _recorrido(escenario["correo"]["b_staff"])

    assert relacionada == ajena
    assert [v[0] for v in ajena if isinstance(v, tuple)] == [201, 200, 200, 409, 200, 200]


async def test_aceptar_la_invitacion_del_email_nuevo_se_ve_igual_que_la_de_alguien_sin_relacion(
    dashboard, escenario, db_superuser
):
    """La cuenta ya tiene una fila pendiente bajo otro email: acepta la invitación nueva, con sus permisos, y la
    anterior sigue en el listado como estaba."""
    invitado = escenario["auth"]["invitado"]
    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
    viejo = await db_superuser.fetchval("select email from auth.users where id = $1", invitado)
    anterior = await db_superuser.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2) returning id",
        escenario["a"],
        invitado,
    )
    cambiado = f"cambiado-{invitado.hex[:12]}@prueba.invalid"
    await db_superuser.execute("update auth.users set email = $2 where id = $1", invitado, cambiado)
    confirmada = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
    app = _app(dashboard, cliente_admin=AuthAdminSimulado(error=confirmada))

    vistas = {}
    for quien, correo in (("invitado", cambiado), ("b_staff", escenario["correo"]["b_staff"])):
        cuerpo = {"email": correo, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
        r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
        assert r.status_code == 201, r.text
        nueva = r.json()["tenant_user_id"]
        r = await http(app).post(f"/auth/invitaciones/{nueva}/aceptar", headers=_como_en(escenario, quien, "a"))
        assert r.status_code == 200, r.text
        lista = await http(app).get("/staff", headers=_h(escenario, "owner", escribe=False))
        por_id = {f["id"]: f for f in lista.json()["staff"]}
        assert por_id[nueva]["email"] == correo
        assert await _permisos(db_superuser, uuid.UUID(nueva)) == ["view_bookings"]
        vistas[quien] = {k: v for k, v in por_id[nueva].items() if k not in ("id", "email", "created_at")}

    assert vistas["invitado"] == vistas["b_staff"] and vistas["invitado"]["invitacion_pendiente"] is False
    previa = por_id[str(anterior)]
    assert (previa["email"], previa["invitacion_pendiente"]) == (viejo, True)


async def test_la_invitacion_anterior_no_se_acepta_por_su_enlace_salvo_que_sea_la_ultima_mandada(
    dashboard, escenario, db_superuser
):
    invitado = escenario["auth"]["invitado"]
    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
    anterior = await db_superuser.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2) returning id",
        escenario["a"],
        invitado,
    )
    cambiado = f"cambiado-{invitado.hex[:12]}@prueba.invalid"
    await db_superuser.execute("update auth.users set email = $2 where id = $1", invitado, cambiado)
    confirmada = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
    app = _app(dashboard, cliente_admin=AuthAdminSimulado(error=confirmada))
    h = _h(escenario, "owner")
    cuerpo = {"email": cambiado, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    nueva = (await http(app).post("/staff/invitaciones", json=cuerpo, headers=h)).json()["tenant_user_id"]

    async def _aceptar(fila):
        como = _como_en(escenario, "invitado", "a")
        return await http(app).post(f"/auth/invitaciones/{fila}/aceptar", headers=como)

    async def _ofrecidas():
        r = await http(app).get("/auth/invitaciones", headers=_como_en(escenario, "invitado", "a"))
        return [i["id"] for i in r.json()["invitaciones"]]

    r = await _aceptar(anterior)
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "invitacion_no_encontrada"
    assert await _ofrecidas() == [nueva]

    for accion in ("desactivar", "reactivar"):
        assert (await http(app).post(f"/staff/{anterior}/{accion}", headers=h)).status_code == 200
    assert (await _aceptar(nueva)).status_code == 404
    assert await _ofrecidas() == [str(anterior)]

    # reinvitar el email nuevo la vuelve a hacer la vigente, con sus permisos
    assert (await http(app).post("/staff/invitaciones", json=cuerpo, headers=h)).json()["creado"] is False
    assert (await _aceptar(anterior)).status_code == 404
    assert (await _aceptar(nueva)).status_code == 200
    assert await _permisos(db_superuser, uuid.UUID(nueva)) == ["view_bookings"]


async def test_dos_negocios_invitan_un_email_sin_cuenta_y_confirmar_no_elige_por_la_persona(
    dashboard, escenario, db_superuser
):
    """B conserva una invitación sin cuenta a un email que quedó libre; A lo invita, nace la cuenta y B reinvita. Al
    confirmar no se acepta ninguna: la persona las ve y elige."""
    invitado = escenario["auth"]["invitado"]
    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
    libre = await db_superuser.fetchval("select email from auth.users where id = $1", invitado)
    anterior = await db_superuser.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2) returning id",
        escenario["b"],
        invitado,
    )
    cambiado = f"cambiado-{invitado.hex[:12]}@prueba.invalid"
    await db_superuser.execute("update auth.users set email = $2 where id = $1", invitado, cambiado)
    confirmada = ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True)
    app = _app(dashboard, cliente_admin=AuthAdminSimulado(error=confirmada))
    permisos = {"nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    h_b = _h(escenario, "b_owner")
    r = await http(app).post("/staff/invitaciones", json={"email": cambiado, **permisos}, headers=h_b)
    r = await http(app).post(
        f"/auth/invitaciones/{r.json()['tenant_user_id']}/aceptar", headers=_como_en(escenario, "invitado", "b")
    )
    assert r.status_code == 200, r.text

    # El email quedó libre: A lo invita y Auth crea la cuenta; después B reinvita.
    nuevo = escenario["auth"]["nuevo"] = uuid.uuid4()
    await db_superuser.execute("insert into auth.users (id, email) values ($1, $2)", nuevo, libre)
    app = _app(dashboard, cliente_admin=auth_admin_http(nuevo))
    cuerpo = {"email": libre, **permisos}
    r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "owner"))
    assert r.status_code == 201, r.text
    en_a = r.json()["tenant_user_id"]
    r = await http(app).post("/staff/invitaciones", json=cuerpo, headers=h_b)
    assert r.status_code == 200 and r.json()["tenant_user_id"] == str(anterior), r.text

    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", nuevo)
    for negocio in ("a", "b"):
        entrar = f"/auth/negocios/{escenario[negocio]}/entrar"
        assert (await http(app).post(entrar, headers=_como_en(escenario, "nuevo", negocio))).status_code == 403
    r = await http(app).get("/auth/invitaciones", headers=_como_en(escenario, "nuevo", "a"))
    assert sorted(i["id"] for i in r.json()["invitaciones"]) == sorted([en_a, str(anterior)])

    aceptar = f"/auth/invitaciones/{anterior}/aceptar"
    assert (await http(app).post(aceptar, headers=_como_en(escenario, "nuevo", "b"))).status_code == 200
    entrar = f"/auth/negocios/{escenario['a']}/entrar"
    assert (await http(app).post(entrar, headers=_como_en(escenario, "nuevo", "a"))).status_code == 403


async def _aceptadas(db, cuenta):
    filas = await db.fetch(
        "select tenant_id, aceptada_at is not null as aceptada from public.tenant_users where auth_user_id = $1", cuenta
    )
    return {f["tenant_id"]: f["aceptada"] for f in filas}


async def test_confirmar_mientras_otro_negocio_invita_espera_y_no_acepta_ninguna(
    escenario, db_superuser, db_superuser_aparte, esperar_bloqueada_por
):
    invitado = escenario["auth"]["invitado"]
    alta = "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2)"
    await db_superuser.execute(alta, escenario["a"], invitado)
    async with db_superuser.transaction():
        # el alta de B a medio hacer, con el mismo lock por cuenta que toma invitar_staff
        await db_superuser.execute(_SQL_BLOQUEAR_CUENTA, invitado)
        await db_superuser.execute(alta, escenario["b"], invitado)
        confirmar = asyncio.create_task(
            db_superuser_aparte.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
        )
        await esperar_bloqueada_por(db_superuser, db_superuser, confirmar)
    await confirmar

    assert await _aceptadas(db_superuser, invitado) == {escenario["a"]: False, escenario["b"]: False}


async def test_invitar_mientras_se_confirma_espera_y_deja_la_segunda_pendiente(
    dashboard, escenario, db_superuser, db_superuser_aparte, esperar_bloqueada_por
):
    invitado = escenario["auth"]["invitado"]
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2)", escenario["a"], invitado
    )
    correo = await db_superuser.fetchval("select email from auth.users where id = $1", invitado)
    app = _app(dashboard, cliente_admin=auth_admin_http(invitado))
    cuerpo = {"email": correo, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    async with db_superuser_aparte.transaction():
        await db_superuser_aparte.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
        invitar = asyncio.create_task(
            http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(escenario, "b_owner"))
        )
        await esperar_bloqueada_por(db_superuser, db_superuser_aparte, invitar)
    r = await invitar

    assert r.status_code == 201, r.text
    assert await _aceptadas(db_superuser, invitado) == {escenario["a"]: True, escenario["b"]: False}


async def test_aceptar_mientras_el_negocio_invita_de_nuevo_espera_y_ya_no_vale_la_anterior(
    dashboard, escenario, db_superuser, esperar_bloqueada_por
):
    invitado = escenario["auth"]["invitado"]
    await db_superuser.execute("update auth.users set email_confirmed_at = now() where id = $1", invitado)
    anterior = await db_superuser.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id) values ($1, $2) returning id",
        escenario["a"],
        invitado,
    )
    cambiado = f"cambiado-{invitado.hex[:12]}@prueba.invalid"
    await db_superuser.execute("update auth.users set email = $2 where id = $1", invitado, cambiado)
    app = _app(dashboard)
    async with db_superuser.transaction():
        # el alta sin cuenta a medio hacer, con el lock por cuenta que toma invitar_staff
        await db_superuser.execute(_SQL_BLOQUEAR_CUENTA, invitado)
        nueva = await db_superuser.fetchval(
            "insert into public.tenant_users (tenant_id, display_name, pending_invite_email) "
            "values ($1, 'Ana', $2) returning id",
            escenario["a"],
            cambiado,
        )
        como = _como_en(escenario, "invitado", "a")
        aceptar = asyncio.create_task(http(app).post(f"/auth/invitaciones/{anterior}/aceptar", headers=como))
        await esperar_bloqueada_por(db_superuser, db_superuser, aceptar)

    assert (await aceptar).status_code == 404
    r = await http(app).get("/auth/invitaciones", headers=_como_en(escenario, "invitado", "a"))
    assert [i["id"] for i in r.json()["invitaciones"]] == [str(nueva)]
