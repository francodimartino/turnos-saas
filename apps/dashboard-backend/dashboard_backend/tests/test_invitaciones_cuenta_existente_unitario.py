"""Invitar a una cuenta que ya existe: la pertenencia queda pendiente, el aviso nombra al negocio y la propia cuenta la
acepta. Ninguna respuesta del panel dice nada de los otros negocios de una persona. Sin red ni base."""

import uuid

import pytest
from platform_auth import ErrorInvitacion
from turnos_email import ErrorEmail

from dashboard_backend import staff
from dashboard_backend.tests.soporte import ORIGEN, PoolFalso, app_de_prueba, http, token
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, ConnStaff, CorreoSimulado, app_staff

TENANT, YO, CUENTA = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
EMAIL = "ana@ejemplo.invalid"
NEGOCIO = "Peluquería Sol"


@pytest.fixture(autouse=True)
def _sin_piso(monkeypatch):
    monkeypatch.setattr(staff, "DURACION_MINIMA_INVITACION_SEG", 0.0)


def _h(tenant=TENANT, user=YO, **claims):
    claims = {"is_owner": True, "aal": "aal2", "totp_hace": 0, **claims}
    return {"Cookie": "__Host-dash_acceso=" + token(user_id=user, tenant_id=tenant, **claims), "Origin": ORIGEN}


def _app_con_cuenta_existente(*, correo=None):
    """App donde `EMAIL` ya tiene una cuenta confirmada (la Auth Admin API no le manda otra invitación)."""
    admin = AuthAdminSimulado(error=ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True))
    app, conn = app_staff(cliente_admin=admin, cliente_email=correo)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    conn.cuentas[EMAIL] = CUENTA
    conn.nombre_negocio = NEGOCIO
    return app, conn


async def _invitar(app, email=EMAIL, **kw):
    cuerpo = {"email": email, "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]}
    return await http(app).post("/staff/invitaciones", json=cuerpo, headers=_h(**kw))


def _altas(conn):
    return [(sql, args) for sql, args in conn.ejecutado if "insert into public.tenant_users" in sql]


async def test_crea_la_pertenencia_pendiente_en_este_negocio_con_su_nombre():
    app, conn = _app_con_cuenta_existente()
    r = await _invitar(app)
    assert r.status_code == 201, r.text
    assert r.json()["creado"] is True and sorted(r.json()) == ["creado", "tenant_user_id"]
    [(sql, args)] = _altas(conn)
    assert args == (TENANT, CUENTA, "Ana Pérez") and "null" in sql and "now()" not in sql
    assert [a[0] for a in conn.auditoria] == ["staff_invited"]


async def test_el_aviso_nombra_al_negocio_y_lleva_el_enlace_con_la_pertenencia():
    correo = CorreoSimulado()
    app, _ = _app_con_cuenta_existente(correo=correo)
    r = await _invitar(app, email=" Ana@Ejemplo.invalid ")
    [mail] = correo.enviados
    assert mail["destino"] == EMAIL and NEGOCIO in mail["asunto"] and NEGOCIO in mail["texto"]
    assert f"{ORIGEN}/invitaciones/{r.json()['tenant_user_id']}" in mail["texto"]
    assert "aceptar" in mail["texto"].lower() and "Olvidé mi contraseña" in mail["texto"]
    assert "Ana" not in mail["texto"] and "otro email" not in mail["texto"]
    assert mail["clave_idempotencia"].startswith("invitacion-equipo-")


async def test_el_nombre_del_negocio_no_puede_partir_el_asunto():
    correo = CorreoSimulado()
    app, conn = _app_con_cuenta_existente(correo=correo)
    conn.nombre_negocio = "Sol\r\nBcc: x@ejemplo.invalid"
    await _invitar(app)
    assert "\n" not in correo.enviados[0]["asunto"] and "\r" not in correo.enviados[0]["asunto"]


async def test_una_cuenta_nueva_no_recibe_ese_aviso():
    correo = CorreoSimulado()
    app, conn = app_staff(cliente_admin=AuthAdminSimulado(), cliente_email=correo)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    r = await _invitar(app)
    assert r.status_code == 201 and correo.enviados == []
    [(sql, args)] = _altas(conn)
    assert "null" in sql and "now()" not in sql and args[2] == "Ana Pérez"


@pytest.mark.parametrize("falla", [ErrorEmail(estado_http=502), RuntimeError("detalle interno de ejemplo.invalid")])
async def test_si_el_aviso_no_sale_la_respuesta_es_la_misma(falla):
    app, _ = _app_con_cuenta_existente(correo=CorreoSimulado(falla=falla))
    r = await _invitar(app)
    assert r.status_code == 201 and "detalle interno" not in r.text


async def test_sin_cliente_de_email_la_respuesta_es_la_misma():
    app, _ = _app_con_cuenta_existente(correo=None)
    assert (await _invitar(app)).status_code == 201


async def test_reintentar_es_creado_false_y_vuelve_a_mandar_el_aviso():
    correo = CorreoSimulado()
    app, conn = _app_con_cuenta_existente(correo=correo)
    fila = uuid.uuid4()
    conn.pertenencias[CUENTA] = {"id": fila, "is_active": True, "aceptada": False}
    r = await _invitar(app)
    assert r.status_code == 200 and r.json() == {"tenant_user_id": str(fila), "creado": False}
    assert len(correo.enviados) == 1 and str(fila) in correo.enviados[0]["texto"]
    assert conn.auditoria == []


@pytest.mark.parametrize(("activa", "aceptada"), [(True, True), (False, True), (False, False)])
async def test_quien_ya_esta_en_este_negocio_es_409_sin_aviso(activa, aceptada):
    correo = CorreoSimulado()
    app, conn = _app_con_cuenta_existente(correo=correo)
    conn.pertenencias[CUENTA] = {"id": uuid.uuid4(), "is_active": activa, "aceptada": aceptada}
    r = await _invitar(app)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "staff_ya_en_este_negocio"
    assert "negocio" not in r.json()["detail"]["mensaje"] and "ejemplo.invalid" not in r.text
    assert correo.enviados == []


async def test_quien_fue_aceptado_sin_confirmar_su_cuenta_no_es_409_y_recibe_de_nuevo_la_invitacion():
    """El owner del alta nace aceptado aunque no haya confirmado: Supabase le reenvía su invitación y nada cambia."""
    correo, admin = CorreoSimulado(), AuthAdminSimulado()
    app, conn = app_staff(cliente_admin=admin, cliente_email=correo)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    fila = uuid.uuid4()
    conn.cuentas[EMAIL] = admin.auth_user_id
    conn.pertenencias[admin.auth_user_id] = {"id": fila, "is_active": True, "aceptada": True}
    r = await _invitar(app)
    assert r.status_code == 200 and r.json() == {"tenant_user_id": str(fila), "creado": False}
    assert admin.emails == [EMAIL]
    assert correo.enviados == [] and conn.auditoria == []


async def test_el_aviso_sale_despues_de_responder():
    """El tiempo de la respuesta no puede depender del envío."""
    orden: list[str] = []

    class _CorreoLento(CorreoSimulado):
        async def enviar(self, destino, asunto, texto, **kwargs):
            orden.append("envio")
            await super().enviar(destino, asunto, texto, **kwargs)

    app, _ = _app_con_cuenta_existente(correo=_CorreoLento())

    class _Espia:
        state = app.state  # el cliente de pruebas completa la cookie de actividad con la config de la app

        async def __call__(self, scope, receive, send):
            async def enviar(mensaje):
                await send(mensaje)
                if mensaje["type"] == "http.response.body" and not mensaje.get("more_body", False):
                    orden.append("respuesta")

            await app(scope, receive, enviar)

    assert (await _invitar(_Espia())).status_code == 201
    assert orden == ["respuesta", "envio"]


async def test_las_respuestas_de_una_cuenta_nueva_y_una_existente_tienen_el_mismo_piso_de_tiempo(monkeypatch):
    import time

    monkeypatch.setattr(staff, "DURACION_MINIMA_INVITACION_SEG", 0.3)
    nueva, conn = app_staff(cliente_admin=AuthAdminSimulado())
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    existente, _ = _app_con_cuenta_existente()
    for app in (nueva, existente):
        inicio = time.monotonic()
        assert (await _invitar(app)).status_code == 201
        assert time.monotonic() - inicio >= 0.28


# --- cada negocio solo ve y toca lo suyo --------------------------------------------------------------------------


class _DosNegocios(ConnStaff):
    """Las filas de cada negocio por separado, filtradas por el `tenant_id` que manda cada sentencia."""

    def __init__(self):
        super().__init__()
        self.filas_de: dict[uuid.UUID, dict[uuid.UUID, dict]] = {}
        self.identidades_de: dict[uuid.UUID, dict[uuid.UUID, dict]] = {}

    def usar(self, tenant):
        self.staff = self.filas_de.setdefault(tenant, {})
        self.identidades = self.identidades_de.setdefault(tenant, {})

    async def fetch(self, sql, *args):
        if sql in (staff.SQL_LISTAR, staff.SQL_IDENTIDAD) or "get_tenant_staff_identity" in sql:
            self.usar(args[0])
        return await super().fetch(sql, *args)

    async def fetchrow(self, sql, *args):
        if sql in (staff.SQL_OBJETIVO, staff.SQL_CAMBIAR_OWNER, staff.SQL_CAMBIAR_ACTIVO):
            self.usar(args[0])
        return await super().fetchrow(sql, *args)


def _app_dos_negocios():
    """La misma cuenta es staff en B (con otro nombre) y la invita A."""
    conn = _DosNegocios()
    pool = PoolFalso()
    pool.conn = conn
    admin = AuthAdminSimulado(error=ErrorInvitacion("ya existe", reintentable=False, cuenta_existente=True))
    app, _ = app_staff(pool=pool, cliente_admin=admin)
    conn.estado_staff = {"is_owner": True, "is_active": True, "tiene": True}
    conn.cuentas[EMAIL] = CUENTA
    a, b = uuid.uuid4(), uuid.uuid4()
    conn.usar(b)
    en_b = conn.agregar(permisos=("manage_staff",))
    conn.identidades[en_b] = {"email": EMAIL, "nombre": "Nombre en B"}
    return app, conn, a, b, en_b


async def test_invitar_desde_a_una_cuenta_de_b_no_trae_nada_de_b():
    app, conn, a, b, en_b = _app_dos_negocios()
    r = await _invitar(app, tenant=a)
    assert r.status_code == 201
    nuevo = uuid.UUID(r.json()["tenant_user_id"])
    conn.usar(a)
    conn.staff[nuevo] = {**conn.filas_de[b][en_b], "id": nuevo, "permission_keys": [], "invitacion_pendiente": True}
    conn.identidades[nuevo] = {"email": EMAIL, "nombre": "Ana Pérez"}
    lista = await http(app).get("/staff", headers=_h(tenant=a))
    assert lista.status_code == 200
    assert [f["id"] for f in lista.json()["staff"]] == [str(nuevo)]
    assert lista.json()["staff"][0]["invitacion_pendiente"] is True
    for texto in (r.text, lista.text):
        assert "Nombre en B" not in texto and str(en_b) not in texto and str(b) not in texto


async def test_desactivar_en_a_no_cambia_el_acceso_en_b():
    app, conn, a, b, en_b = _app_dos_negocios()
    conn.usar(a)
    en_a = conn.agregar()
    r = await http(app).post(f"/staff/{en_a}/desactivar", headers=_h(tenant=a))
    assert r.status_code == 200
    assert conn.filas_de[a][en_a]["is_active"] is False and conn.filas_de[b][en_b]["is_active"] is True
    # y desde A, el id de su fila en B es como uno inexistente
    for metodo, ruta, cuerpo in (
        ("post", f"/staff/{en_b}/desactivar", None),
        ("put", f"/staff/{en_b}/owner", {"is_owner": True}),
        ("put", f"/staff/{en_b}/permisos", {"permission_keys": []}),
    ):
        r = await http(app).request(metodo.upper(), ruta, json=cuerpo, headers=_h(tenant=a))
        assert r.status_code == 404
    assert conn.filas_de[b][en_b]["permission_keys"] == ["manage_staff"]


# --- aceptar la invitación ----------------------------------------------------------------------------------------


def _cookie(**claims):
    claims = {"user_id": CUENTA, "tiene_negocio": False, **claims}
    return {"Cookie": "__Host-dash_acceso=" + token(**claims), "Origin": ORIGEN}


async def _aceptar(app, tenant_user_id, headers):
    return await http(app).post(f"/auth/invitaciones/{tenant_user_id}/aceptar", headers=headers)


async def test_una_cuenta_sin_ningun_negocio_acepta_su_invitacion_y_queda_auditada_en_ese_negocio():
    app, _, pool = app_de_prueba()
    invitacion = uuid.uuid4()
    pool.conn.invitaciones_pendientes = {invitacion}
    r = await _aceptar(app, invitacion, _cookie())
    assert r.status_code == 200, r.text
    negocio = uuid.UUID(r.json()["tenant_id"])
    [fila] = pool.conn.auditoria
    assert fila[0] == "staff_invitation_accepted" and fila[2] == invitacion
    # el contexto del negocio de la fila se fija antes de escribir el audit
    antes = [args for sql, args in pool.conn.ejecutado if "app.current_tenant_id" in sql]
    assert any(str(negocio) in map(str, args) for args in antes)


async def test_aceptar_siendo_ya_parte_lo_dice_y_no_vuelve_a_auditar():
    app, _, pool = app_de_prueba()
    invitacion = uuid.uuid4()
    pool.conn.invitaciones_aceptadas = {invitacion}
    r = await _aceptar(app, invitacion, _cookie())
    assert r.status_code == 200, r.text
    assert r.json()["ya_era_parte"] is True
    assert pool.conn.auditoria == []


async def test_aceptar_por_primera_vez_no_dice_que_ya_era_parte():
    app, _, pool = app_de_prueba()
    invitacion = uuid.uuid4()
    pool.conn.invitaciones_pendientes = {invitacion}
    assert (await _aceptar(app, invitacion, _cookie())).json()["ya_era_parte"] is False


async def test_la_aceptacion_usa_la_cuenta_de_la_sesion():
    app, _, pool = app_de_prueba()
    invitacion = uuid.uuid4()
    pool.conn.invitaciones_pendientes = {invitacion}
    await _aceptar(app, invitacion, _cookie())
    actor = [args for sql, args in pool.conn.ejecutado if "app.current_actor_id" in sql]
    assert actor and str(CUENTA) in map(str, actor[0])


async def test_una_invitacion_ajena_o_inexistente_es_404_y_no_escribe_nada():
    app, _, pool = app_de_prueba()
    r = await _aceptar(app, uuid.uuid4(), _cookie())
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "invitacion_no_encontrada"
    assert pool.conn.auditoria == []


async def test_aceptar_sin_sesion_es_401_y_sin_origen_403():
    app, _, pool = app_de_prueba()
    invitacion = uuid.uuid4()
    pool.conn.invitaciones_pendientes = {invitacion}
    assert (await _aceptar(app, invitacion, {"Origin": ORIGEN})).status_code == 401
    sin_origen = {"Cookie": _cookie()["Cookie"]}
    assert (await _aceptar(app, invitacion, sin_origen)).status_code == 403
    assert pool.conn.auditoria == []


async def test_una_cuenta_con_segundo_factor_acepta_solo_con_aal2():
    app, _, pool = app_de_prueba()
    invitacion = uuid.uuid4()
    pool.conn.invitaciones_pendientes = {invitacion}
    r = await _aceptar(app, invitacion, _cookie(has_mfa=True))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "mfa_requerida"
    assert (await _aceptar(app, invitacion, _cookie(has_mfa=True, aal="aal2"))).status_code == 200
