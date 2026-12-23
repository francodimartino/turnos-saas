"""La matriz de autorización contra Postgres real con los roles de login (`dashboard_service` y `web_reservas`, sin
superusuario): dos negocios, cada rol y dos clientes. Lo que un negocio o un cliente creó no se ve ni se toca desde
otro, y el rechazo no trae datos.

Recorre `contratos/autorizacion.json`: un endpoint nuevo entra solo en la prueba.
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

from dashboard_backend.tests.soporte import ORIGEN as ORIGEN_PANEL  # noqa: E402
from dashboard_backend.tests.soporte import app_de_prueba as app_panel  # noqa: E402
from dashboard_backend.tests.soporte import http as http_panel  # noqa: E402
from dashboard_backend.tests.soporte import token  # noqa: E402
from platform_auth import Permiso  # noqa: E402
from soporte_matriz_autorizacion import (  # noqa: E402
    CODIGOS_DE_RECHAZO,
    endpoints_de_la_matriz,
    pedido_de,
    sin_datos,
)
from turnos_almacenamiento import ClienteAlmacenamiento  # noqa: E402
from web_backend import cookie_sesion  # noqa: E402
from web_backend.tests import test_integracion_reservas as _res  # noqa: E402
from web_backend.tests.soporte import http as http_web  # noqa: E402
from web_backend.tests.test_integracion_acceso import _cookie, _encabezados  # noqa: E402

# Los escenarios de la prueba de reservas (dos negocios con su catálogo y la app con el rol real) sirven tal cual.
escenario_web = _res.escenario
servicio_web = _res.servicio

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
            "insert into public.tenant_users (tenant_id, auth_user_id, is_owner) values ($1, $2, $3) returning id",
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
            await db_superuser.execute("alter table public.audit_log disable trigger audit_log_solo_agregar_row")
            await db_superuser.execute("delete from public.audit_log where tenant_id = any($1::uuid[])", tenants)
            await db_superuser.execute("alter table public.audit_log enable trigger audit_log_solo_agregar_row")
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
    return {"Origin": ORIGEN_PANEL, "Cookie": f"dash_acceso={jwt}"}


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
        permiso = entrada.get("permiso")
        nombres = re.findall(r"\{([^}]+)\}", clave)
        pedido = pedido_de(app, clave, {n: de_a[n] for n in nombres if n in de_a}, entrada.get("cuerpo"))
        metodo = clave.split(" ", 1)[0]
        llamadores = [("anonimo", {}, "anonimo" in entrada["acceso"])]
        llamadores.append(
            ("cliente_web", {"Cookie": f"{cookie_sesion.nombre(uuid.uuid4())}=x"}, "anonimo" in entrada["acceso"])
        )
        if "staff" in entrada["acceso"]:
            if permiso:
                otros = [p for p in PERMISOS if p != permiso]
                llamadores.append(("staff_sin_permisos", _cabeceras_panel(esc, "sin_permisos", "a"), False))
                llamadores.append((f"solo_{otros[0]}", _cabeceras_panel(esc, f"solo_{otros[0]}", "a"), False))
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


async def test_cada_cliente_web_ve_solo_lo_suyo_y_el_rechazo_no_trae_datos(servicio_web, escenario_web):
    esc = escenario_web
    sufijo = uuid.uuid4().hex[:8]
    ana = await _res._sesion(servicio_web, esc, f"ana-{sufijo}@ejemplo.test")
    beto = await _res._sesion(servicio_web, esc, f"beto-{sufijo}@ejemplo.test")
    ana_en_b = await _res._sesion(servicio_web, esc, f"ana-{sufijo}@ejemplo.test", slug=esc["slug_b"], tenant=esc["b"])
    r = await _res._reservar(servicio_web, esc, ana, inicio=_res._inicio("10:00"))
    assert r.status_code == 201, r.text
    turno = r.json()["id"]
    marcas = (turno, f"ana-{sufijo}@ejemplo.test", _res.NOMBRE)
    panel = {
        "Cookie": "dash_acceso=" + token(user_id=uuid.uuid4(), tenant_id=esc["a"], is_owner=True, aal="aal2"),
        "Authorization": "Bearer " + token(user_id=uuid.uuid4(), tenant_id=esc["a"], is_owner=True, aal="aal2"),
    }

    fallas = []
    for clave, entrada in sorted(endpoints_de_la_matriz("web-backend").items()):
        if "anonimo" in entrada["acceso"]:
            continue  # público: no hay quien deba ser rechazado
        metodo = clave.split(" ", 1)[0]
        pedido = pedido_de(servicio_web, clave, {"slug": esc["slug_a"], "reserva_id": turno}, entrada.get("cuerpo"))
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
