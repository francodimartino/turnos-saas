"""Lo que es de la CUENTA (contraseña, email, segundo factor) y lo que es de cada negocio, cuando una persona trabaja en
dos. Ningún negocio ve nada del otro: ni en las respuestas ni en su `audit_log`."""

import uuid
from types import SimpleNamespace

import pytest

from dashboard_backend import cambio_email
from dashboard_backend.auditoria_auth import auditar_autenticacion
from dashboard_backend.tests.soporte import (
    ORIGEN,
    PoolFalso,
    SupabaseSimulado,
    app_de_prueba,
    config_prueba,
    http,
    sesion_json,
    token,
)
from dashboard_backend.tests.soporte_cuenta_email import app_cuenta_email
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, ConnStaff

YO = uuid.uuid4()
EMPLEADO = uuid.uuid4()
A, B, AJENO = uuid.UUID(int=0xA), uuid.UUID(int=0xB), uuid.UUID(int=0xF)
FACTOR = str(uuid.uuid4())
EMAIL = "ana@ejemplo.test"
NUEVO = "ana.nueva@ejemplo.test"
CLAVE = "Aa1!frase-larga-de-prueba"
AHORA = 1_900_000_000
ACCIONES_DE_CUENTA = ["auth_password_changed", "auth_email_changed", "auth_password_recovered"]


def _filas(pool):
    """`(negocio del contexto, argumentos)` de cada fila de audit_log."""
    contexto, filas = None, []
    for sql, args in pool.conn.ejecutado:
        if "set_config('app.current_tenant_id'" in sql:
            contexto = str(args[0])
        elif "write_audit_log" in sql:
            filas.append((contexto, args))
    return filas


def _cabeceras(negocio, **claims):
    acceso = token(user_id=YO, tenant_id=negocio, **claims)
    return {"Origin": ORIGEN, "Authorization": f"Bearer {acceso}", "X-Negocio-Id": str(negocio)}


def _app(negocios=(A, B)):
    app, sb, conn, admin, correo = app_cuenta_email(config=config_prueba(reloj_sesion=lambda: AHORA))
    conn.negocios = list(negocios)
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(YO), "email": EMAIL})
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(YO), "email": EMAIL})
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    sb.responder("POST", "/auth/v1/logout", 204)
    return app, conn, admin, correo


async def _pedir_email(app, negocio, correo, email=NUEVO):
    async with http(app) as c:
        r = await c.post(
            "/cuenta/email", json={"email_nuevo": email, "contrasena_actual": CLAVE}, headers=_cabeceras(negocio)
        )
    assert r.status_code == 202, r.text
    return correo.token_enviado_a(email)


async def _confirmar(app, negocio, enlace):
    async with http(app) as c:
        return await c.post("/cuenta/email/confirmar", json={"token": enlace}, headers=_cabeceras(negocio))


def _auditoria(conn):
    return _filas(SimpleNamespace(conn=conn))


# --- el cambio de email es uno por cuenta -------------------------------------------------------------------------


async def test_pedir_el_cambio_en_b_reemplaza_el_que_estaba_pendiente_en_a():
    app, conn, _, correo = _app()
    enlace_a = await _pedir_email(app, A, correo, "uno@ejemplo.test")
    enlace_b = await _pedir_email(app, B, correo, "dos@ejemplo.test")
    [vigente] = conn.solicitudes.values()
    assert vigente["tenant"] == B and vigente["token_hash"] == cambio_email.hash_del_token(enlace_b)
    r = await _confirmar(app, A, enlace_a)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida"


@pytest.mark.parametrize("donde_confirma", [A, B])
async def test_el_enlace_se_confirma_con_cualquier_negocio_activo(donde_confirma):
    app, conn, admin, correo = _app()
    enlace = await _pedir_email(app, A, correo)
    r = await _confirmar(app, donde_confirma, enlace)
    assert r.status_code == 200, r.text
    assert admin.cambios == [(YO, NUEVO)]
    assert [s["usada_at"] is not None for s in conn.solicitudes.values()] == [True]
    r = await _confirmar(app, donde_confirma, enlace)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_usada"


@pytest.mark.parametrize("motivo", ["persona desactivada en A", "A suspendido"])
async def test_el_enlace_viejo_de_a_no_revive_cuando_a_vuelve(motivo):
    """Pedir en A, perder A, pedir en B y recuperar A: el primer enlace ya no confirma nada."""
    app, conn, admin, correo = _app()
    enlace_a = await _pedir_email(app, A, correo, "uno@ejemplo.test")
    conn.negocios = [B]  # `listar_negocios_de_cuenta` deja A afuera en los dos casos
    await _pedir_email(app, B, correo, "dos@ejemplo.test")
    conn.negocios = [A, B]
    r = await _confirmar(app, A, enlace_a)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida", motivo
    assert admin.cambios == []


async def test_las_pendientes_se_descartan_antes_de_crear_la_nueva_en_la_misma_transaccion():
    """La función toma el candado de la cuenta: dos pedidos desde negocios distintos hacen fila."""
    app, conn, _, correo = _app()
    await _pedir_email(app, B, correo)
    sentencias = conn.sentencias()
    desde = sentencias.index(cambio_email.SQL_DESCARTAR_DE_LA_CUENTA)
    hasta = sentencias.index(cambio_email.SQL_CREAR)
    assert desde < hasta and "COMMIT" not in sentencias[desde:hasta]


# --- contraseña y email se auditan en cada negocio de la cuenta ---------------------------------------------------


async def test_el_cambio_de_email_se_audita_en_cada_negocio_sin_nombrar_al_otro():
    app, conn, _, correo = _app()
    enlace = await _pedir_email(app, A, correo)
    assert (await _confirmar(app, A, enlace)).status_code == 200
    filas = _auditoria(conn)
    # El pedido deja su fila solo donde se hizo; el cambio, una en cada negocio.
    assert [(n, a[0]) for n, a in filas] == [
        (str(A), "auth_email_change_requested"),
        (str(A), "auth_email_changed"),
        (str(B), "auth_email_changed"),
    ]
    for negocio, args in filas:
        otro = str(B if negocio == str(A) else A)
        assert otro not in str(args) and EMAIL not in str(args) and NUEVO not in str(args)


async def test_el_cambio_de_contrasena_se_audita_en_cada_negocio():
    app, conn, _, _ = _app()
    async with http(app) as c:
        r = await c.post(
            "/cuenta/contrasena",
            json={"contrasena_actual": CLAVE, "contrasena_nueva": CLAVE + "-nueva"},
            headers=_cabeceras(A),
        )
    assert r.status_code == 200, r.text
    assert [(n, a[0]) for n, a in _auditoria(conn)] == [
        (str(A), "auth_password_changed"),
        (str(B), "auth_password_changed"),
    ]


class _Cuenta:
    """La identidad de una cuenta sin sesión de negocio, como la de la recuperación."""

    user_id = YO
    tiene_negocio = True


def _pool_con(*negocios):
    pool = PoolFalso()
    pool.conn.negocios = list(negocios)
    return pool


@pytest.mark.parametrize("accion", ACCIONES_DE_CUENTA)
async def test_sin_negocio_elegido_los_hechos_de_cuenta_van_a_cada_negocio(accion):
    pool = _pool_con(A, B)
    await auditar_autenticacion(lambda: pool, _Cuenta(), accion)
    assert [(n, a[0]) for n, a in _filas(pool)] == [(str(A), accion), (str(B), accion)]


async def test_los_demas_eventos_siguen_sin_escribir_si_no_hay_negocio_elegido():
    pool = _pool_con(A, B)
    await auditar_autenticacion(lambda: pool, _Cuenta(), "auth_login_succeeded")
    assert _filas(pool) == []


async def test_un_negocio_que_falla_no_deja_sin_auditoria_a_los_otros():
    pool = _pool_con(A, B)
    original = pool.conn.fetchval
    contexto = {}
    ejecutar = pool.conn.execute

    async def execute(sql, *args):
        if "set_config('app.current_tenant_id'" in sql:
            contexto["negocio"] = str(args[0])
        await ejecutar(sql, *args)

    async def fetchval(sql, *args):
        if "write_audit_log" in sql and contexto["negocio"] == str(A):
            raise ConnectionError("la base no responde")
        return await original(sql, *args)

    pool.conn.execute, pool.conn.fetchval = execute, fetchval
    await auditar_autenticacion(lambda: pool, _Cuenta(), "auth_password_changed")
    assert [n for n, _ in _filas(pool)] == [str(B)]


async def test_si_no_se_pueden_listar_los_negocios_queda_al_menos_el_de_la_sesion():
    pool = _pool_con(A, B)

    async def fetch(sql, *args):
        raise ConnectionError("la base no responde")

    class Sesion:
        user_id = YO
        tenant_id = B

    pool.conn.fetch = fetch
    await auditar_autenticacion(lambda: pool, Sesion(), "auth_password_changed")
    assert [n for n, _ in _filas(pool)] == [str(B)]


# --- el segundo factor es de la cuenta ----------------------------------------------------------------------------


def _app_staff_de_la_cuenta():
    conn = ConnStaff()
    conn.negocios = [A, B]
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    pool = PoolFalso()
    pool.conn = conn
    app, sb, _ = app_de_prueba(pool=pool, config=config_prueba(reloj_sesion=lambda: AHORA))
    sb.responder(
        "GET",
        "/auth/v1/user",
        200,
        {"id": str(YO), "factors": [{"id": FACTOR, "factor_type": "totp", "status": "verified"}]},
    )
    return app, sb, conn


@pytest.mark.parametrize("negocio", [A, B])
async def test_enrolar_dice_que_el_factor_ya_esta_en_cualquier_negocio(negocio):
    app, _, _ = _app_staff_de_la_cuenta()
    async with http(app) as c:
        r = await c.post("/auth/mfa/enrolar", headers=_cabeceras(negocio, is_owner=True))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_ya_configurada", r.text


async def test_un_codigo_verificado_en_a_vale_como_totp_reciente_para_una_escalada_en_b():
    app, sb, conn = _app_staff_de_la_cuenta()
    objetivo = conn.agregar(permisos=["view_bookings"])
    verificado = token(user_id=YO, tenant_id=A, is_owner=True, aal="aal2", amr=[{"method": "totp", "timestamp": AHORA}])
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=verificado))
    escalada = (f"/staff/{objetivo}/permisos", {"permission_keys": ["view_bookings", "manage_customers"]})
    async with http(app) as c:
        # Sin el código, la escalada en B se rechaza.
        r = await c.put(escalada[0], json=escalada[1], headers=_cabeceras(B, is_owner=True, aal="aal2"))
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida", r.text
        r = await c.post(
            "/auth/mfa/verificar",
            json={"factor_id": FACTOR, "codigo": "123456"},
            headers=_cabeceras(A, is_owner=True),
        )
        assert r.status_code == 200, r.text
        cookie = next(v for v in r.headers.get_list("set-cookie") if v.startswith("__Host-dash_acceso=")).split(";")[0]
        r = await c.put(
            escalada[0], json=escalada[1], headers={"Origin": ORIGEN, "Cookie": cookie, "X-Negocio-Id": str(B)}
        )
    assert r.status_code == 200, r.text


# --- la baja en un negocio no toca la cuenta ----------------------------------------------------------------------


class ConnCuentaEnDosNegocios(ConnStaff):
    """La misma cuenta (`EMPLEADO`) con ficha en A (la de `self.staff`) y en B. La sesión lee la ficha del negocio
    pedido, así que desactivar la de A solo se nota en A."""

    def __init__(self):
        super().__init__()
        self.negocios = [A, B]
        self.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
        self.ficha_en_a = self.agregar(permisos=["view_bookings"])

    async def fetchrow(self, sql, *args):
        if "from public.tenants t" in sql and args[1] == EMPLEADO:
            activa = self.staff[self.ficha_en_a]["is_active"] if args[0] == A else True
            return {"status": "active", "is_owner": False, "is_active": activa, "aceptada": True}
        return await super().fetchrow(sql, *args)


async def test_desactivar_en_a_corta_solo_a_y_la_misma_sesion_sigue_entrando_en_b():
    conn = ConnCuentaEnDosNegocios()
    pool = PoolFalso()
    pool.conn = conn
    admin = AuthAdminSimulado()
    sb = SupabaseSimulado()
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(EMPLEADO), "factors": []})
    app, _, _ = app_de_prueba(supabase=sb, pool=pool)
    app.state.cliente_admin = admin
    sesion = token(user_id=EMPLEADO, tenant_id=A)

    def empleado(negocio):
        return {"Origin": ORIGEN, "Authorization": f"Bearer {sesion}", "X-Negocio-Id": str(negocio)}

    async with http(app) as c:
        for negocio in (A, B):
            assert (await c.get("/auth/sesion", headers=empleado(negocio))).status_code == 200
        r = await c.post(f"/staff/{conn.ficha_en_a}/desactivar", headers=_cabeceras(A, is_owner=True, aal="aal2"))
        assert r.status_code == 200, r.text
        r = await c.get("/auth/sesion", headers=empleado(A))
        assert r.status_code == 403 and r.json()["detail"]["codigo"] == "negocio_no_disponible", r.text
        r = await c.get("/auth/sesion", headers=empleado(B))
        assert r.status_code == 200 and r.json()["tenant_id"] == str(B), r.text

    assert [p.url.path for p in sb.llamadas if "logout" in p.url.path or "/admin/" in p.url.path] == []
    assert admin.emails == []
    assert "revoke_user_sessions" not in " ".join(conn.sentencias())
    assert {negocio for negocio, _ in _filas(pool)} == {str(A)}
