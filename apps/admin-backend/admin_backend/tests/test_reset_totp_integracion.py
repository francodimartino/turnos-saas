"""Reset del TOTP del owner contra Postgres real, con el rol `platform_admin` (no superusuario) y dos negocios.

La Auth Admin API se simula (los factores viven en Supabase Auth, no en tablas del producto); lo demás es real: la
búsqueda del owner con las policies del rol y la auditoría con `write_audit_log`.
"""

import asyncio
import json
import secrets
import uuid
from contextlib import asynccontextmanager

import pytest
from platform_auth import ErrorFactoresMfa
from platform_tenancy import tenant_tx

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from admin_backend.tests.soporte import app_de_prueba, bearer, http  # noqa: E402

ACCIONES = ("owner_totp_reset_requested", "owner_totp_reset", "owner_totp_reset_failed")
MOTIVO = "Llame al telefono registrado en el alta"


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class _PoolDeConexiones:
    """Pool mínimo con varias conexiones reales: cada transacción toma una libre (para probar pedidos a la vez)."""

    def __init__(self, *conexiones):
        self._libres: asyncio.Queue = asyncio.Queue()
        for c in conexiones:
            self._libres.put_nowait(c)

    @asynccontextmanager
    async def acquire(self):
        conn = await self._libres.get()
        try:
            yield conn
        finally:
            self._libres.put_nowait(conn)


class AuthConFactores:
    """Factores TOTP por cuenta: lo que `SupabaseAuthAdmin` leería y borraría de Supabase Auth."""

    def __init__(self, factores):
        self.factores = {cuenta: list(ids) for cuenta, ids in factores.items()}
        self.falla = False
        self.invitados: list[str] = []

    async def invitar(self, email, nombre=None):
        return uuid.uuid4()

    async def listar_factores_totp(self, auth_user_id):
        if self.falla:
            raise ErrorFactoresMfa("simulado")
        await asyncio.sleep(0)
        return list(self.factores.get(auth_user_id, []))

    async def eliminar_factor(self, auth_user_id, factor_id):
        if self.falla:
            raise ErrorFactoresMfa("simulado")
        await asyncio.sleep(0)
        if factor_id in self.factores.get(auth_user_id, []):
            self.factores[auth_user_id].remove(factor_id)
            return True
        return False


@pytest.fixture
async def escenario(db_superuser):
    """Un admin real; negocios A y B con owner vinculado (más un no-owner en A) y C con un owner sin cuenta."""
    sufijo = uuid.uuid4().hex[:8]
    admin = uuid.uuid4()
    datos = {"admin": admin}
    cuentas = [admin]
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", admin, f"{admin.hex[:12]}@prueba.invalid"
    )
    await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", admin)
    for k in ("a", "b", "c"):
        tenant = uuid.uuid4()
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)",
            tenant,
            f"Negocio {k}",
            f"it-totp-{k}-{sufijo}",
        )
        owner_id = uuid.uuid4()
        cuenta = None
        if k != "c":
            cuenta = uuid.uuid4()
            cuentas.append(cuenta)
            await db_superuser.execute(
                "insert into auth.users (id, email) values ($1, $2)", cuenta, f"{cuenta.hex[:12]}@prueba.invalid"
            )
        await db_superuser.execute(
            "insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner) values ($1, $2, $3, true)",
            owner_id,
            tenant,
            cuenta,
        )
        datos[k] = {
            "tenant": tenant,
            "owner": owner_id,
            "cuenta": cuenta,
            "factores": [str(uuid.uuid4()), str(uuid.uuid4())],
        }
    cuenta_staff = uuid.uuid4()
    cuentas.append(cuenta_staff)
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", cuenta_staff, f"{cuenta_staff.hex[:12]}@prueba.invalid"
    )
    staff = uuid.uuid4()
    await db_superuser.execute(
        "insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner) values ($1, $2, $3, false)",
        staff,
        datos["a"]["tenant"],
        cuenta_staff,
    )
    datos["staff_a"] = {"id": staff, "cuenta": cuenta_staff, "factores": [str(uuid.uuid4())]}
    try:
        yield datos
    finally:
        ids = [datos[k]["tenant"] for k in ("a", "b", "c")]
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            for tabla in ("audit_log", "tenant_users"):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", ids)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", ids)
            await db_superuser.execute("delete from public.platform_admins where auth_user_id = $1", admin)
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", cuentas)


@pytest.fixture
async def auth(escenario):
    return AuthConFactores(
        {
            escenario["a"]["cuenta"]: escenario["a"]["factores"],
            escenario["b"]["cuenta"]: escenario["b"]["factores"],
            escenario["staff_a"]["cuenta"]: escenario["staff_a"]["factores"],
        }
    )


@pytest.fixture
async def app(conectar_como, auth):
    admin = await conectar_como("platform_admin")
    app, _, _ = app_de_prueba(pool=_PoolDeUnaConexion(admin), auth_admin=auth)
    return app


def _ruta(tenant):
    return f"/tenants/{tenant}/owner/reset-totp"


async def _audits(db, tenant):
    return await db.fetch(
        "select action, actor_type, actor_id, entity_id, metadata::text as m from public.audit_log "
        "where tenant_id = $1 and action = any($2::text[]) order by created_at, id",
        tenant,
        list(ACCIONES),
    )


async def _abrir_sesiones(db, cuenta, cantidad):
    """Sesiones de Supabase Auth con su refresh token; devuelve los ids de sesión."""
    ids = []
    for _ in range(cantidad):
        sesion = uuid.uuid4()
        await db.execute("insert into auth.sessions (id, user_id) values ($1, $2)", sesion, cuenta)
        await db.execute(
            "insert into auth.refresh_tokens (token, user_id, session_id, revoked) values ($1, $2, $3, false)",
            secrets.token_urlsafe(16),
            str(cuenta),
            sesion,
        )
        ids.append(sesion)
    return ids


async def _sesiones_de(db, cuenta):
    return await db.fetchval("select count(*) from auth.sessions where user_id = $1", cuenta)


async def _refrescos_de(db, cuenta):
    return await db.fetchval("select count(*) from auth.refresh_tokens where user_id = $1", str(cuenta))


async def test_cierra_solo_las_sesiones_del_owner_indicado_y_no_las_de_otros_usuarios_ni_negocios(
    app, escenario, db_superuser
):
    a, b, staff = escenario["a"], escenario["b"], escenario["staff_a"]
    await _abrir_sesiones(db_superuser, a["cuenta"], 3)
    await _abrir_sesiones(db_superuser, staff["cuenta"], 2)
    await _abrir_sesiones(db_superuser, b["cuenta"], 2)
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 200, r.text
    assert r.json()["sesiones_cerradas"] == 3
    assert (await _sesiones_de(db_superuser, a["cuenta"]), await _refrescos_de(db_superuser, a["cuenta"])) == (0, 0)
    assert await _sesiones_de(db_superuser, staff["cuenta"]) == 2  # otro usuario del mismo negocio
    assert await _sesiones_de(db_superuser, b["cuenta"]) == 2  # otro negocio
    assert await _refrescos_de(db_superuser, b["cuenta"]) == 2
    filas = await _audits(db_superuser, a["tenant"])
    meta = json.loads(filas[1]["m"])
    assert meta["sesiones_cerradas"] == 3
    assert "token" not in filas[1]["m"]


async def test_repetir_el_reset_con_sesiones_nuevas_cierra_solo_las_nuevas(app, escenario, db_superuser):
    a = escenario["a"]
    cab = bearer(user_id=escenario["admin"])
    await _abrir_sesiones(db_superuser, a["cuenta"], 1)
    async with http(app) as c:
        primera = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=cab)
        segunda = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=cab)
    assert (primera.json()["sesiones_cerradas"], segunda.json()["sesiones_cerradas"]) == (1, 0)


async def test_si_la_auth_api_falla_las_sesiones_ya_quedaron_cerradas_y_el_factor_sigue(
    app, escenario, auth, db_superuser
):
    a = escenario["a"]
    await _abrir_sesiones(db_superuser, a["cuenta"], 2)
    auth.falla = True
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 502
    assert await _sesiones_de(db_superuser, a["cuenta"]) == 0 and auth.factores[a["cuenta"]] == a["factores"]
    assert json.loads((await _audits(db_superuser, a["tenant"]))[-1]["m"])["sesiones_cerradas"] == 2


async def test_resetea_el_owner_de_a_y_audita_con_actor_negocio_usuario_y_motivo(app, escenario, auth, db_superuser):
    a, b = escenario["a"], escenario["b"]
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "tenant_id": str(a["tenant"]),
        "usuario_id": str(a["owner"]),
        "factores_eliminados": 2,
        "sesiones_cerradas": 0,
        "otros_negocios": 0,
    }
    assert auth.factores[a["cuenta"]] == []
    assert auth.factores[b["cuenta"]] == b["factores"]  # el owner de B no se toca

    filas = await _audits(db_superuser, a["tenant"])
    assert [f["action"] for f in filas] == ["owner_totp_reset_requested", "owner_totp_reset"]
    for f in filas:
        assert (f["actor_type"], f["actor_id"], f["entity_id"]) == ("platform_admin", escenario["admin"], a["owner"])
        meta = json.loads(f["m"])
        assert meta["motivo"] == MOTIVO and meta["usuario_id"] == str(a["owner"])
    assert json.loads(filas[1]["m"])["factores_eliminados"] == 2
    texto = " ".join(f["m"] for f in filas)
    assert not any(fid in texto for fid in a["factores"])
    assert await _audits(db_superuser, b["tenant"]) == []


async def test_aislamiento_el_owner_de_b_no_se_puede_resetear_por_la_ruta_de_a(app, escenario, auth, db_superuser):
    a, b = escenario["a"], escenario["b"]
    async with http(app) as c:
        r = await c.post(
            _ruta(a["tenant"]),
            json={"motivo": MOTIVO, "usuario_id": str(b["owner"])},
            headers=bearer(user_id=escenario["admin"]),
        )
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "usuario_no_es_owner"
    assert auth.factores[b["cuenta"]] == b["factores"] and auth.factores[a["cuenta"]] == a["factores"]
    assert await _audits(db_superuser, a["tenant"]) == [] and await _audits(db_superuser, b["tenant"]) == []


async def test_un_usuario_que_no_es_owner_no_se_resetea(app, escenario, auth, db_superuser):
    a, staff = escenario["a"], escenario["staff_a"]
    async with http(app) as c:
        r = await c.post(
            _ruta(a["tenant"]),
            json={"motivo": MOTIVO, "usuario_id": str(staff["id"])},
            headers=bearer(user_id=escenario["admin"]),
        )
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "usuario_no_es_owner"
    assert auth.factores[staff["cuenta"]] == staff["factores"]
    assert await _audits(db_superuser, a["tenant"]) == []


async def test_el_staff_de_un_negocio_no_ve_el_audit_del_reset(app, escenario, conectar_como):
    a = escenario["a"]
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 200
    dashboard = await conectar_como("dashboard_service")
    async with tenant_tx(_PoolDeUnaConexion(dashboard), a["tenant"], escenario["staff_a"]["id"]) as conn:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.fetchval("select count(*) from public.audit_log")


async def test_motivo_invalido_negocio_inexistente_y_owner_sin_cuenta_no_tocan_nada(app, escenario, auth, db_superuser):
    a, c_ = escenario["a"], escenario["c"]
    cab = bearer(user_id=escenario["admin"])
    async with http(app) as c:
        sin_motivo = await c.post(_ruta(a["tenant"]), json={"motivo": "  "}, headers=cab)
        inexistente = await c.post(_ruta(uuid.uuid4()), json={"motivo": MOTIVO}, headers=cab)
        sin_cuenta = await c.post(_ruta(c_["tenant"]), json={"motivo": MOTIVO}, headers=cab)
    assert (sin_motivo.status_code, sin_motivo.json()["detail"]["codigo"]) == (422, "motivo_invalido")
    assert (inexistente.status_code, inexistente.json()["detail"]["codigo"]) == (404, "tenant_no_encontrado")
    assert (sin_cuenta.status_code, sin_cuenta.json()["detail"]["codigo"]) == (409, "owner_sin_cuenta")
    assert auth.factores[a["cuenta"]] == a["factores"]
    assert await _audits(db_superuser, a["tenant"]) == [] and await _audits(db_superuser, c_["tenant"]) == []


async def test_sin_aal2_o_sin_ser_admin_es_403_y_no_borra(app, escenario, auth, db_superuser):
    a = escenario["a"]
    async with http(app) as c:
        aal1 = await c.post(
            _ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"], aal="aal1")
        )
        no_admin = await c.post(
            _ruta(a["tenant"]),
            json={"motivo": MOTIVO},
            headers=bearer(user_id=a["cuenta"], tenant_id=a["tenant"], is_owner=True, is_platform_admin=False),
        )
    assert aal1.status_code == 403 and no_admin.status_code == 403
    assert auth.factores[a["cuenta"]] == a["factores"]
    assert await _audits(db_superuser, a["tenant"]) == []


async def test_repetirlo_es_idempotente(app, escenario, auth):
    a = escenario["a"]
    cab = bearer(user_id=escenario["admin"])
    async with http(app) as c:
        primera = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=cab)
        segunda = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=cab)
    assert primera.json()["factores_eliminados"] == 2
    assert segunda.status_code == 200 and segunda.json()["factores_eliminados"] == 0


async def test_si_la_auth_api_falla_responde_502_de_dominio_y_deja_el_fallo_auditado(
    app, escenario, auth, db_superuser
):
    a = escenario["a"]
    auth.falla = True
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    filas = await _audits(db_superuser, a["tenant"])
    assert [f["action"] for f in filas] == ["owner_totp_reset_requested", "owner_totp_reset_failed"]
    assert auth.factores[a["cuenta"]] == a["factores"]


async def test_una_sesion_abierta_mientras_se_borran_los_factores_no_sobrevive_al_reset(
    app, escenario, auth, db_superuser
):
    a = escenario["a"]
    await _abrir_sesiones(db_superuser, a["cuenta"], 1)
    original = auth.eliminar_factor

    async def eliminar_con_login_en_la_ventana(auth_user_id, factor_id):
        # Un login con el factor viejo que se completa después del primer cierre y antes de que termine el borrado.
        if await _sesiones_de(db_superuser, a["cuenta"]) == 0:
            await _abrir_sesiones(db_superuser, a["cuenta"], 1)
        return await original(auth_user_id, factor_id)

    auth.eliminar_factor = eliminar_con_login_en_la_ventana
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 200, r.text
    assert r.json()["sesiones_cerradas"] == 2  # la previa y la de la ventana
    assert (await _sesiones_de(db_superuser, a["cuenta"]), await _refrescos_de(db_superuser, a["cuenta"])) == (0, 0)
    assert auth.factores[a["cuenta"]] == []


async def test_una_excepcion_inesperada_de_la_auth_api_responde_502_y_no_500(app, escenario, auth, db_superuser):
    a = escenario["a"]

    async def listar_roto(auth_user_id):
        raise TimeoutError("la Auth Admin API no contesta")

    auth.listar_factores_totp = listar_roto
    async with http(app) as c:
        r = await c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=bearer(user_id=escenario["admin"]))
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    filas = await _audits(db_superuser, a["tenant"])
    assert [f["action"] for f in filas] == ["owner_totp_reset_requested", "owner_totp_reset_failed"]


# El 401 del refresh con el token viejo no se prueba acá: estos tests usan la base real pero la Auth Admin API
# simulada, y el CI no expone el servicio GoTrue al proceso de pytest. Lo que sí queda probado es la causa: no
# quedan filas en `auth.sessions` ni en `auth.refresh_tokens`, que es lo que GoTrue consulta para refrescar.


async def test_dos_resets_a_la_vez_del_mismo_owner_no_fallan_y_cierran_cada_sesion_una_sola_vez(
    escenario, auth, conectar_como, db_superuser
):
    a = escenario["a"]
    await _abrir_sesiones(db_superuser, a["cuenta"], 3)
    pool = _PoolDeConexiones(await conectar_como("platform_admin"), await conectar_como("platform_admin"))
    app, _, _ = app_de_prueba(pool=pool, auth_admin=auth)
    cab = bearer(user_id=escenario["admin"])
    async with http(app) as c:
        r1, r2 = await asyncio.gather(
            c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=cab),
            c.post(_ruta(a["tenant"]), json={"motivo": MOTIVO}, headers=cab),
        )
    assert (r1.status_code, r2.status_code) == (200, 200), (r1.text, r2.text)
    assert r1.json()["sesiones_cerradas"] + r2.json()["sesiones_cerradas"] == 3  # ninguna se cuenta dos veces
    assert r1.json()["factores_eliminados"] + r2.json()["factores_eliminados"] == 2
    assert auth.factores[a["cuenta"]] == []
    assert await _sesiones_de(db_superuser, a["cuenta"]) == 0
    acciones = [f["action"] for f in await _audits(db_superuser, a["tenant"])]
    assert acciones.count("owner_totp_reset") == 2 and "owner_totp_reset_failed" not in acciones
