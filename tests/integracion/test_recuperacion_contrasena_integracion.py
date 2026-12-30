"""Recuperar la contraseña con la base real y el rol real `dashboard_service`.

Supabase Auth está simulado (la base local del CI no envía emails): lo que se prueba contra Postgres es lo propio del
backend, es decir la fila de auditoría (sin datos personales) y que el nombre del negocio, leído bajo RLS, no sirva de
contraseña. Datos y correos inventados.
"""

import json
import uuid
from contextlib import asynccontextmanager

import pytest
from dashboard_backend.tests.soporte import ORIGEN, SupabaseSimulado, app_de_prueba, http, sesion_json, token

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

NOMBRE_DEL_NEGOCIO = "Peluqueria Girasoles"


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


@pytest.fixture
async def cuenta(db_superuser):
    """El owner de un negocio propio de este test; se borra todo al terminar."""
    negocio, usuario = uuid.uuid4(), uuid.uuid4()
    email = f"{usuario.hex[:12]}@prueba.invalid"
    await db_superuser.execute(
        "insert into public.tenants (id, name, slug) values ($1, $2, $3)",
        negocio,
        NOMBRE_DEL_NEGOCIO,
        f"it-recupera-{usuario.hex[:8]}",
    )
    await db_superuser.execute("insert into auth.users (id, email) values ($1, $2)", usuario, email)
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) values ($1, $2, true, now())",
        negocio,
        usuario,
    )
    try:
        yield {"negocio": negocio, "usuario": usuario, "email": email}
    finally:
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = $1", negocio)
            await db_superuser.execute("delete from public.tenant_users where tenant_id = $1", negocio)
            await db_superuser.execute("delete from public.tenants where id = $1", negocio)
            await db_superuser.execute("delete from auth.users where id = $1", usuario)


async def test_recuperar_deja_la_auditoria_sin_datos_personales(conectar_como, db_superuser, cuenta):
    supabase = SupabaseSimulado()
    # Como el token real: no dice de qué negocio es, solo que la cuenta tiene alguno.
    acceso = token(user_id=cuenta["usuario"], tiene_negocio=True, is_owner=True)
    usuario = {"id": str(cuenta["usuario"]), "email": cuenta["email"], "factors": []}
    supabase.responder("POST", "/auth/v1/verify", 200, sesion_json(access=acceso))
    supabase.responder("GET", "/auth/v1/user", 200, usuario)
    supabase.responder("PUT", "/auth/v1/user", 200, usuario)
    supabase.responder("POST", "/auth/v1/logout", 204)
    app, _, _ = app_de_prueba(supabase=supabase, pool=_PoolDeUnaConexion(await conectar_como("dashboard_service")))
    nueva = "una frase larga y unica 58"

    async with http(app) as c:
        con_el_negocio = await c.post(
            "/auth/recuperar/confirmar",
            json={"token_hash": "h", "password": "peluqueriagirasoles 2026"},
            headers={"Origin": ORIGEN},
        )
        assert con_el_negocio.status_code == 422, con_el_negocio.text
        hecho = await c.post(
            "/auth/recuperar/confirmar", json={"token_hash": "h", "password": nueva}, headers={"Origin": ORIGEN}
        )

    assert hecho.status_code == 200, hecho.text
    filas = await db_superuser.fetch(
        "select * from public.audit_log where tenant_id = $1 and action = 'auth_password_recovered'", cuenta["negocio"]
    )
    assert len(filas) == 1
    volcado = json.dumps(dict(filas[0]), default=str)
    assert cuenta["email"] not in volcado and nueva not in volcado and "Girasoles" not in volcado
