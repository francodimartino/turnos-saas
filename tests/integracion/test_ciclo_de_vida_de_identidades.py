"""Ciclo de vida de las identidades de punta a punta, contra Postgres real y con los roles reales de la base.

Las apps FastAPI reales (`dashboard_backend` y `admin_backend`) corren en proceso, cada una con la conexión de su
rol de login (`dashboard_service` y `platform_admin`: ninguno es superusuario, así que la RLS manda de verdad). Los
JWT se firman con el secreto efímero de cada app, pero el estado vivo (tenant, staff, permisos, platform admin) se
lee de la base en cada pedido, que es lo que se prueba: una sesión emitida ANTES de un cambio de estado no sobrevive
al cambio.

Cada caso lleva su control negativo: la sesión de otro negocio (o de otro admin) con los mismos permisos sigue
funcionando mientras la afectada se corta, y se reactiva con el mismo token cuando el estado se revierte.

Segundo TOTP: la app, la base y los roles son reales (la sesión viva del owner se lee de Postgres); lo único simulado
es la API de factores de Supabase Auth (`GET /user` y `POST /factors`), porque la base local del CI levanta solo base y
auth y no se puede dar de alta un factor verificado sin un navegador que genere el código. Es el límite de esa prueba:
la regla que se prueba es la del backend (aal1 con un factor verificado se rechaza, aal2 pasa), no la de GoTrue.

Cubre: baja de staff, quitar un permiso, suspender o dar de baja un negocio desde el admin, baja de un platform admin,
casos límite de los endpoints de staff (listas vacías, duplicados, valores en el borde, ids inexistentes), concurrencia
sobre el último owner y aislamiento entre dos negocios con el rol real `dashboard_service`. Datos y correos inventados.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager

import pytest
from admin_backend.tests.soporte import app_de_prueba as app_admin_de_prueba
from admin_backend.tests.soporte import bearer as bearer_admin
from admin_backend.tests.soporte import http as http_admin
from dashboard_backend.tests.soporte import ORIGEN, token
from dashboard_backend.tests.soporte import app_de_prueba as app_dashboard_de_prueba
from dashboard_backend.tests.soporte import http as http_dashboard

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

PERMISOS_DEL_GESTOR = ("manage_staff", "view_bookings")


class _PoolDeUnaConexion:
    """Adapta una conexión de `conectar_como` a la interfaz de pool (un pedido toma una sola conexión a la vez)."""

    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


async def _crear_persona(db, tenant, nombre, *, es_owner=False, permisos=()):
    auth_id = uuid.uuid4()
    await db.execute(
        "insert into auth.users (id, email, raw_user_meta_data) values ($1, $2, $3::jsonb)",
        auth_id,
        f"{auth_id.hex[:12]}@prueba.invalid",
        json.dumps({"full_name": f"Persona {nombre}"}),
    )
    fila = await db.fetchval(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
        "values ($1, $2, $3, now()) returning id",
        tenant,
        auth_id,
        es_owner,
    )
    for clave in permisos:
        await db.execute(
            "insert into public.tenant_user_permissions (tenant_user_id, permission_key) values ($1, $2)", fila, clave
        )
    return auth_id, fila


@pytest.fixture
async def escenario(db_superuser):
    """Negocio A (owner, gestor con manage_staff y view_bookings, lectura con view_bookings) y negocio B (igual)."""
    sufijo = uuid.uuid4().hex[:8]
    ta, tb = uuid.uuid4(), uuid.uuid4()
    for t, n in ((ta, "a"), (tb, "b")):
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-vida-{n}-{sufijo}"
        )
    auth: dict[str, uuid.UUID] = {}
    filas: dict[str, uuid.UUID] = {}
    quienes = {
        "owner": (ta, True, ()),
        "gestor": (ta, False, PERMISOS_DEL_GESTOR),
        "lectura": (ta, False, ("view_bookings",)),
        "b_owner": (tb, True, ()),
        "b_gestor": (tb, False, PERMISOS_DEL_GESTOR),
        "b_lectura": (tb, False, ("view_bookings",)),
    }
    for nombre, (tenant, es_owner, permisos) in quienes.items():
        auth[nombre], filas[nombre] = await _crear_persona(
            db_superuser, tenant, nombre, es_owner=es_owner, permisos=permisos
        )
    admin, otro_admin = uuid.uuid4(), uuid.uuid4()
    for u in (admin, otro_admin):
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", u, f"{u.hex[:12]}@prueba.invalid"
        )
        await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", u)
    estado = {
        "a": ta,
        "b": tb,
        "auth": auth,
        "fila": filas,
        "admin": admin,
        "otro_admin": otro_admin,
        "extras": [],
    }
    try:
        yield estado
    finally:
        tenants = [ta, tb]
        usuarios = [*auth.values(), admin, otro_admin, *estado["extras"]]
        async with db_superuser.transaction():
            # Limpieza sin triggers (último owner, audit_log solo-agregar): vale solo dentro de esta transacción.
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute(
                "delete from public.audit_log where tenant_id = any($1::uuid[]) or actor_id = any($2::uuid[])",
                tenants,
                [admin, otro_admin],
            )
            await db_superuser.execute(
                "delete from public.tenant_user_permissions where tenant_id = any($1::uuid[])", tenants
            )
            await db_superuser.execute("delete from public.tenant_users where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", tenants)
            await db_superuser.execute(
                "delete from public.platform_admins where auth_user_id = any($1::uuid[])", [admin, otro_admin]
            )
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", usuarios)


@pytest.fixture
async def dashboard(conectar_como):
    """App del dashboard con la conexión del rol real `dashboard_service`."""
    app, _, _ = app_dashboard_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    return app


@pytest.fixture
async def admin(conectar_como):
    """App del admin con la conexión del rol real `platform_admin`."""
    app, _, _ = app_admin_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("platform_admin")))
    return app


def _cab(escenario, quien, *, escribe=False):
    """Cabeceras de una sesión del dashboard emitida con los claims de ahora (aal2 si es owner)."""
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


# El listado de turnos pide un rango de fechas.
TURNOS = "/turnos?desde=2030-01-01T00:00:00Z&hasta=2030-01-02T00:00:00Z"

# Un pedido de cada uno de los permisos que usa el panel: (ruta, permiso que exige).
RUTAS_DE_LECTURA = {
    "/staff": "manage_staff",
    TURNOS: "view_bookings",
    "/clientes": "view_bookings",
}


async def _codigos(app, escenario, quien, rutas=("/auth/sesion", *RUTAS_DE_LECTURA)):
    """Estado de cada ruta con la sesión de `quien`: (status, codigo de error o None)."""
    salida = {}
    async with http_dashboard(app) as c:
        for ruta in rutas:
            r = await c.get(ruta, headers=_cab(escenario, quien))
            detalle = r.json().get("detail") if r.status_code >= 400 else None
            salida[ruta] = (r.status_code, detalle.get("codigo") if isinstance(detalle, dict) else None)
    return salida


# --- baja de staff --------------------------------------------------------------------------------------------


async def test_la_baja_de_un_staff_corta_su_sesion_emitida_antes_en_todo_lo_que_usa(dashboard, escenario, db_superuser):
    sesion_previa = _cab(escenario, "gestor")  # emitida antes de la baja, con la que se sigue pidiendo
    async with http_dashboard(dashboard) as c:
        for ruta in ("/auth/sesion", *RUTAS_DE_LECTURA):
            assert (await c.get(ruta, headers=sesion_previa)).status_code == 200, ruta

        baja = await c.post(
            f"/staff/{escenario['fila']['gestor']}/desactivar", headers=_cab(escenario, "owner", escribe=True)
        )
        assert baja.status_code == 200 and baja.json()["is_active"] is False

        # el siguiente pedido con la misma sesión da 403 en cada endpoint, sin esperar a que venza el token
        for ruta in ("/auth/sesion", *RUTAS_DE_LECTURA):
            r = await c.get(ruta, headers=sesion_previa)
            assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "negocio_no_disponible"), ruta

        # controles negativos: quien no fue dado de baja y la misma persona-rol del otro negocio siguen entrando
        for quien in ("lectura", "owner", "b_gestor", "b_lectura", "b_owner"):
            for ruta in ("/auth/sesion", TURNOS):
                r = await c.get(ruta, headers=_cab(escenario, quien))
                assert r.status_code == 200, (quien, ruta, r.text)

        # reactivar no devuelve el acceso: queda pendiente de que la persona acepte
        alta = await c.post(
            f"/staff/{escenario['fila']['gestor']}/reactivar", headers=_cab(escenario, "owner", escribe=True)
        )
        assert alta.status_code == 200
        assert (await c.get("/staff", headers=sesion_previa)).status_code == 403
        # al aceptar vuelve con el mismo token: nada quedó guardado de la baja
        await db_superuser.execute(
            "update public.tenant_users set aceptada_at = now() where id = $1", escenario["fila"]["gestor"]
        )
        assert (await c.get("/staff", headers=sesion_previa)).status_code == 200


async def test_quien_se_da_de_baja_a_si_mismo_pierde_el_acceso_en_el_pedido_siguiente(dashboard, escenario):
    async with http_dashboard(dashboard) as c:
        yo = escenario["fila"]["gestor"]
        r = await c.post(f"/staff/{yo}/desactivar", headers=_cab(escenario, "gestor", escribe=True))
        assert r.status_code == 200 and r.json()["is_active"] is False
        r = await c.get("/staff", headers=_cab(escenario, "gestor"))
        assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "negocio_no_disponible")
        # el negocio B no se enteró
        assert (await c.get("/staff", headers=_cab(escenario, "b_gestor"))).status_code == 200


async def test_el_staff_de_otro_negocio_no_puede_dar_de_baja_ni_reactivar_a_nadie_de_este(
    dashboard, escenario, db_superuser
):
    async with http_dashboard(dashboard) as c:
        for destino in ("owner", "gestor", "lectura"):
            for accion in ("desactivar", "reactivar"):
                r = await c.post(
                    f"/staff/{escenario['fila'][destino]}/{accion}", headers=_cab(escenario, "b_gestor", escribe=True)
                )
                assert r.status_code == 404, (destino, accion, r.text)
    activos = await db_superuser.fetch(
        "select id from public.tenant_users where tenant_id = $1 and is_active", escenario["a"]
    )
    assert {f["id"] for f in activos} == {escenario["fila"][n] for n in ("owner", "gestor", "lectura")}


# --- quitar un permiso ----------------------------------------------------------------------------------------


async def test_quitar_un_permiso_da_403_justo_en_lo_que_lo_usa_y_en_nada_mas(dashboard, escenario):
    sesion_previa = _cab(escenario, "gestor")
    async with http_dashboard(dashboard) as c:
        owner = _cab(escenario, "owner", escribe=True)
        destino = escenario["fila"]["gestor"]

        r = await c.put(f"/staff/{destino}/permisos", json={"permission_keys": ["view_bookings"]}, headers=owner)
        assert r.status_code == 200, r.text
        r = await c.get("/staff", headers=sesion_previa)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "permiso_denegado")
        assert (await c.get(TURNOS, headers=sesion_previa)).status_code == 200
        assert (await c.get("/auth/sesion", headers=sesion_previa)).json()["permisos"] == ["view_bookings"]

        r = await c.put(f"/staff/{destino}/permisos", json={"permission_keys": []}, headers=owner)
        assert r.status_code == 200 and r.json()["permission_keys"] == []
        for ruta in RUTAS_DE_LECTURA:
            r = await c.get(ruta, headers=sesion_previa)
            assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "permiso_denegado"), ruta
        r = await c.get("/auth/sesion", headers=sesion_previa)
        assert r.status_code == 200 and r.json()["permisos"] == []

        # controles negativos: los mismos permisos del otro negocio y el owner de este no se movieron
        for quien in ("b_gestor", "owner"):
            for ruta in RUTAS_DE_LECTURA:
                assert (await c.get(ruta, headers=_cab(escenario, quien))).status_code == 200, (quien, ruta)

        # devolver el permiso reabre la puerta con la misma sesión
        r = await c.put(
            f"/staff/{destino}/permisos", json={"permission_keys": list(PERMISOS_DEL_GESTOR)}, headers=owner
        )
        assert r.status_code == 200
        assert (await c.get("/staff", headers=sesion_previa)).status_code == 200


async def test_un_owner_de_otro_negocio_no_cambia_los_permisos_de_este(dashboard, escenario, db_superuser):
    antes = await db_superuser.fetch(
        "select permission_key from public.tenant_user_permissions where tenant_user_id = $1 order by 1",
        escenario["fila"]["gestor"],
    )
    async with http_dashboard(dashboard) as c:
        r = await c.put(
            f"/staff/{escenario['fila']['gestor']}/permisos",
            json={"permission_keys": []},
            headers=_cab(escenario, "b_owner", escribe=True),
        )
        assert r.status_code == 404
    despues = await db_superuser.fetch(
        "select permission_key from public.tenant_user_permissions where tenant_user_id = $1 order by 1",
        escenario["fila"]["gestor"],
    )
    assert [f["permission_key"] for f in antes] == [f["permission_key"] for f in despues] == sorted(PERMISOS_DEL_GESTOR)


# --- suspender o dar de baja un negocio -----------------------------------------------------------------------


async def test_suspender_o_dar_de_baja_un_negocio_deja_inservibles_las_sesiones_de_todo_su_staff(
    dashboard, admin, escenario
):
    personas = ("owner", "gestor", "lectura")
    cab_admin = bearer_admin(user_id=escenario["admin"])
    t = f"/tenants/{escenario['a']}"

    async def _todo(esperado_a, codigo_a):
        for quien in personas:
            for ruta, (estado, codigo) in (await _codigos(dashboard, escenario, quien)).items():
                if quien == "lectura" and ruta in ("/staff",):
                    continue  # esa persona no tiene manage_staff: su 403 es por permiso, no por el negocio
                assert (estado, codigo) == (esperado_a, codigo_a), (quien, ruta)
        # control negativo: el negocio B sigue activo con las mismas rutas
        for ruta, (estado, _) in (await _codigos(dashboard, escenario, "b_owner")).items():
            assert estado == 200, ruta

    await _todo(200, None)
    async with http_admin(admin) as a:
        for accion, deshacer in (("suspender", "levantar-suspension"), ("dar-de-baja", "reactivar")):
            assert (await a.post(f"{t}/{accion}", headers=cab_admin)).status_code == 204, accion
            await _todo(403, "negocio_no_disponible")
            # la sesión sigue inservible para escribir también
            async with http_dashboard(dashboard) as c:
                r = await c.post(
                    f"/staff/{escenario['fila']['lectura']}/desactivar", headers=_cab(escenario, "owner", escribe=True)
                )
                assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "negocio_no_disponible")
            assert (await a.post(f"{t}/{deshacer}", headers=cab_admin)).status_code == 204, deshacer
            await _todo(200, None)


# --- baja de un platform admin --------------------------------------------------------------------------------


async def test_quitar_a_un_platform_admin_corta_su_sesion_en_todo_el_panel_y_no_la_del_otro(
    admin, escenario, db_superuser
):
    destinos = [
        ("GET", f"/tenants/{escenario['a']}"),
        ("GET", "/tenants"),
        ("GET", "/settings"),
        ("POST", f"/tenants/{escenario['a']}/suspender"),
    ]
    sesion_previa = bearer_admin(user_id=escenario["admin"])
    otra = bearer_admin(user_id=escenario["otro_admin"])
    async with http_admin(admin) as c:
        assert (await c.get(f"/tenants/{escenario['a']}", headers=sesion_previa)).status_code == 200
        await db_superuser.execute("delete from public.platform_admins where auth_user_id = $1", escenario["admin"])
        for metodo, ruta in destinos:
            r = await c.request(metodo, ruta, headers=sesion_previa)
            assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "no_es_platform_admin"), (metodo, ruta)
        # la baja no tocó nada y el otro admin sigue operando
        assert (
            await db_superuser.fetchval("select status from public.tenants where id = $1", escenario["a"]) == "active"
        )
        assert (await c.get(f"/tenants/{escenario['a']}", headers=otra)).status_code == 200
        # un staff de negocio con el claim de admin tampoco entra
        falso = bearer_admin(user_id=escenario["auth"]["owner"], tenant_id=escenario["a"], is_owner=True)
        assert (await c.get(f"/tenants/{escenario['a']}", headers=falso)).status_code == 403
        # y si vuelve a estar, el mismo token vuelve a servir
        await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", escenario["admin"])
        assert (await c.get(f"/tenants/{escenario['a']}", headers=sesion_previa)).status_code == 200


# --- casos límite: nunca un 500 -------------------------------------------------------------------------------


async def test_los_valores_de_borde_de_los_permisos_responden_con_error_de_dominio_nunca_500(
    dashboard, escenario, db_superuser
):
    destino = escenario["fila"]["lectura"]
    owner = _cab(escenario, "owner", escribe=True)
    url = f"/staff/{destino}/permisos"
    async with http_dashboard(dashboard) as c:
        # duplicados: se aplican una sola vez
        r = await c.put(url, json={"permission_keys": ["view_bookings", "view_bookings", "edit_prices"]}, headers=owner)
        assert r.status_code == 200 and r.json()["permission_keys"] == ["edit_prices", "view_bookings"]
        # vacío: quita todo
        r = await c.put(url, json={"permission_keys": []}, headers=owner)
        assert r.status_code == 200 and r.json()["permission_keys"] == []
        # el tope de la lista (50) pasa por la forma pero no por el catálogo; 51 ni siquiera pasa por la forma
        r = await c.put(url, json={"permission_keys": [f"clave_{i}" for i in range(50)]}, headers=owner)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "permiso_desconocido")
        r = await c.put(url, json={"permission_keys": [f"clave_{i}" for i in range(51)]}, headers=owner)
        assert r.status_code == 422
        # claves en el borde del largo y vacías
        for malo in ("", "   ", "x" * 65):
            r = await c.put(url, json={"permission_keys": [malo]}, headers=owner)
            assert r.status_code == 422, malo
        r = await c.put(url, json={"permission_keys": ["x" * 64]}, headers=owner)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "permiso_desconocido")
        # forma inválida del cuerpo
        for cuerpo in ({}, {"permission_keys": None}, {"permission_keys": "view_bookings"}, {"permission_keys": [1]}):
            assert (await c.put(url, json=cuerpo, headers=owner)).status_code == 422, cuerpo
        r = await c.put(url, content=b"{no es json", headers={**owner, "Content-Type": "application/json"})
        assert r.status_code == 422
        r = await c.put(f"/staff/{destino}/owner", json={"is_owner": "true"}, headers=owner)
        assert r.status_code == 422
        # nada de lo rechazado dejó rastros
        quedan = await db_superuser.fetch(
            "select permission_key from public.tenant_user_permissions where tenant_user_id = $1", destino
        )
        assert quedan == []


async def test_los_ids_invalidos_o_inexistentes_de_staff_son_422_o_404_nunca_500(dashboard, escenario):
    owner = _cab(escenario, "owner", escribe=True)
    inexistente = uuid.uuid4()
    async with http_dashboard(dashboard) as c:
        for ruta, metodo, cuerpo in (
            ("{}/permisos", "PUT", {"permission_keys": []}),
            ("{}/owner", "PUT", {"is_owner": False}),
            ("{}/desactivar", "POST", None),
            ("{}/reactivar", "POST", None),
        ):
            r = await c.request(metodo, "/staff/" + ruta.format(inexistente), json=cuerpo, headers=owner)
            assert (r.status_code, r.json()["detail"]["codigo"]) == (404, "no_encontrado"), ruta
            for malo in ("no-es-un-uuid", "0", "%20", "1" * 300):
                r = await c.request(metodo, "/staff/" + ruta.format(malo), json=cuerpo, headers=owner)
                assert r.status_code in (404, 422), (ruta, malo)
        # sin la cabecera Origin una escritura se rechaza antes de tocar nada
        r = await c.post(f"/staff/{escenario['fila']['lectura']}/desactivar", headers=_cab(escenario, "owner"))
        assert r.status_code == 403


async def test_dos_owners_que_se_dan_de_baja_a_la_vez_nunca_dejan_al_negocio_sin_owner(
    conectar_como, escenario, db_superuser
):
    auth2, fila2 = await _crear_persona(db_superuser, escenario["a"], "segundo owner", es_owner=True)
    escenario["extras"].append(auth2)
    escenario["auth"]["owner2"] = auth2
    escenario["fila"]["owner2"] = fila2
    app1, _, _ = app_dashboard_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    app2, _, _ = app_dashboard_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))

    def _owner(quien):
        return {
            "Cookie": "__Host-dash_acceso="
            + token(user_id=escenario["auth"][quien], tenant_id=escenario["a"], is_owner=True, aal="aal2", totp_hace=0),
            "Origin": ORIGEN,
        }

    async with http_dashboard(app1) as c1, http_dashboard(app2) as c2:
        r1, r2 = await asyncio.gather(
            c1.post(f"/staff/{escenario['fila']['owner2']}/desactivar", headers=_owner("owner")),
            c2.post(f"/staff/{escenario['fila']['owner']}/desactivar", headers=_owner("owner2")),
        )
    estados = sorted([r1.status_code, r2.status_code])
    # uno gana; el otro encuentra al negocio con un solo owner (409) o ya sin su propia sesión (403)
    assert estados[0] == 200 and estados[1] in (403, 409), (r1.text, r2.text)
    owners_activos = await db_superuser.fetchval(
        "select count(*) from public.tenant_users where tenant_id = $1 and is_owner and is_active", escenario["a"]
    )
    assert owners_activos == 1


async def test_dos_cambios_de_permisos_a_la_vez_sobre_la_misma_persona_terminan_en_uno_de_los_dos(
    conectar_como, escenario, db_superuser
):
    apps = [
        app_dashboard_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))[0] for _ in range(2)
    ]
    pedidos = [["view_bookings"], ["view_bookings", "manage_schedule", "edit_prices"]]
    destino = escenario["fila"]["lectura"]
    owner = _cab(escenario, "owner", escribe=True)
    async with http_dashboard(apps[0]) as c1, http_dashboard(apps[1]) as c2:
        r1, r2 = await asyncio.gather(
            c1.put(f"/staff/{destino}/permisos", json={"permission_keys": pedidos[0]}, headers=owner),
            c2.put(f"/staff/{destino}/permisos", json={"permission_keys": pedidos[1]}, headers=owner),
        )
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    quedan = [
        f["permission_key"]
        for f in await db_superuser.fetch(
            "select permission_key from public.tenant_user_permissions where tenant_user_id = $1 order by 1", destino
        )
    ]
    assert quedan in (sorted(pedidos[0]), sorted(pedidos[1]))


# --- aislamiento entre dos negocios con el rol real ------------------------------------------------------------


async def _como_negocio(conn, tenant, actor):
    """Abre la transacción con el contexto de un negocio, como lo hace `tenant_tx` (el rol sigue siendo el real)."""
    tx = conn.transaction()
    await tx.start()
    await conn.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
    await conn.execute("select set_config('app.current_actor_id', $1, true)", str(actor))
    return tx


async def test_con_el_rol_real_un_negocio_no_ve_ni_modifica_las_identidades_del_otro(
    conectar_como, escenario, db_superuser
):
    conn = await conectar_como("dashboard_service")
    assert await conn.fetchval("select current_setting('is_superuser')") == "off"
    propias = {escenario["fila"][n] for n in ("owner", "gestor", "lectura")}
    ajenas = {escenario["fila"][n] for n in ("b_owner", "b_gestor", "b_lectura")}

    tx = await _como_negocio(conn, escenario["a"], escenario["auth"]["owner"])
    try:
        visibles = {f["id"] for f in await conn.fetch("select id from public.tenant_users")}
        assert propias <= visibles and not (ajenas & visibles)
        permisos = await conn.fetch("select tenant_user_id from public.tenant_user_permissions")
        assert {f["tenant_user_id"] for f in permisos} <= propias
        assert [f["id"] for f in await conn.fetch("select id from public.tenants")] == [escenario["a"]]
        # escribir sobre lo ajeno no afecta ninguna fila (la RLS lo filtra) y alta con tenant ajeno es rechazada
        assert (
            await conn.execute(
                "update public.tenant_users set is_active = false where id = any($1::uuid[])", list(ajenas)
            )
            == "UPDATE 0"
        )
        assert (
            await conn.execute(
                "delete from public.tenant_user_permissions where tenant_user_id = any($1::uuid[])", list(ajenas)
            )
            == "DELETE 0"
        )
        with pytest.raises(asyncpg.PostgresError):
            await conn.execute(
                "insert into public.tenant_user_permissions (tenant_user_id, permission_key) "
                "values ($1, 'edit_prices')",
                escenario["fila"]["b_lectura"],
            )
    finally:
        await tx.rollback()

    # lo ajeno quedó como estaba (visto con el superusuario, fuera de la RLS)
    estado_b = await db_superuser.fetch(
        "select id, is_active from public.tenant_users where tenant_id = $1", escenario["b"]
    )
    assert {f["id"] for f in estado_b} == ajenas and all(f["is_active"] for f in estado_b)
    permisos_b = await db_superuser.fetchval(
        "select count(*) from public.tenant_user_permissions where tenant_id = $1", escenario["b"]
    )
    assert permisos_b == 3  # manage_staff y view_bookings del gestor, view_bookings de la lectura


# --- segundo TOTP solo con aal2 --------------------------------------------------------------------------------

FACTOR = str(uuid.uuid4())
FACTOR_VERIFICADO = {"id": FACTOR, "factor_type": "totp", "status": "verified"}
RESPUESTA_FACTOR = {"id": FACTOR, "type": "totp", "totp": {"qr_code": "<svg/>", "secret": "S", "uri": "otpauth://x"}}


async def test_agregar_un_segundo_totp_solo_se_acepta_con_aal2_y_no_se_mezcla_con_otro_negocio(
    conectar_como, escenario
):
    app_a, sb_a, _ = app_dashboard_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    sb_a.responder("GET", "/auth/v1/user", 200, {"id": FACTOR, "factors": [FACTOR_VERIFICADO]})
    sb_a.responder("POST", "/auth/v1/factors", 200, RESPUESTA_FACTOR)
    # negocio B: su owner todavía no tiene ningún factor (primer alta con aal1)
    app_b, sb_b, _ = app_dashboard_de_prueba(pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    sb_b.responder("GET", "/auth/v1/user", 200, {"id": FACTOR, "factors": []})
    sb_b.responder("POST", "/auth/v1/factors", 200, RESPUESTA_FACTOR)

    def _cab_owner(quien, tenant, aal, totp_hace=None):
        return {
            "Cookie": "__Host-dash_acceso="
            + token(user_id=escenario["auth"][quien], tenant_id=tenant, is_owner=True, aal=aal, totp_hace=totp_hace),
            "Origin": ORIGEN,
        }

    def _metodos(sb):
        return [(c.method, c.url.path) for c in sb.llamadas]

    async with http_dashboard(app_a) as ca, http_dashboard(app_b) as cb:
        # aal1 con un factor ya verificado: rechazado, sin dar de alta nada en Supabase
        r = await ca.post("/auth/mfa/enrolar", headers=_cab_owner("owner", escenario["a"], "aal1"))
        assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "mfa_ya_configurada")
        assert ("POST", "/auth/v1/factors") not in _metodos(sb_a)

        # control negativo: la sesión del owner de otro negocio, sin factores, sí puede dar su primer alta con aal1
        r = await cb.post("/auth/mfa/enrolar", headers=_cab_owner("b_owner", escenario["b"], "aal1"))
        assert r.status_code == 200, r.text
        assert ("POST", "/auth/v1/factors") in _metodos(sb_b)

        # y esa sesión de B no le abre la puerta al owner de A: seguir en aal1 en A sigue rechazado
        r = await ca.post("/auth/mfa/enrolar", headers=_cab_owner("owner", escenario["a"], "aal1"))
        assert r.status_code == 403

        # aal2 con un código TOTP viejo: pide reautenticar y no da de alta nada
        r = await ca.post("/auth/mfa/enrolar", headers=_cab_owner("owner", escenario["a"], "aal2", totp_hace=3600))
        assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "reautenticacion_requerida")
        assert ("POST", "/auth/v1/factors") not in _metodos(sb_a)

        # aal2 con un código TOTP reciente (pasó por el primer factor): se acepta el segundo
        r = await ca.post("/auth/mfa/enrolar", headers=_cab_owner("owner", escenario["a"], "aal2", totp_hace=10))
        assert r.status_code == 200, r.text
        assert r.json()["factor_id"] == FACTOR
        assert ("POST", "/auth/v1/factors") in _metodos(sb_a)

        # si la consulta de factores falla, aal1 se rechaza con error de dominio (no 500)
        sb_a.responder("GET", "/auth/v1/user", 500, {"msg": "x"})
        r = await ca.post("/auth/mfa/enrolar", headers=_cab_owner("owner", escenario["a"], "aal1"))
        assert r.status_code == 502


# --- aislamiento con el rol real platform_admin ---------------------------------------------------------------

# Tablas de datos de los negocios a las que `platform_admin` no tiene ningún privilegio.
TABLAS_SIN_ACCESO = (
    "bookings",
    "end_customers",
    "services",
    "professionals",
    "tenant_user_permissions",
    "canales_cliente",
    "booking_packs",
    "notification_outbox",
)


async def test_con_el_rol_real_platform_admin_lee_y_modifica_solo_lo_suyo_y_no_toca_los_datos_de_los_negocios(
    conectar_como, escenario, db_superuser
):
    conn = await conectar_como("platform_admin")
    assert await conn.fetchval("select current_setting('is_superuser')") == "off"
    assert await conn.fetchval("select rolbypassrls from pg_roles where rolname = current_user") is False

    # lo que sí lee: la ficha de cada negocio y su staff (opera sobre todos, sin contexto de negocio)
    visibles = {f["id"] for f in await conn.fetch("select id from public.tenants")}
    assert {escenario["a"], escenario["b"]} <= visibles
    staff = await conn.fetch(
        "select tenant_id from public.tenant_users where tenant_id = any($1::uuid[])", [escenario["a"], escenario["b"]]
    )
    assert {f["tenant_id"] for f in staff} == {escenario["a"], escenario["b"]}

    # lo que no puede leer ni escribir: los datos de los negocios, sin excepción
    for tabla in TABLAS_SIN_ACCESO:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetch(f"select 1 from public.{tabla} limit 1")  # noqa: S608 - nombres fijos de este test
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.execute("delete from public.tenant_users where tenant_id = $1", escenario["a"])
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.execute("update public.audit_log set action = 'x'")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await conn.execute("delete from public.audit_log")

    # operar sobre el negocio A no se filtra al B: se modifica solo A y B queda igual
    nombre_b = await db_superuser.fetchval("select name from public.tenants where id = $1", escenario["b"])
    tx = conn.transaction()
    await tx.start()
    try:
        assert await conn.execute("update public.tenants set name = 'Renombrado' where id = $1", escenario["a"]) == (
            "UPDATE 1"
        )
        assert await conn.fetchval("select name from public.tenants where id = $1", escenario["b"]) == nombre_b
    finally:
        await tx.rollback()
    assert await db_superuser.fetchval("select name from public.tenants where id = $1", escenario["a"]) == "A"
    assert await db_superuser.fetchval("select name from public.tenants where id = $1", escenario["b"]) == nombre_b
