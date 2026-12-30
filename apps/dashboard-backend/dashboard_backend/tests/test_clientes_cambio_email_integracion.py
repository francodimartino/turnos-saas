"""Cambio de email de una ficha desde el panel, de punta a punta contra Postgres real.

El panel (`dashboard_service`) corrige el email de una ficha y la web de reservas (`web_reservas`) y el outbox
tienen que enterarse: la sesión web de la persona del email viejo deja de valer (401), el aviso pendiente ya no
llega a ese email y el email nuevo queda sin verificar hasta que la persona entre con un código.

Cruza apps a propósito (arma la sesión web con la app real de reservas), igual que otras pruebas de integración.
Datos ficticios: emails del dominio reservado `.test`, nombres inventados.
"""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from http.cookies import SimpleCookie

import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

from web_backend import cookie_sesion  # noqa: E402
from web_backend.app import crear_app as crear_app_web  # noqa: E402
from web_backend.tests.soporte import config_prueba as config_web  # noqa: E402
from web_backend.tests.soporte import http as http_web  # noqa: E402
from web_backend.tests.soporte_acceso import EmailFalso, TurnstileFalso  # noqa: E402
from web_backend.tests.test_integracion_acceso import _canjear, _cookie, _pedir  # noqa: E402

from dashboard_backend.tests.soporte import ORIGEN, http, token  # noqa: E402
from dashboard_backend.tests.soporte_clientes import app_clientes, fabrica_de  # noqa: E402

SUFIJO_DOMINIO = "@ejemplo.test"
TABLAS_DEL_NEGOCIO = (
    "notification_outbox",
    "sesiones_web",
    "codigos_web",
    "fallos_codigo_web",
    "canales_cliente",
    "audit_log",
    "end_customers",
    "tenant_users",
)


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class _CalendarioSinUso:
    """Editar el email no toca Calendar: la fábrica existe solo para armar la app."""


async def _borrar(conn, sql, *args):
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


@pytest.fixture
async def escenario(db_superuser):
    """Un negocio activo con su dueño (para el panel) y un negocio ajeno."""
    sufijo = uuid.uuid4().hex[:8]
    tenant, ajeno, owner = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    slug = f"it-cem-{sufijo}"
    for t, nombre, s in ((tenant, "Estética Sol", slug), (ajeno, "Barbería Luna", f"it-cem-b-{sufijo}")):
        await db_superuser.execute("insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, nombre, s)
    await db_superuser.execute(
        "insert into auth.users (id, email) values ($1, $2)", owner, f"{owner.hex[:12]}@prueba.invalid"
    )
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) values ($1, $2, true, now())",
        tenant,
        owner,
    )
    try:
        yield {
            "tenant": tenant,
            "ajeno": ajeno,
            "owner": owner,
            "slug": slug,
            # Emails propios de cada prueba: los topes de pedidos de código se cuentan por email y por IP.
            "ana": f"ana.{sufijo}{SUFIJO_DOMINIO}",
            "luis": f"luis.{sufijo}{SUFIJO_DOMINIO}",
            "nuevo": f"nueva.{sufijo}{SUFIJO_DOMINIO}",
            "ip": ".".join(str(b) for b in (10, *tenant.bytes[:3])),
        }
    finally:
        tenants = [tenant, ajeno]
        for tabla in TABLAS_DEL_NEGOCIO:
            await _borrar(db_superuser, f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from auth.users where id = $1", owner)


def _headers(escenario, *, escribe=True):
    h = {
        "Cookie": "__Host-dash_acceso="
        + token(user_id=escenario["owner"], tenant_id=escenario["tenant"], is_owner=True, aal="aal2", totp_hace=0)
    }
    if escribe:
        h["Origin"] = ORIGEN
    return h


@pytest.fixture
async def panel(conectar_como, escenario):
    """La app del panel con el rol real `dashboard_service`."""
    conn = await conectar_como("dashboard_service")
    app, _, _ = app_clientes(pool=_PoolDeUnaConexion(conn), fabrica=fabrica_de(_CalendarioSinUso()))
    return app


@pytest.fixture
async def web(conectar_como, escenario):
    """La app de reservas con el rol real `web_reservas`; Turnstile y el email son dobles (no hay red)."""
    conn = await conectar_como("web_reservas")
    bitacora: list[str] = []
    return crear_app_web(
        config_web(),
        pool=_PoolDeUnaConexion(conn),
        configurar_observabilidad=False,
        turnstile=TurnstileFalso(bitacora),
        cliente_email=EmailFalso(bitacora),
    )


async def _entrar(web, escenario, email):
    """La persona entra a la web con un código a `email`: devuelve su cookie de sesión."""
    slug, ip = escenario["slug"], escenario["ip"]
    assert (await _pedir(web, slug, email=email, ip=ip)).status_code == 202
    r = await _canjear(web, slug, web.state.cliente_email.ultimo_codigo(), email=email, ip=ip)
    assert r.status_code == 200, r.text
    return _cookie(
        SimpleCookie(r.headers["set-cookie"])[cookie_sesion.nombre(escenario["tenant"])].value, escenario["tenant"]
    )


async def _ficha_de(db, escenario, email):
    return await db.fetchval(
        "select id from public.end_customers where tenant_id = $1 and lower(email) = $2", escenario["tenant"], email
    )


async def _mis_datos(web, escenario, cookie):
    return await http_web(web).get(f"/negocios/{escenario['slug']}/mis-datos", headers=cookie)


async def _patch(panel, escenario, ficha, cuerpo):
    return await http(panel).patch(f"/clientes/{ficha}", json=cuerpo, headers=_headers(escenario))


async def _detalle(panel, escenario, ficha):
    r = await http(panel).get(f"/clientes/{ficha}", headers=_headers(escenario, escribe=False))
    assert r.status_code == 200, r.text
    return r.json()


async def _encolar_aviso(db, escenario, ficha) -> uuid.UUID:
    """Un aviso pendiente del cliente, como el que deja una confirmación de turno."""
    async with db.transaction():
        await db.execute("select set_config('app.current_tenant_id', $1, true)", str(escenario["tenant"]))
        return await db.fetchval(
            "select public.enqueue_notification($1, 'telegram', 'turno_confirmado', '{\"n\": 1}'::jsonb, 0)", ficha
        )


async def _destinatarios(db, escenario, aviso) -> list[tuple[str, str]]:
    """Canal e identificador a los que llegaría el aviso hoy (la resolución que usa el servicio enviador)."""
    filas = await db.fetch(
        "select canal, identificador from public.outbox_destinatarios($1, $2)", escenario["tenant"], aviso
    )
    return sorted((f["canal"], f["identificador"]) for f in filas)


async def _canales(db, ficha) -> list[tuple[str, str, bool]]:
    filas = await db.fetch(
        "select canal, identificador, verificado_at is not null as verificado from public.canales_cliente "
        "where end_customer_id = $1 order by canal, identificador",
        ficha,
    )
    return [(f["canal"], f["identificador"], f["verificado"]) for f in filas]


async def _codigos_sin_usar(db, ficha) -> int:
    return await db.fetchval(
        "select count(*) from public.codigos_web where end_customer_id = $1 and usado_at is null", ficha
    )


async def _sesiones(db, ficha) -> int:
    return await db.fetchval("select count(*) from public.sesiones_web where end_customer_id = $1", ficha)


# --- el cambio cierra el acceso del email viejo ------------------------------------------------------------------


async def test_cambiar_el_email_cierra_la_sesion_web_y_el_aviso_deja_de_ir_al_email_viejo(
    panel, web, escenario, db_superuser
):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])
    aviso = await _encolar_aviso(db_superuser, escenario, ficha)
    # Un código pedido y sin canjear: con el cambio de email ya no sirve.
    assert (await _pedir(web, escenario["slug"], email=escenario["ana"], ip=escenario["ip"])).status_code == 202
    assert await _codigos_sin_usar(db_superuser, ficha) == 1
    assert (await _mis_datos(web, escenario, cookie)).status_code == 200
    assert await _destinatarios(db_superuser, escenario, aviso) == [("email", escenario["ana"])]
    forma_antes = set((await _detalle(panel, escenario, ficha)).keys())

    r = await _patch(panel, escenario, ficha, {"email": f" {escenario['nuevo'].upper()} "})

    assert r.status_code == 200, r.text
    # La edición devuelve la ficha sin los datos de visitas, que solo trae `GET /clientes/{id}`.
    de_visitas = {"visitas", "intervalo_dias", "ultima_visita", "proximo_turno", "para_recuperar"}
    assert set(r.json().keys()) == forma_antes - de_visitas
    assert r.json()["email"] == escenario["nuevo"]
    assert r.json()["canales"] == []
    # La web: la sesión de antes ya no existe.
    assert (await _mis_datos(web, escenario, cookie)).status_code == 401
    assert await _sesiones(db_superuser, ficha) == 0
    # El outbox: el aviso pendiente no tiene a quién llegar (el email nuevo no es un canal verificado).
    assert await _destinatarios(db_superuser, escenario, aviso) == []
    assert await _canales(db_superuser, ficha) == []
    assert await _codigos_sin_usar(db_superuser, ficha) == 0


async def test_el_email_nuevo_queda_sin_verificar_hasta_que_la_persona_entra_con_un_codigo(
    panel, web, escenario, db_superuser
):
    await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])
    aviso = await _encolar_aviso(db_superuser, escenario, ficha)
    assert (await _patch(panel, escenario, ficha, {"email": escenario["nuevo"]})).status_code == 200

    # Antes de entrar: la ficha tiene el email nuevo y ningún canal verificado.
    assert (await _detalle(panel, escenario, ficha))["canales"] == []
    assert await _destinatarios(db_superuser, escenario, aviso) == []

    # La persona entra con el email nuevo: es la misma ficha y recién ahí el canal queda verificado.
    cookie_nueva = await _entrar(web, escenario, escenario["nuevo"])
    assert (await _mis_datos(web, escenario, cookie_nueva)).status_code == 200
    assert await _ficha_de(db_superuser, escenario, escenario["nuevo"]) == ficha
    assert await _canales(db_superuser, ficha) == [("email", escenario["nuevo"], True)]
    assert await _destinatarios(db_superuser, escenario, aviso) == [("email", escenario["nuevo"])]


async def test_quitar_el_email_tambien_cierra_el_acceso(panel, web, escenario, db_superuser):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])

    r = await _patch(panel, escenario, ficha, {"email": None})

    assert r.status_code == 200, r.text
    assert r.json()["email"] is None and r.json()["canales"] == []
    assert (await _mis_datos(web, escenario, cookie)).status_code == 401
    assert await _canales(db_superuser, ficha) == []


async def test_no_cierra_nada_si_el_email_no_cambia_de_verdad(panel, web, escenario, db_superuser):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])

    # Mismo email (con otras mayúsculas y espacios), otro campo y sin enviar el email: ninguno cambia el email.
    for cuerpo in ({"email": f" {escenario['ana'].upper()} "}, {"name": "Ana P."}, {"phone": "+54 9 11 5550-0110"}):
        r = await _patch(panel, escenario, ficha, cuerpo)
        assert r.status_code == 200, r.text
        assert (await _mis_datos(web, escenario, cookie)).status_code == 200
        assert await _canales(db_superuser, ficha) == [("email", escenario["ana"], True)]


# --- errores de dominio, sin 500 y sin cerrar nada ----------------------------------------------------------------


async def test_el_email_de_otra_ficha_del_negocio_es_409_y_no_cierra_nada(panel, web, escenario, db_superuser):
    cookie_ana = await _entrar(web, escenario, escenario["ana"])
    cookie_luis = await _entrar(web, escenario, escenario["luis"])
    ana = await _ficha_de(db_superuser, escenario, escenario["ana"])
    luis = await _ficha_de(db_superuser, escenario, escenario["luis"])

    r = await _patch(panel, escenario, luis, {"email": escenario["ana"].upper()})

    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "codigo": "cliente_existente",
        "mensaje": "Ya existe un cliente con ese email",
        "cliente_id": str(ana),
    }
    for cookie in (cookie_ana, cookie_luis):
        assert (await _mis_datos(web, escenario, cookie)).status_code == 200
    assert await _canales(db_superuser, luis) == [("email", escenario["luis"], True)]
    assert await _ficha_de(db_superuser, escenario, escenario["luis"]) == luis
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where action = 'customer_updated' and tenant_id = $1",
            escenario["tenant"],
        )
        == 0
    )


@pytest.mark.parametrize(
    "email",
    [
        "",
        "   ",
        "sin-arroba",
        "a@b",
        "a b@ejemplo.test",
        "ñandú@ejemplo.test",
        "a\u0000@ejemplo.test",
        "a\n@ejemplo.test",
        "a" * (255 - len(SUFIJO_DOMINIO)) + SUFIJO_DOMINIO,
    ],
    ids=["vacio", "espacios", "sin_arroba", "sin_punto", "con_espacio", "no_ascii", "nul", "salto", "255"],
)
async def test_un_email_invalido_es_422_y_no_cierra_nada(panel, web, escenario, db_superuser, email):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])

    r = await _patch(panel, escenario, ficha, {"email": email})

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "email_invalido", r.text
    assert email.strip() == "" or email not in r.text
    assert (await _mis_datos(web, escenario, cookie)).status_code == 200
    assert await _canales(db_superuser, ficha) == [("email", escenario["ana"], True)]
    assert await _ficha_de(db_superuser, escenario, escenario["ana"]) == ficha


async def test_un_email_de_254_caracteres_es_valido_y_cierra_el_acceso(panel, web, escenario, db_superuser):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])
    largo = "a" * (254 - len(SUFIJO_DOMINIO)) + SUFIJO_DOMINIO

    r = await _patch(panel, escenario, ficha, {"email": largo})

    assert r.status_code == 200, r.text
    assert r.json()["email"] == largo
    assert (await _mis_datos(web, escenario, cookie)).status_code == 401


async def test_una_ficha_inexistente_ajena_o_anonimizada_es_404_o_409_sin_500(panel, web, escenario, db_superuser):
    ajena = await db_superuser.fetchval(
        "insert into public.end_customers (tenant_id, email) values ($1, $2) returning id",
        escenario["ajeno"],
        escenario["luis"],
    )
    await _entrar(web, escenario, escenario["ana"])
    anonimizada = await _ficha_de(db_superuser, escenario, escenario["ana"])
    r = await http(panel).post(f"/clientes/{anonimizada}/anonimizar", headers=_headers(escenario))
    assert r.status_code < 300, r.text

    assert (await _patch(panel, escenario, uuid.uuid4(), {"email": escenario["nuevo"]})).status_code == 404
    assert (await _patch(panel, escenario, ajena, {"email": escenario["nuevo"]})).status_code == 404
    r = await _patch(panel, escenario, anonimizada, {"email": escenario["nuevo"]})
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cliente_anonimizado"
    assert (
        await db_superuser.fetchval("select email from public.end_customers where id = $1", ajena) == escenario["luis"]
    )


async def test_el_mismo_email_en_otro_negocio_no_choca_ni_toca_sus_sesiones(panel, web, escenario, db_superuser):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])
    await db_superuser.execute(
        "insert into public.end_customers (tenant_id, email) values ($1, $2)", escenario["ajeno"], escenario["nuevo"]
    )

    r = await _patch(panel, escenario, ficha, {"email": escenario["nuevo"]})

    assert r.status_code == 200, r.text
    assert (await _mis_datos(web, escenario, cookie)).status_code == 401


async def test_dos_ediciones_a_la_vez_con_el_mismo_email_dejan_una_ficha_y_un_409(
    conectar_como, escenario, web, db_superuser
):
    await _entrar(web, escenario, escenario["ana"])
    await _entrar(web, escenario, escenario["luis"])
    ana = await _ficha_de(db_superuser, escenario, escenario["ana"])
    luis = await _ficha_de(db_superuser, escenario, escenario["luis"])
    paneles = []
    for _ in range(2):
        conn = await conectar_como("dashboard_service")
        app, _, _ = app_clientes(pool=_PoolDeUnaConexion(conn), fabrica=fabrica_de(_CalendarioSinUso()))
        paneles.append(app)

    respuestas = await asyncio.gather(
        _patch(paneles[0], escenario, ana, {"email": escenario["nuevo"]}),
        _patch(paneles[1], escenario, luis, {"email": escenario["nuevo"]}),
    )

    assert sorted(r.status_code for r in respuestas) == [200, 409], [r.text for r in respuestas]
    perdedora = next(r for r in respuestas if r.status_code == 409)
    assert perdedora.json()["detail"]["codigo"] == "cliente_existente"
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.end_customers where tenant_id = $1 and lower(email) = $2",
            escenario["tenant"],
            escenario["nuevo"],
        )
        == 1
    )


# --- auditoría ----------------------------------------------------------------------------------------------------


async def test_el_audit_log_registra_el_cambio_sin_ningun_email_en_claro(panel, web, escenario, db_superuser):
    await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])

    assert (await _patch(panel, escenario, ficha, {"email": escenario["nuevo"]})).status_code == 200

    filas = await db_superuser.fetch(
        "select action, entity, entity_id, actor_type, to_jsonb(a)::text as fila, metadata::text as metadata "
        "from public.audit_log a where tenant_id = $1 and action = 'customer_updated'",
        escenario["tenant"],
    )
    assert len(filas) == 1
    fila = filas[0]
    assert (fila["entity"], fila["entity_id"], fila["actor_type"]) == ("end_customers", ficha, "staff")
    assert json.loads(fila["metadata"]) == {"campos": ["email"]}
    assert escenario["ana"] not in fila["fila"] and escenario["nuevo"] not in fila["fila"]


# --- falla de una dependencia durante el cambio -------------------------------------------------------------------

# Un trigger de prueba que falla solo para el negocio de la prueba: simula la base caída a mitad del cambio.
FALLAS = {
    "el_trigger_del_cambio": (
        "end_customers",
        "after update of email",
        "new.tenant_id = '{tenant}'::uuid",
    ),
    "la_auditoria": (
        "audit_log",
        "before insert",
        "new.tenant_id = '{tenant}'::uuid and new.action = 'customer_updated'",
    ),
}


@pytest.mark.parametrize("falla", list(FALLAS), ids=list(FALLAS))
async def test_si_falla_la_base_durante_el_cambio_responde_un_error_con_codigo_y_revierte_todo(
    panel, web, escenario, db_superuser, falla
):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])
    tabla, momento, condicion = FALLAS[falla]
    await db_superuser.execute(
        "create function public.zz_falla_de_prueba() returns trigger language plpgsql as "
        "$$ begin raise exception 'falla simulada' using errcode = '53300'; end $$"
    )
    await db_superuser.execute(
        f"create trigger zz_falla_de_prueba {momento} on public.{tabla} for each row "
        f"when ({condicion.format(tenant=escenario['tenant'])}) execute function public.zz_falla_de_prueba()"
    )
    try:
        r = await _patch(panel, escenario, ficha, {"email": escenario["nuevo"]})
    finally:
        await db_superuser.execute(f"drop trigger zz_falla_de_prueba on public.{tabla}")
        await db_superuser.execute("drop function public.zz_falla_de_prueba()")

    assert r.status_code == 503, r.text
    assert r.json()["detail"]["codigo"] == "servicio_no_disponible", r.text
    assert "falla simulada" not in r.text
    # Todo se revirtió: el email, la sesión y el canal siguen como estaban.
    assert (await _mis_datos(web, escenario, cookie)).status_code == 200
    assert await _canales(db_superuser, ficha) == [("email", escenario["ana"], True)]
    assert await _ficha_de(db_superuser, escenario, escenario["ana"]) == ficha
    assert (
        await db_superuser.fetchval(
            "select count(*) from public.audit_log where action = 'customer_updated' and tenant_id = $1",
            escenario["tenant"],
        )
        == 0
    )


async def test_un_nombre_con_nul_es_422_con_codigo_y_no_cierra_nada(panel, web, escenario, db_superuser):
    cookie = await _entrar(web, escenario, escenario["ana"])
    ficha = await _ficha_de(db_superuser, escenario, escenario["ana"])

    r = await _patch(panel, escenario, ficha, {"name": "a\u0000b", "email": escenario["nuevo"]})

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "nombre_invalido"
    assert (await _mis_datos(web, escenario, cookie)).status_code == 200
    assert await _ficha_de(db_superuser, escenario, escenario["ana"]) == ficha


# --- carrera con la anonimización ---------------------------------------------------------------------------------


async def test_editar_el_email_a_la_vez_que_se_anonimiza_la_ficha_nunca_es_500(
    conectar_como, escenario, web, db_superuser
):
    paneles = []
    for _ in range(2):
        conn = await conectar_como("dashboard_service")
        app, _, _ = app_clientes(pool=_PoolDeUnaConexion(conn), fabrica=fabrica_de(_CalendarioSinUso()))
        paneles.append(app)
    for vuelta in range(5):
        # Cada vuelta, otra persona (el email de una ficha anonimizada no se reutiliza en el negocio).
        ana = f"v{vuelta}.{escenario['ana']}"
        await _entrar(web, escenario, ana)
        ficha = await _ficha_de(db_superuser, escenario, ana)

        edicion, anonimizacion = await asyncio.gather(
            _patch(paneles[0], escenario, ficha, {"email": f"v{vuelta}.{escenario['nuevo']}"}),
            http(paneles[1]).post(f"/clientes/{ficha}/anonimizar", headers=_headers(escenario)),
        )

        assert anonimizacion.status_code == 200, anonimizacion.text
        # Si la edición ganó la carrera: 200; si la ficha ya estaba anonimizada: 409 con código. Nunca 500.
        assert edicion.status_code in (200, 409), edicion.text
        if edicion.status_code == 409:
            assert edicion.json()["detail"]["codigo"] == "cliente_anonimizado"
        assert await db_superuser.fetchval(
            "select deleted_at is not null from public.end_customers where id = $1", ficha
        )
