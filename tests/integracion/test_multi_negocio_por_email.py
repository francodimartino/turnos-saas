"""Lo que hace el panel de administración sobre un negocio de una cuenta compartida, contra Postgres real y con los
roles reales: suspender A, dar de baja y purgar A, y resetear el TOTP. En cada caso se comprueba qué le pasa a la
misma persona en B. Corren las apps del panel y del admin y la cascada de purga (rol `purge_job`); Supabase Auth, la
Auth Admin API, Google y Storage van simulados. Escenario: `dashboard_backend/tests/soporte_multi_negocio.py`.

El resto del ciclo (invitar, aceptar, desactivar) está en
`dashboard_backend/tests/test_multi_negocio_integracion.py`.
"""

import json
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from admin_backend.tests.soporte import app_de_prueba as app_admin_de_prueba
from admin_backend.tests.soporte import bearer as bearer_admin
from admin_backend.tests.soporte import http as http_admin
from dashboard_backend.tests.soporte_multi_negocio import (
    TURNOS,
    Panel,
    PoolDeUnaConexion,
    audit_log_de,
    cadena_rota,
    codigo,
    foto_del_negocio,
    negocios_de_prueba,
)
from platform_admin import purgar_tenant
from platform_admin.tests.test_purga_integracion import AuthFalso, LogosFalso, clave_hmac  # noqa: F401
from platform_calendar import TextoNeutro

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")

NO_DISPONIBLE = (403, "negocio_no_disponible")
MOTIVO = "Llamo desde la Barberia Reservada: perdio el telefono"


@pytest.fixture
async def escenario(db_superuser):
    async with negocios_de_prueba(db_superuser) as datos:
        admin = uuid.uuid4()
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", admin, f"{admin.hex[:12]}@prueba.invalid"
        )
        await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", admin)
        datos["cuenta"]["admin"] = admin  # la borra la limpieza del escenario
        yield datos


@pytest.fixture
async def panel(conectar_como, db_superuser, escenario):
    return Panel(db_superuser, await conectar_como("dashboard_service"), escenario)


class FactoresEnLaBase:
    """La Auth Admin API de factores, sobre `auth.mfa_factors`: así el Auth Hook ve lo que el reset borró."""

    def __init__(self, db):
        self.db = db

    async def listar_factores_totp(self, auth_user_id):
        filas = await self.db.fetch("select id from auth.mfa_factors where user_id = $1", auth_user_id)
        return [str(f["id"]) for f in filas]

    async def eliminar_factor(self, auth_user_id, factor_id):
        borrado = await self.db.fetchval(
            "delete from auth.mfa_factors where user_id = $1 and id = $2 returning id",
            auth_user_id,
            uuid.UUID(factor_id),
        )
        return borrado is not None


@pytest.fixture
async def admin(conectar_como, db_superuser, escenario):
    """`pedir(ruta, cuerpo)`: un POST del administrador de la plataforma, con su rol real."""
    conexion = await conectar_como("platform_admin")
    app, _, _ = app_admin_de_prueba(pool=PoolDeUnaConexion(conexion), auth_admin=FactoresEnLaBase(db_superuser))

    async def pedir(ruta, cuerpo=None):
        async with http_admin(app) as c:
            return await c.post(ruta, json=cuerpo, headers=bearer_admin(user_id=escenario["cuenta"]["admin"]))

    return pedir


async def _turnos(panel, quien, negocio=None) -> list[str]:
    r = await panel.pedir("GET", TURNOS, quien, negocio)
    assert r.status_code == 200, r.text
    return [t["id"] for t in r.json()["turnos"]]


async def _sigue_trabajando_en_b(panel, escenario) -> None:
    propio = [str(escenario["datos"]["b"]["turno"])]
    assert await panel.negocios_de("ella") == [str(escenario["b"])]
    assert await _turnos(panel, "ella", "b") == propio
    assert await _turnos(panel, "ella") == propio  # le queda un solo negocio: no hace falta declararlo
    r = await panel.pedir("GET", "/staff", "ella", "b")
    assert r.status_code == 200, r.text


async def test_suspender_a_le_corta_a_ella_solo_a_y_levantar_la_suspension_lo_devuelve(
    panel, admin, escenario, db_superuser
):
    antes_b = await foto_del_negocio(db_superuser, escenario, "b")
    audit_b = await audit_log_de(db_superuser, escenario["b"])
    assert await _turnos(panel, "ella", "a") == [str(escenario["datos"]["a"]["turno"])]

    r = await admin(f"/tenants/{escenario['a']}/suspender")
    assert r.status_code == 204, r.text

    assert codigo(await panel.pedir("GET", TURNOS, "ella", "a")) == NO_DISPONIBLE
    # La dueña de A no tiene otro negocio: sus claims ya no la dejan entrar al panel.
    assert codigo(await panel.pedir("GET", TURNOS, "owner_a", "a")) == (401, "no_autenticado")
    await _sigue_trabajando_en_b(panel, escenario)
    assert await foto_del_negocio(db_superuser, escenario, "b") == antes_b
    assert await audit_log_de(db_superuser, escenario["b"]) == audit_b

    r = await admin(f"/tenants/{escenario['a']}/levantar-suspension")
    assert r.status_code == 204, r.text
    assert await _turnos(panel, "ella", "a") == [str(escenario["datos"]["a"]["turno"])]
    assert await panel.negocios_de("ella") == sorted([str(escenario["a"]), str(escenario["b"])])


async def _conectar_calendar(panel, escenario, letra: str) -> None:
    profesional = escenario["datos"][letra]["profesional"]
    r = await panel.pedir("POST", f"/profesionales/{profesional}/calendar/conexion", "ella", letra)
    assert r.status_code == 200, r.text
    state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
    r = await panel.pedir("POST", "/calendar/callback", "ella", letra, json={"code": "codigo", "state": state})
    assert r.status_code == 200, r.text


async def _secrets_de(db, tenant) -> list[str]:
    filas = await db.fetch(
        "select s.decrypted_secret from public.tenant_integrations i join vault.decrypted_secrets s "
        "on s.id = i.secret_id where i.tenant_id = $1",
        tenant,
    )
    return [f["decrypted_secret"] for f in filas]


async def test_dar_de_baja_y_purgar_a_conserva_la_cuenta_y_todo_lo_de_b(
    panel,
    admin,
    escenario,
    db_superuser,
    conectar_como,
    clave_hmac,  # noqa: F811
):
    a, b, cuentas = escenario["a"], escenario["b"], escenario["cuenta"]
    await _conectar_calendar(panel, escenario, "a")
    await _conectar_calendar(panel, escenario, "b")
    antes_b = await foto_del_negocio(db_superuser, escenario, "b")
    audit_b = await audit_log_de(db_superuser, b)
    secrets_b = await _secrets_de(db_superuser, b)
    assert len(secrets_b) == 1 and len(antes_b["integraciones"]) == 1

    r = await admin(f"/tenants/{a}/dar-de-baja")
    assert r.status_code == 204, r.text
    assert codigo(await panel.pedir("GET", TURNOS, "ella", "a")) == NO_DISPONIBLE
    await _sigue_trabajando_en_b(panel, escenario)

    # Pasó el período de gracia. Se purga solo A: la corrida del cron se llevaría negocios de otros tests.
    await db_superuser.execute(
        "update public.tenants set deactivated_at = now() - interval '100 days' where id = $1", a
    )
    auth = AuthFalso(db_superuser)
    await purgar_tenant(
        PoolDeUnaConexion(await conectar_como("purge_job")),
        a,
        auth,
        panel.google.servicio,
        texto_neutro=TextoNeutro("Evento anonimizado", "Sin datos del cliente."),
        borrar_logo=LogosFalso(),
    )

    assert await db_superuser.fetchval("select status::text from public.tenants where id = $1", a) == "purged"
    # A conserva su historial de turnos, sin los datos de sus clientes ni sus credenciales.
    assert await db_superuser.fetchval(
        "select bool_and(deleted_at is not null) from public.end_customers where tenant_id = $1", a
    )
    assert await _secrets_de(db_superuser, a) == []
    # Se borran las cuentas que eran solo de A; la de ella sigue, con su factor.
    assert set(auth.pedidos) == {cuentas["owner_a"], cuentas["staff_a"]}
    assert await db_superuser.fetchval("select count(*) from auth.users where id = $1", cuentas["ella"]) == 1
    assert await db_superuser.fetchval("select count(*) from auth.mfa_factors where user_id = $1", cuentas["ella"]) == 1

    assert await foto_del_negocio(db_superuser, escenario, "b") == antes_b
    assert await audit_log_de(db_superuser, b) == audit_b
    assert await cadena_rota(db_superuser, b) is None
    assert await _secrets_de(db_superuser, b) == secrets_b
    assert panel.google.revocaciones == []

    await _sigue_trabajando_en_b(panel, escenario)
    purgado = await panel.pedir("GET", TURNOS, "ella", "a")
    inexistente = await panel.pedir("GET", TURNOS, "ella", uuid.uuid4())
    assert codigo(purgado) == NO_DISPONIBLE and purgado.json() == inexistente.json()


async def test_el_reset_de_totp_de_la_cuenta_compartida_vale_en_los_dos_y_cada_uno_audita_lo_suyo(
    panel, admin, escenario, db_superuser
):
    a, b, fila, ella = escenario["a"], escenario["b"], escenario["fila"], escenario["cuenta"]["ella"]
    factor_owner_a = uuid.uuid4()
    await db_superuser.execute(
        "insert into auth.mfa_factors (id, user_id, factor_type, status, created_at, updated_at) "
        "values ($1, $2, 'totp', 'verified', now(), now())",
        factor_owner_a,
        escenario["cuenta"]["owner_a"],
    )
    antes_a, antes_b = await audit_log_de(db_superuser, a), await audit_log_de(db_superuser, b)

    # Desde A no se puede pedir: ahí no es owner.
    r = await admin(f"/tenants/{a}/owner/reset-totp", {"motivo": MOTIVO, "usuario_id": str(fila["ella_a"])})
    assert codigo(r) == (409, "usuario_no_es_owner")

    r = await admin(f"/tenants/{b}/owner/reset-totp", {"motivo": MOTIVO})
    assert r.status_code == 200, r.text
    assert (r.json()["usuario_id"], r.json()["factores_eliminados"], r.json()["otros_negocios"]) == (
        str(fila["ella_b"]),
        1,
        1,
    )
    assert await db_superuser.fetchval("select count(*) from auth.mfa_factors where user_id = $1", ella) == 0
    assert await db_superuser.fetchval("select count(*) from auth.mfa_factors where id = $1", factor_owner_a) == 1

    nuevas_b = (await audit_log_de(db_superuser, b))[len(antes_b) :]
    assert [f["action"] for f in nuevas_b] == ["owner_totp_reset_requested", "owner_totp_reset"]
    [en_a] = (await audit_log_de(db_superuser, a))[len(antes_a) :]
    assert (en_a["action"], en_a["entity_id"]) == ("account_totp_reset", fila["ella_a"])
    assert json.loads(en_a["metadata"]) == {"usuario_id": str(fila["ella_a"]), "factores_eliminados": 1}
    texto = json.dumps(en_a, default=str)
    assert "Reservada" not in texto and str(b) not in texto and str(fila["ella_b"]) not in texto
    assert await cadena_rota(db_superuser, a) is None and await cadena_rota(db_superuser, b) is None

    # Sin factor no entra a ninguno con la sola contraseña, y al enrolar uno nuevo vuelve a los dos.
    for negocio in ("a", "b"):
        r = await panel.pedir("GET", TURNOS, "ella", negocio, aal="aal1")
        assert codigo(r) == (403, "mfa_requerida"), negocio
    await db_superuser.execute(
        "insert into auth.mfa_factors (id, user_id, factor_type, status, created_at, updated_at) "
        "values ($1, $2, 'totp', 'verified', now(), now())",
        uuid.uuid4(),
        ella,
    )
    for negocio in ("a", "b"):
        assert await _turnos(panel, "ella", negocio) == [str(escenario["datos"][negocio]["turno"])]
