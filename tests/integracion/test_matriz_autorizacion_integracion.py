"""La matriz de autorización contra Postgres real con los roles de login (`dashboard_service` y `web_reservas`, sin
superusuario): dos negocios, cada rol y dos clientes. Lo que un negocio o un cliente creó no se ve ni se toca desde
otro, y el rechazo no trae datos.

Recorre `contratos/autorizacion.json`: un endpoint nuevo entra solo en la prueba. Además del panel y la web, el
admin-backend (roles `platform_admin` y `platform_admin_readonly`) y el webhook del bot (rol `bot_service`).
"""

import re
import secrets
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.integracion

pytest.importorskip("asyncpg")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from admin_backend.tests.soporte import ORIGEN as ORIGEN_ADMIN  # noqa: E402
from admin_backend.tests.soporte import app_de_prueba as app_admin  # noqa: E402
from admin_backend.tests.soporte import bearer as bearer_admin  # noqa: E402
from admin_backend.tests.soporte import http as http_admin  # noqa: E402
from dashboard_backend.tests.soporte import ORIGEN as ORIGEN_PANEL  # noqa: E402
from dashboard_backend.tests.soporte import app_de_prueba as app_panel  # noqa: E402
from dashboard_backend.tests.soporte import http as http_panel  # noqa: E402
from dashboard_backend.tests.soporte import token  # noqa: E402
from platform_auth import Permiso  # noqa: E402
from soporte_matriz_autorizacion import (  # noqa: E402
    CODIGOS_DE_RECHAZO,
    endpoints_de_la_matriz,
    pedido_de,
    permisos_de,
    sin_datos,
)
from turnos_almacenamiento import ClienteAlmacenamiento  # noqa: E402
from turnos_bot.modelo_sesion import SesionIdentidad  # noqa: E402
from turnos_bot.tests import test_webhook_integracion as _bot  # noqa: E402
from turnos_bot.tests.conftest import update as update_telegram  # noqa: E402
from web_backend import cookie_sesion  # noqa: E402
from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import http as http_web  # noqa: E402
from web_backend.tests.test_integracion_acceso import _cookie, _encabezados  # noqa: E402

# Los escenarios de la prueba de reservas (dos negocios con su catálogo y la app con el rol real) sirven tal cual.
escenario = _res.escenario
servicio = _res.servicio
escenarios = _bot.escenarios  # los negocios del webhook del bot, con su secreto
pool_bot = _bot.pool_bot  # el pool conectado como `bot_service`
CABECERA_SECRETO = _bot.CABECERA

NOMBRE_SECRETO = "Servicio-reservado-del-negocio-A"
TELEFONO_A = "+5491155500777"
PERMISOS = tuple(p.value for p in Permiso)


class _PoolDeUnaConexion:
    def __init__(self, conn):
        self._conn = conn

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


class _AdminFalso:
    async def invitar_por_email(self, email, nombre=None):
        return uuid.uuid4()


def _almacenamiento() -> ClienteAlmacenamiento:
    def _atender(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    return ClienteAlmacenamiento(
        "https://proy.supabase.co",
        "clave-" + secrets.token_hex(8),
        http=httpx.AsyncClient(transport=httpx.MockTransport(_atender)),
    )


async def _borrar(conn, sql, *args):
    await conn.execute("set session_replication_role = replica")
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.execute("set session_replication_role = origin")


@pytest.fixture
async def escenario_panel(db_superuser):
    """Negocios A y B; en A, un owner, un staff sin permisos y un staff con cada permiso; en B, un owner."""
    sufijo = uuid.uuid4().hex[:8]
    ta, tb = uuid.uuid4(), uuid.uuid4()
    for t, n in ((ta, "a"), (tb, "b")):
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)", t, n.upper(), f"it-mat-{n}-{sufijo}"
        )
    usuarios: dict[str, uuid.UUID] = {}
    quienes = {"owner_a": (ta, None), "owner_b": (tb, None), "sin_permisos": (ta, ())}
    quienes.update({f"solo_{p}": (ta, (p,)) for p in PERMISOS})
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
        usuarios[nombre] = auth_id
    try:
        yield {"a": ta, "b": tb, "usuarios": usuarios}
    finally:
        tenants = [ta, tb]
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            for tabla in (
                "bookings",
                "booking_packs",
                "notifications_log",
                "notification_outbox",
                "availability_blocks",
                "availability_rules",
                "professional_services",
                "tenant_integrations",
                "professionals",
                "services",
                "end_customers",
                "tenant_user_permissions",
            ):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", tenants)  # noqa: S608
        await _borrar(db_superuser, "delete from public.tenant_users where tenant_id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from public.tenants where id = any($1::uuid[])", tenants)
        await _borrar(db_superuser, "delete from auth.users where id = any($1::uuid[])", list(usuarios.values()))


def _cabeceras_panel(escenario, quien: str, tenant: str) -> dict:
    owner = quien.startswith("owner")
    jwt = token(
        user_id=escenario["usuarios"][quien],
        tenant_id=escenario[tenant],
        is_owner=owner,
        aal="aal2" if owner else "aal1",
    )
    return {"Origin": ORIGEN_PANEL, "Cookie": f"__Host-dash_acceso={jwt}"}


async def test_el_panel_rechaza_lo_no_permitido_sin_datos_y_un_negocio_no_ve_lo_del_otro(
    conectar_como, escenario_panel
):
    conn = await conectar_como("dashboard_service")
    app, _, _ = app_panel(pool=_PoolDeUnaConexion(conn), almacenamiento=_almacenamiento())
    app.state.cliente_admin = _AdminFalso()
    cliente = http_panel(app)
    esc = escenario_panel

    # Lo que crea el owner de A: un servicio, un profesional y un cliente con datos reconocibles.
    dueno = _cabeceras_panel(esc, "owner_a", "a")
    r = await cliente.post(
        "/servicios", json={"name": NOMBRE_SECRETO, "duration_minutes": 30, "price": 15000}, headers=dueno
    )
    assert r.status_code == 201, r.text
    servicio = r.json()["id"]
    r = await cliente.post("/profesionales", json={"name": "Profesional de A"}, headers=dueno)
    assert r.status_code == 201, r.text
    profesional = r.json()["id"]
    r = await cliente.post("/clientes", json={"phone": TELEFONO_A, "name": "Cliente de A"}, headers=dueno)
    assert r.status_code == 201, r.text
    cliente_a = r.json()["id"]
    de_a = {
        "servicio_id": servicio,
        "profesional_id": profesional,
        "professional_id": profesional,
        "cliente_id": cliente_a,
    }
    marcas = (NOMBRE_SECRETO, "Profesional de A", "Cliente de A", TELEFONO_A, servicio, profesional, cliente_a)

    fallas = []
    for clave, entrada in sorted(endpoints_de_la_matriz("dashboard-backend").items()):
        requeridos = permisos_de(entrada)
        nombres = re.findall(r"\{([^}]+)\}", clave)
        pedido = pedido_de(app, clave, {n: de_a[n] for n in nombres if n in de_a}, entrada.get("cuerpo"))
        metodo = clave.split(" ", 1)[0]
        llamadores = [("anonimo", {}, "anonimo" in entrada["acceso"])]
        llamadores.append(
            ("cliente_web", {"Cookie": f"{cookie_sesion.nombre(uuid.uuid4())}=x"}, "anonimo" in entrada["acceso"])
        )
        if "staff" in entrada["acceso"]:
            if requeridos:
                llamadores.append(("staff_sin_permisos", _cabeceras_panel(esc, "sin_permisos", "a"), False))
                # Un permiso que no pide y, si pide varios, cada uno de ellos por separado: ninguno alcanza.
                otros = [p for p in PERMISOS if p not in requeridos][:1]
                for p in [*otros, *(requeridos if len(requeridos) > 1 else ())]:
                    llamadores.append((f"solo_{p}", _cabeceras_panel(esc, f"solo_{p}", "a"), False))
        elif "owner" in entrada["acceso"]:
            llamadores.append(("staff_con_un_permiso", _cabeceras_panel(esc, f"solo_{PERMISOS[0]}", "a"), False))
        # El owner de B contra lo de A: nunca puede, aunque sea owner de su negocio.
        llamadores.append(("owner_de_b", _cabeceras_panel(esc, "owner_b", "b"), None))
        for quien, cabeceras, permitido in llamadores:
            cabeceras = {"Origin": ORIGEN_PANEL, **cabeceras}
            if permitido is None and metodo != "GET" and not any(n in de_a for n in nombres):
                continue  # un alta del owner de B en su propio negocio no es una prueba de aislamiento
            if permitido is True:
                continue
            r = await cliente.request(
                metodo, pedido["url"], params=pedido["params"], json=pedido["json"], headers=cabeceras
            )
            toca_lo_de_a = any(n in de_a for n in nombres)
            if quien == "owner_de_b":
                if toca_lo_de_a and r.status_code not in CODIGOS_DE_RECHAZO:
                    fallas.append(f"{clave} owner_de_b sobre lo de A: {r.status_code}")
                if any(m in r.text for m in marcas):
                    fallas.append(f"{clave} owner_de_b: la respuesta trae datos de A")
                continue
            if r.status_code not in CODIGOS_DE_RECHAZO:
                fallas.append(f"{clave} {quien}: {r.status_code}")
            elif not sin_datos(r) or any(m in r.text for m in marcas):
                fallas.append(f"{clave} {quien}: el rechazo trae datos")
    assert not fallas, "\n".join(fallas)

    # Y lo del owner de A sigue intacto después de todo lo anterior.
    assert (await cliente.get(f"/servicios/{servicio}", headers=dueno)).json()["name"] == NOMBRE_SECRETO


async def test_cada_cliente_web_ve_solo_lo_suyo_y_el_rechazo_no_trae_datos(servicio, escenario):
    servicio_web, esc = servicio, escenario
    sufijo = uuid.uuid4().hex[:8]
    ana = await _res._sesion(servicio_web, esc, f"ana-{sufijo}@ejemplo.test")
    beto = await _res._sesion(servicio_web, esc, f"beto-{sufijo}@ejemplo.test")
    ana_en_b = await _res._sesion(servicio_web, esc, f"ana-{sufijo}@ejemplo.test", slug=esc["slug_b"], tenant=esc["b"])
    r = await _res._reservar(servicio_web, esc, ana, inicio=_res._inicio("10:00"))
    assert r.status_code == 201, r.text
    turno = r.json()["id"]
    marcas = (turno, f"ana-{sufijo}@ejemplo.test", _res.NOMBRE)
    panel = {
        "Cookie": "__Host-dash_acceso=" + token(user_id=uuid.uuid4(), tenant_id=esc["a"], is_owner=True, aal="aal2"),
        "Authorization": "Bearer " + token(user_id=uuid.uuid4(), tenant_id=esc["a"], is_owner=True, aal="aal2"),
    }

    fallas = []
    for clave, entrada in sorted(endpoints_de_la_matriz("web-backend").items()):
        if "anonimo" in entrada["acceso"]:
            continue  # público: no hay quien deba ser rechazado
        metodo = clave.split(" ", 1)[0]
        pedido = pedido_de(servicio_web, clave, {"slug": esc["slug_a"], "reserva_id": turno}, entrada.get("cuerpo"))
        if clave.endswith("/mover"):
            pedido["json"] = {"inicio": _res._inicio("11:00")}
        if clave.endswith("/huecos"):
            pedido["params"] = {"desde": _res._proximo_lunes(), "hasta": _res._proximo_lunes()}
        base = {**_encabezados()}
        callers = [
            ("anonimo", {}),
            ("staff_u_owner_del_panel", panel),
            ("sesion_de_b_con_el_nombre_de_a", _cookie(ana_en_b, esc["a"])),
            ("sesion_inventada", _cookie("0" * 43, esc["a"])),
        ]
        if "{reserva_id}" in clave:
            callers.append(("otro_cliente_del_mismo_negocio", _cookie(beto, esc["a"])))
        for quien, cabeceras in callers:
            r = await http_web(servicio_web).request(
                metodo,
                pedido["url"],
                params=pedido["params"],
                json=pedido["json"],
                headers={**base, **cabeceras},
            )
            if r.status_code not in CODIGOS_DE_RECHAZO:
                fallas.append(f"{clave} {quien}: {r.status_code}")
            elif not sin_datos(r) or any(m in r.text for m in marcas):
                fallas.append(f"{clave} {quien}: el rechazo trae datos")
    assert not fallas, "\n".join(fallas)

    # Lo que Beto puede leer (lo suyo) no trae nada de Ana, y el turno de Ana sigue como estaba.
    for ruta in ("mis-turnos", "mis-datos", "sesion"):
        r = await http_web(servicio_web).get(f"/negocios/{esc['slug_a']}/{ruta}", headers=_cookie(beto, esc["a"]))
        assert r.status_code < 500, r.text
        assert not any(m in r.text for m in marcas), ruta
    r = await http_web(servicio_web).get(f"/negocios/{esc['slug_a']}/mis-turnos", headers=_cookie(ana, esc["a"]))
    assert r.status_code == 200 and turno in r.text


# --- Fugas entre negocios: ninguna respuesta (de error o de lectura) trae datos del otro -----------------------------


async def _alta_con_marcas(cliente, cabeceras, etiqueta: str) -> dict:
    """Crea un servicio, un profesional y un cliente con nombres, teléfono e ids reconocibles; devuelve sus marcas."""
    telefono = "+54911555" + str(secrets.randbelow(10**5)).zfill(5)
    nombres = {"servicio": f"Servicio {etiqueta} {uuid.uuid4().hex[:6]}", "profesional": f"Profesional {etiqueta}"}
    r = await cliente.post(
        "/servicios", json={"name": nombres["servicio"], "duration_minutes": 30, "price": 1000}, headers=cabeceras
    )
    assert r.status_code == 201, r.text
    servicio = r.json()["id"]
    r = await cliente.post("/profesionales", json={"name": nombres["profesional"]}, headers=cabeceras)
    assert r.status_code == 201, r.text
    profesional = r.json()["id"]
    nombre_cliente = f"Cliente {etiqueta} {uuid.uuid4().hex[:6]}"
    r = await cliente.post("/clientes", json={"phone": telefono, "name": nombre_cliente}, headers=cabeceras)
    assert r.status_code == 201, r.text
    cliente_id = r.json()["id"]
    return {
        "ids": {
            "servicio_id": servicio,
            "profesional_id": profesional,
            "professional_id": profesional,
            "cliente_id": cliente_id,
        },
        "marcas": (*nombres.values(), nombre_cliente, telefono, servicio, profesional, cliente_id),
    }


async def test_el_panel_nunca_devuelve_datos_del_otro_negocio_en_lecturas_ni_en_errores(conectar_como, escenario_panel):
    conn = await conectar_como("dashboard_service")
    app, _, _ = app_panel(pool=_PoolDeUnaConexion(conn), almacenamiento=_almacenamiento())
    app.state.cliente_admin = _AdminFalso()
    cliente = http_panel(app)
    esc = escenario_panel
    cab = {
        "a": _cabeceras_panel(esc, "owner_a", "a"),
        "b": _cabeceras_panel(esc, "owner_b", "b"),
    }
    datos = {"a": await _alta_con_marcas(cliente, cab["a"], "A"), "b": await _alta_con_marcas(cliente, cab["b"], "B")}
    # Quienes llaman desde A: el owner y cada staff con un solo permiso; desde B, su owner.
    quienes = {
        "a": [("owner_a", "a")] + [(f"solo_{p}", "a") for p in PERMISOS] + [("sin_permisos", "a")],
        "b": [("owner_b", "b")],
    }
    fallas = []
    for de, otro in (("a", "b"), ("b", "a")):
        ajenas = datos[otro]["marcas"]
        for usuario, tenant in quienes[de]:
            cabeceras = _cabeceras_panel(esc, usuario, tenant)
            for clave, entrada in sorted(endpoints_de_la_matriz("dashboard-backend").items()):
                metodo = clave.split(" ", 1)[0]
                nombres = re.findall(r"\{([^}]+)\}", clave)
                con_ids_ajenos = any(n in datos[otro]["ids"] for n in nombres)
                if metodo != "GET" and not con_ids_ajenos:
                    continue  # sin un id ajeno de por medio, una escritura no lee ni toca lo del otro negocio
                if "anonimo" in entrada["acceso"] and clave != "GET /health" and metodo != "GET":
                    continue
                pedido = pedido_de(
                    app,
                    clave,
                    {n: datos[otro]["ids"][n] for n in nombres if n in datos[otro]["ids"]},
                    entrada.get("cuerpo"),
                )
                r = await cliente.request(
                    metodo, pedido["url"], params=pedido["params"], json=pedido["json"], headers=cabeceras
                )
                if any(m in r.text for m in ajenas):
                    fallas.append(f"{usuario} {clave}: la respuesta {r.status_code} trae datos del otro negocio")
                if con_ids_ajenos and r.status_code not in (*CODIGOS_DE_RECHAZO, 422):
                    fallas.append(f"{usuario} {clave}: sobre un id ajeno dio {r.status_code}")
    assert not fallas, "\n".join(fallas)
    # Lo propio sigue siendo visible: la prueba no es vacía.
    r = await cliente.get("/servicios", headers=cab["a"])
    assert datos["a"]["ids"]["servicio_id"] in r.text and datos["b"]["ids"]["servicio_id"] not in r.text
    r = await cliente.get("/servicios", headers=cab["b"])
    assert datos["b"]["ids"]["servicio_id"] in r.text and datos["a"]["ids"]["servicio_id"] not in r.text


async def test_la_web_nunca_devuelve_datos_del_otro_negocio_en_lecturas_ni_en_errores(servicio, escenario):
    esc = escenario
    sufijo = uuid.uuid4().hex[:8]
    email_a, email_b = f"ana-{sufijo}@ejemplo.test", f"beto-{sufijo}@ejemplo.test"
    ana = await _res._sesion(servicio, esc, email_a)
    beto = await _res._sesion(servicio, esc, email_b, slug=esc["slug_b"], tenant=esc["b"])
    r = await _res._reservar(servicio, esc, ana)
    assert r.status_code == 201, r.text
    turno_a = r.json()["id"]
    r = await _res._reservar(
        servicio,
        esc,
        beto,
        slug=esc["slug_b"],
        tenant=esc["b"],
        servicio_id=str(esc["servicio_b"]),
        profesional_id=str(esc["profesional_b"]),
    )
    assert r.status_code == 201, r.text
    turno_b = r.json()["id"]
    marcas = {
        "a": (
            "Estética Sol",
            esc["slug_a"],
            str(esc["a"]),
            str(esc["servicio_a"]),
            str(esc["profesional_a"]),
            email_a,
            turno_a,
        ),
        "b": (
            "Barbería Luna",
            esc["slug_b"],
            str(esc["b"]),
            str(esc["servicio_b"]),
            str(esc["profesional_b"]),
            email_b,
            turno_b,
        ),
    }
    cliente = http_web(servicio)
    lunes = _res._proximo_lunes()
    lecturas = ("", "/sesion", "/mis-turnos", "/mis-datos", f"/huecos?desde={lunes}&hasta={lunes}")
    fallas = []
    # Cada cliente lee lo suyo (el negocio, la sesión, sus turnos, sus datos y los horarios) sin nada del otro negocio.
    for de, otro, galleta, tenant, slug in (
        ("a", "b", ana, esc["a"], esc["slug_a"]),
        ("b", "a", beto, esc["b"], esc["slug_b"]),
    ):
        for lectura in lecturas:
            r = await cliente.get(f"/negocios/{slug}{lectura}", headers=_cookie(galleta, tenant))
            if r.status_code >= 500:
                fallas.append(f"{de} {lectura}: {r.status_code}")
            if any(m in r.text for m in marcas[otro]):
                fallas.append(f"{de} {lectura}: trae datos del otro negocio")
        # Con la sesión de un negocio contra el otro (con el nombre de cookie de cualquiera de los dos): 401 sin datos.
        slug_otro = esc[f"slug_{otro}"]
        for lectura in lecturas[1:4]:
            for nombre_tenant in (tenant, esc[otro]):
                r = await cliente.get(f"/negocios/{slug_otro}{lectura}", headers=_cookie(galleta, nombre_tenant))
                if r.status_code != 401 or any(m in r.text for m in (*marcas["a"], *marcas["b"])):
                    fallas.append(f"{de} cruzada {lectura}: {r.status_code} {r.text[:80]}")
    # El turno del otro negocio no existe de este lado: el error es el mismo que para un id cualquiera.
    for accion in ("cancelar", "mover"):
        r = await cliente.post(
            f"/negocios/{esc['slug_a']}/reservas/{turno_b}/{accion}",
            json={"inicio": _res._inicio("11:00")},
            headers={**_encabezados(), **_cookie(ana, esc["a"])},
        )
        if r.status_code != 404 or any(m in r.text for m in marcas["b"]):
            fallas.append(f"ana {accion} del turno de B: {r.status_code}")
    assert not fallas, "\n".join(fallas)


# --- admin-backend: dos negocios con los roles reales `platform_admin` y `platform_admin_readonly` -------------------


@pytest.fixture
async def escenario_admin(db_superuser):
    """Un platform admin real y dos negocios con un servicio y un cliente de nombre reconocible; en B, un owner."""
    sufijo = uuid.uuid4().hex[:8]
    admin, owner_b = uuid.uuid4(), uuid.uuid4()
    for cuenta in (admin, owner_b):
        await db_superuser.execute(
            "insert into auth.users (id, email) values ($1, $2)", cuenta, f"{cuenta.hex[:12]}@prueba.invalid"
        )
    await db_superuser.execute("insert into public.platform_admins (auth_user_id) values ($1)", admin)
    datos: dict = {"admin": admin, "owner_b": owner_b}
    for k in ("a", "b"):
        tenant, servicio, cliente = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        datos[k] = {
            "tenant": tenant,
            "servicio": servicio,
            "cliente": cliente,
            "nombre_servicio": f"Servicio-reservado-{k}-{sufijo}",
            "nombre_cliente": f"Cliente-reservado-{k}-{sufijo}",
        }
        await db_superuser.execute(
            "insert into public.tenants (id, name, slug) values ($1, $2, $3)",
            tenant,
            f"Negocio {k.upper()}",
            f"it-mat-adm-{k}-{sufijo}",
        )
        await db_superuser.execute(
            "insert into public.services (id, tenant_id, name, duration_minutes, price) values ($1, $2, $3, 30, 10)",
            servicio,
            tenant,
            datos[k]["nombre_servicio"],
        )
        await db_superuser.execute(
            "insert into public.end_customers (id, tenant_id, name) values ($1, $2, $3)",
            cliente,
            tenant,
            datos[k]["nombre_cliente"],
        )
    await db_superuser.execute(
        "insert into public.tenant_users (tenant_id, auth_user_id, is_owner, aceptada_at) values ($1, $2, true, now())",
        datos["b"]["tenant"],
        owner_b,
    )
    try:
        yield datos
    finally:
        ids = [datos["a"]["tenant"], datos["b"]["tenant"]]
        async with db_superuser.transaction():
            await db_superuser.execute("set local session_replication_role = replica")
            for tabla in ("audit_log", "services", "end_customers", "tenant_users"):
                await db_superuser.execute(f"delete from public.{tabla} where tenant_id = any($1::uuid[])", ids)  # noqa: S608
            await db_superuser.execute("delete from public.audit_log where actor_id = $1", admin)
            await db_superuser.execute("delete from public.tenants where id = any($1::uuid[])", ids)
            await db_superuser.execute("delete from public.platform_admins where auth_user_id = $1", admin)
            await db_superuser.execute("delete from auth.users where id = any($1::uuid[])", [admin, owner_b])


async def test_el_admin_rechaza_lo_no_permitido_sin_datos_y_cada_negocio_ve_solo_lo_suyo(
    conectar_como, escenario_admin
):
    esc = escenario_admin
    app, _, _ = app_admin(
        pool=_PoolDeUnaConexion(await conectar_como("platform_admin")),
        pool_readonly=_PoolDeUnaConexion(await conectar_como("platform_admin_readonly")),
    )
    cliente = http_admin(app)
    marcas = [
        str(d[campo])
        for d in (esc["a"], esc["b"])
        for campo in ("nombre_servicio", "nombre_cliente", "servicio", "cliente")
    ]
    quienes = {
        "anonimo": {},
        # El owner de B es dueño de un negocio, no administrador de la plataforma: ni de B ni de A.
        "owner_de_b": bearer_admin(
            user_id=esc["owner_b"], tenant_id=esc["b"]["tenant"], is_owner=True, is_platform_admin=False
        ),
        "admin_sin_segundo_factor": bearer_admin(user_id=esc["admin"], aal="aal1"),
    }
    fallas = []
    for clave, entrada in sorted(endpoints_de_la_matriz("admin-backend").items()):
        if entrada["acceso"] != ["admin_aal2"]:
            continue  # los públicos y los de enrolamiento tienen otras reglas (cubiertas en la prueba parametrizada)
        for negocio in ("a", "b"):
            pedido = pedido_de(app, clave, {"tenant_id": str(esc[negocio]["tenant"])}, entrada.get("cuerpo"))
            for quien, cabeceras in quienes.items():
                r = await cliente.request(
                    clave.split(" ", 1)[0],
                    pedido["url"],
                    params=pedido["params"],
                    json=pedido["json"],
                    headers={"Origin": ORIGEN_ADMIN, **cabeceras},
                )
                if r.status_code not in CODIGOS_DE_RECHAZO:
                    fallas.append(f"{clave} {quien}: {r.status_code}")
                elif not sin_datos(r) or any(m in r.text for m in marcas):
                    fallas.append(f"{clave} {quien}: el rechazo trae datos")
    assert not fallas, "\n".join(fallas)

    # El admin con segundo factor ve cada negocio por separado: la vista de uno no trae nada del otro.
    admin = bearer_admin(user_id=esc["admin"], aal="aal2")
    for propio, ajeno in (("a", "b"), ("b", "a")):
        raiz = f"/tenants/{esc[propio]['tenant']}/impersonar"
        for vista, nombre in (("servicios", "nombre_servicio"), ("clientes", "nombre_cliente")):
            r = await cliente.post(f"{raiz}/{vista}?motivo=revision", headers=admin)
            assert r.status_code == 200, r.text
            assert esc[propio][nombre] in r.text, (propio, vista)
            assert not any(
                str(esc[ajeno][campo]) in r.text
                for campo in ("nombre_servicio", "nombre_cliente", "servicio", "cliente")
            ), (propio, vista)
        # El detalle de un turno o de un cliente del otro negocio por la ruta de este no existe.
        r = await cliente.post(f"{raiz}/bookings/{uuid.uuid4()}?motivo=revision", headers=admin)
        assert r.status_code == 404 and sin_datos(r)


# --- bot: dos negocios con el rol real `bot_service` --------------------------------------------------------------


async def test_el_webhook_rechaza_sin_secreto_o_con_otro_sin_datos_y_cada_negocio_procesa_solo_lo_suyo(
    pool_bot, db_superuser, escenarios
):
    a, b = await escenarios(), await escenarios()
    vistos: list[uuid.UUID] = []

    async def handler(ctx):
        vistos.append(ctx.tenant_id)
        ctx.sesion.identidad = SesionIdentidad("telefono")
        ctx.responder("hola")
        return True

    cliente, telegram = _bot.montar(pool_bot, [handler])
    secreto_ajeno = secrets.token_urlsafe(48)
    fallas = []
    for propio, ajeno in ((a, b), (b, a)):
        for quien, cabeceras in (
            ("sin_secreto", {}),
            ("secreto_inventado", {CABECERA_SECRETO: secreto_ajeno}),
            ("secreto_del_otro_negocio", {CABECERA_SECRETO: ajeno.webhook_secret}),
            ("secreto_vacio", {CABECERA_SECRETO: ""}),
        ):
            r = await cliente.post(propio.ruta, json=update_telegram(), headers=cabeceras)
            if r.status_code not in CODIGOS_DE_RECHAZO:
                fallas.append(f"{quien}: {r.status_code}")
            elif not sin_datos(r) or any(m in r.text for m in (propio.webhook_secret, ajeno.webhook_secret)):
                fallas.append(f"{quien}: el rechazo trae datos")
    assert not fallas, "\n".join(fallas)
    assert vistos == [] and telegram.llamadas == []
    for e in (a, b):
        assert await _bot._marcas(db_superuser, e.tenant_id) == 0
        assert await _bot._sesiones(db_superuser, e.tenant_id) == 0

    # Con el secreto propio, el mismo update se procesa en cada negocio por separado: nada cruza de uno al otro.
    for e in (a, b):
        r = await cliente.post(
            e.ruta, json=update_telegram(7, usuario=555), headers={CABECERA_SECRETO: e.webhook_secret}
        )
        assert r.status_code == 200, r.text
    assert vistos == [a.tenant_id, b.tenant_id]
    for e in (a, b):
        assert await _bot._marcas(db_superuser, e.tenant_id) == 1
        assert await _bot._sesiones(db_superuser, e.tenant_id) == 1
