"""Cambiar el propio email contra Postgres real con el rol `dashboard_service`: la solicitud guardada con solo el hash
del token, el aislamiento entre negocios y entre personas, el reemplazo y la confirmación con conexiones simultáneas.
Supabase Auth, la Auth Admin API y el correo van simulados; datos y emails ficticios."""

import asyncio
import hashlib
import json
import secrets
import uuid
from contextlib import asynccontextmanager

import pytest

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

from dashboard_backend.tests.soporte import (  # noqa: E402
    ORIGEN,
    SupabaseSimulado,
    config_prueba,
    http,
    sesion_json,
    token,
)
from dashboard_backend.tests.soporte_cuenta_email import app_cuenta_email  # noqa: E402

SOLICITAR = "/cuenta/email"
CONFIRMAR = "/cuenta/email/confirmar"
CLAVE_ACTUAL = "Aa1!" + secrets.token_urlsafe(14)


class _PoolDeVarias:
    """Reparte conexiones reales entre pedidos simultáneos: cada `acquire` toma una libre y espera si no hay."""

    def __init__(self, conexiones):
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


async def _borrar(conn, sql, *args):
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


@pytest.fixture
async def escenario(db_superuser):
    """Negocio A con dos personas (ana y beto) y negocio B con una (carla): ninguna es owner."""
    sufijo = uuid.uuid4().hex[:8]
    ta, tb = uuid.uuid4(), uuid.uuid4()
    for t, n in ((ta, "a"), (tb, "b")):
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-cemail-{n}-{sufijo}"
        )
    personas = {"ana": ta, "beto": ta, "carla": tb}
    auth, filas = {}, {}
    for nombre, tenant in personas.items():
        auth_id = uuid.uuid4()
        await db_superuser.execute(
            "insert into auth.users (id, email, raw_user_meta_data) values ($1, $2, $3::jsonb)",
            auth_id,
            f"{auth_id.hex[:12]}@prueba.invalid",
            json.dumps({"full_name": f"Persona {nombre}"}),
        )
        filas[nombre] = await db_superuser.fetchval(
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) "
            "values ($1, $2, false, now()) returning id",
            tenant,
            auth_id,
        )
        auth[nombre] = auth_id
    try:
        yield {"a": ta, "b": tb, "auth": auth, "fila": filas, "tenant": personas}
    finally:
        tenants = [ta, tb]
        await _borrar(
            db_superuser, "delete from public.solicitudes_cambio_email where tenant_id = any($1::uuid[])", tenants
        )
        await _borrar(db_superuser, "delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(auth.values()))


@pytest.fixture
async def panel(conectar_como, escenario):
    """App con tres conexiones reales del rol del panel y los externos simulados."""
    pool = _PoolDeVarias([await conectar_como("dashboard_service") for _ in range(3)])
    supabase = SupabaseSimulado()
    supabase.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": "actual@prueba.invalid"})
    supabase.responder("POST", "/auth/v1/token", 200, sesion_json())
    supabase.responder("POST", "/auth/v1/logout", 204)
    app, _, _, admin, correo = app_cuenta_email(supabase=supabase, pool=pool, config=config_prueba())
    return app, admin, correo


def _cabeceras(escenario, quien):
    jwt = token(user_id=escenario["auth"][quien], tenant_id=escenario["tenant"][quien], aal="aal1")
    return {"Authorization": f"Bearer {jwt}", "Origin": ORIGEN}


def _pedir(app, escenario, quien, email):
    return http(app).post(
        SOLICITAR, json={"email_nuevo": email, "contrasena_actual": CLAVE_ACTUAL}, headers=_cabeceras(escenario, quien)
    )


def _confirmar(app, escenario, quien, valor):
    return http(app).post(CONFIRMAR, json={"token": valor}, headers=_cabeceras(escenario, quien))


def _email(nombre="nuevo") -> str:
    return f"{nombre}.{uuid.uuid4().hex[:10]}@prueba.invalid"


async def _solicitudes(db, tenant):
    return await db.fetch(
        "select * from public.solicitudes_cambio_email where tenant_id = $1 order by created_at", tenant
    )


async def test_el_pedido_guarda_solo_el_hash_y_confirmar_cambia_el_email_una_sola_vez(escenario, panel, db_superuser):
    app, admin, correo = panel
    nuevo = _email()
    r = await _pedir(app, escenario, "ana", nuevo)
    assert r.status_code == 202, r.text
    valor = correo.token_enviado_a(nuevo)
    [fila] = await _solicitudes(db_superuser, escenario["a"])
    assert fila["tenant_user_id"] == escenario["fila"]["ana"] and fila["email_nuevo"] == nuevo
    assert fila["token_hash"] == hashlib.sha256(valor.encode()).hexdigest() and valor not in str(dict(fila))
    assert fila["usada_at"] is None and admin.cambios == []

    r = await _confirmar(app, escenario, "ana", valor)
    assert r.status_code == 200, r.text
    assert admin.cambios == [(escenario["auth"]["ana"], nuevo)]
    [fila] = await _solicitudes(db_superuser, escenario["a"])
    assert fila["usada_at"] is not None
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where tenant_id = $1 and action = 'auth_email_changed'",
            escenario["a"],
        )
        == 1
    )
    r = await _confirmar(app, escenario, "ana", valor)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_usada"
    assert len(admin.cambios) == 1


async def test_el_token_de_otra_persona_o_de_otro_negocio_no_confirma_nada(escenario, panel, db_superuser):
    app, admin, correo = panel
    nuevo = _email()
    assert (await _pedir(app, escenario, "ana", nuevo)).status_code == 202
    valor = correo.token_enviado_a(nuevo)
    for quien in ("beto", "carla"):  # otra persona del mismo negocio y una de otro negocio
        r = await _confirmar(app, escenario, quien, valor)
        assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida"
    assert admin.cambios == []
    [fila] = await _solicitudes(db_superuser, escenario["a"])
    assert fila["usada_at"] is None
    assert (await _confirmar(app, escenario, "ana", valor)).status_code == 200


async def test_cada_negocio_ve_solo_sus_solicitudes_con_el_rol_real(escenario, panel, db_superuser, conectar_como):
    app, _, correo = panel
    assert (await _pedir(app, escenario, "ana", _email())).status_code == 202
    assert (await _pedir(app, escenario, "carla", _email())).status_code == 202
    dashboard = await conectar_como("dashboard_service")
    for tenant, esperadas in ((escenario["a"], 1), (escenario["b"], 1)):
        async with dashboard.transaction():
            await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(tenant))
            filas = await dashboard.fetch("select tenant_id from public.solicitudes_cambio_email")
        assert len(filas) == esperadas and {f["tenant_id"] for f in filas} == {tenant}
    async with dashboard.transaction():
        assert await dashboard.fetch("select 1 from public.solicitudes_cambio_email") == []  # sin contexto, nada


async def test_pedir_de_nuevo_reemplaza_la_solicitud_y_la_anterior_deja_de_valer(escenario, panel, db_superuser):
    app, admin, correo = panel
    primero, segundo = _email("primero"), _email("segundo")
    assert (await _pedir(app, escenario, "ana", primero)).status_code == 202
    viejo = correo.token_enviado_a(primero)
    assert (await _pedir(app, escenario, "ana", segundo)).status_code == 202
    assert [f["email_nuevo"] for f in await _solicitudes(db_superuser, escenario["a"])] == [segundo]
    r = await _confirmar(app, escenario, "ana", viejo)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida"
    assert admin.cambios == []


async def test_dos_pedidos_simultaneos_de_la_misma_persona_dejan_una_sola_solicitud(escenario, panel, db_superuser):
    app, _, correo = panel
    a, b = _email("uno"), _email("dos")
    r1, r2 = await asyncio.gather(_pedir(app, escenario, "ana", a), _pedir(app, escenario, "ana", b))
    assert r1.status_code == 202 and r2.status_code == 202, (r1.text, r2.text)
    filas = await _solicitudes(db_superuser, escenario["a"])
    assert len(filas) == 1 and filas[0]["email_nuevo"] in (a, b)


async def test_dos_confirmaciones_simultaneas_cambian_una_sola_vez(escenario, panel, db_superuser):
    app, admin, correo = panel
    nuevo = _email()
    assert (await _pedir(app, escenario, "ana", nuevo)).status_code == 202
    valor = correo.token_enviado_a(nuevo)
    r1, r2 = await asyncio.gather(_confirmar(app, escenario, "ana", valor), _confirmar(app, escenario, "ana", valor))
    assert sorted([r1.status_code, r2.status_code]) == [200, 400], (r1.text, r2.text)
    assert len(correo.a("actual@prueba.invalid")) == 1


async def test_una_solicitud_vencida_da_error_de_dominio_y_no_cambia_nada(escenario, panel, db_superuser):
    app, admin, correo = panel
    nuevo = _email()
    assert (await _pedir(app, escenario, "ana", nuevo)).status_code == 202
    valor = correo.token_enviado_a(nuevo)
    await db_superuser.execute("set session_replication_role = replica")
    try:
        await db_superuser.execute(
            "update public.solicitudes_cambio_email set created_at = now() - interval '2 hours', "
            "expira_at = now() - interval '1 hour' where tenant_id = $1",
            escenario["a"],
        )
    finally:
        await db_superuser.execute("set session_replication_role = origin")
    r = await _confirmar(app, escenario, "ana", valor)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_vencida"
    assert admin.cambios == []
    # y una solicitud nueva reemplaza a la vencida sin chocar con el índice de una vigente por persona
    assert (await _pedir(app, escenario, "ana", _email())).status_code == 202
