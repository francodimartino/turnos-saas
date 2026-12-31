"""Eventos de seguridad del dashboard-backend: cuáles emite, que cada hecho da un solo evento, que un cambio solo deja
su evento si se confirmó y que ninguno lleva datos personales. Las respuestas HTTP son las de siempre. La base es la
conexión falsa; el catálogo y el formato están en `turnos_observabilidad`."""

import json
import re
import secrets
import uuid

import asyncpg
import httpx
import pytest
from platform_auth import ErrorInvitacion
from turnos_observabilidad import ActorEvento, TipoIdentidad, actor_id_de
from turnos_observabilidad.testing import apariciones, capturar_eventos, sin_datos_personales
from turnos_proteccion_login import LimitesLogin, VerificadorTurnstile
from turnos_sesion import eventos as eventos_sesion

from dashboard_backend.tests.soporte import ORIGEN, app_de_prueba, config_prueba, http, sesion_json, token
from dashboard_backend.tests.soporte_staff import AuthAdminSimulado, app_staff
from dashboard_backend.tests.test_staff_unitario import _como, _h

TENANT = uuid.uuid4()
USUARIO = uuid.uuid4()
FACTOR = str(uuid.uuid4())
EMAIL = "ana.perez@ejemplo.test"
CLAVE_USUARIO = "Aa1!" + secrets.token_urlsafe(12)
ORIGEN_H = {"Origin": ORIGEN}
IP = "127.0.0.1"  # la del cliente de prueba de httpx
_RECURSO_SESION = "sesion"


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


def _sin_datos(evento: dict) -> None:
    sin_datos_personales(evento, EMAIL, "ana.perez", CLAVE_USUARIO, IP)


def _todos_sin_datos(eventos) -> None:
    for e in eventos.todos():
        _sin_datos(e)


def _login(cliente, email=EMAIL, **extra):
    return cliente.post("/auth/login", json={"email": email, "password": CLAVE_USUARIO, **extra}, headers=ORIGEN_H)


def _ok(sb, **claims):
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(user_id=USUARIO, tenant_id=TENANT, **claims)))


def _mal(sb):
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})


def _config_con_limites(por_ip=100, por_email=100):
    return config_prueba(login_limites=LimitesLogin(por_ip=por_ip, por_email=por_email, ventana_seg=900))


def _turnstile(exito=True, estado=200):
    def atender(request: httpx.Request) -> httpx.Response:
        return httpx.Response(estado, json={"success": exito, "action": "login"})

    return VerificadorTurnstile("turnstile-" + secrets.token_urlsafe(8), transport=httpx.MockTransport(atender))


# --- login ---------------------------------------------------------------------------------------------------------


async def test_el_login_correcto_emite_un_solo_login_ok_con_el_id_del_usuario_como_actor(eventos):
    app, sb, _ = app_de_prueba()
    _ok(sb)
    r = await _login(http(app))
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "login_ok" and evento["resultado"] == "ok" and evento["recurso"] == _RECURSO_SESION
    assert evento["motivo"] == "listo" and evento.get("tenant_id") is None  # todavía no eligió negocio
    # El actor es el id del usuario de Auth (no el email) y la IP va seudonimizada.
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO)) and evento[
        "actor_id"
    ] != actor_id_de(ActorEvento(TipoIdentidad.EMAIL, EMAIL))
    assert evento["huella_ip"] is not None and uuid.UUID(evento["request_id"])
    _sin_datos(evento)


async def test_el_login_que_pide_segundo_factor_deja_el_siguiente_paso_como_motivo(eventos):
    app, sb, _ = app_de_prueba()
    sb.responder(
        "POST",
        "/auth/v1/token",
        200,
        sesion_json(
            access=token(user_id=USUARIO, tenant_id=TENANT, is_owner=True),
            factores=[{"id": FACTOR, "factor_type": "totp", "status": "verified"}],
        ),
    )
    assert (await _login(http(app))).status_code == 200
    [evento] = eventos.de("login_ok")
    assert evento["motivo"] == "verificar_mfa"


async def test_las_credenciales_incorrectas_emiten_un_login_fallido_con_el_email_seudonimizado(eventos):
    app, sb, _ = app_de_prueba()
    _mal(sb)
    r = await _login(http(app), email="  Ana.Perez@Ejemplo.test ")
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "credenciales_invalidas"
    [evento] = eventos.todos()
    assert evento["evento"] == "login_fallido" and evento["resultado"] == "fallido"
    assert evento["motivo"] == "credenciales_invalidas" and evento["tenant_id"] is None
    # Todavía no hay usuario: el actor es el email normalizado, siempre seudonimizado.
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.EMAIL, EMAIL))
    _sin_datos(evento)


async def test_una_cuenta_sin_negocio_emite_login_fallido_con_el_id_del_usuario(eventos):
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 200, sesion_json(access=token(user_id=USUARIO, tenant_id=None)))
    r = await _login(http(app))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "sin_acceso_dashboard"
    assert eventos.tipos() == ["login_fallido"]
    [evento] = eventos.todos()
    assert evento["motivo"] == "sin_acceso_dashboard" and evento["actor_id"] == actor_id_de(
        ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO)
    )
    _sin_datos(evento)


async def test_agotar_el_limite_por_ip_emite_login_fallido_sin_actor(eventos):
    app, sb, _ = app_de_prueba(config=_config_con_limites(por_ip=2))
    _mal(sb)
    cliente = http(app)
    estados = [(await _login(cliente)).status_code for _ in range(4)]
    assert estados == [401, 401, 429, 429]
    limites = [e for e in eventos.de("login_fallido") if e["motivo"] == "limite_ip"]
    assert len(limites) == 2 and all(e["actor_id"] is None and e["huella_ip"] for e in limites)
    _todos_sin_datos(eventos)


async def test_agotar_el_limite_por_email_emite_login_fallido_con_el_email_seudonimizado(eventos):
    app, sb, _ = app_de_prueba(config=_config_con_limites(por_email=2))
    _mal(sb)
    cliente = http(app)
    estados = [(await _login(cliente)).status_code for _ in range(3)]
    assert estados == [401, 401, 429]
    [limite] = [e for e in eventos.de("login_fallido") if e["motivo"] == "limite_email"]
    assert limite["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.EMAIL, EMAIL))
    _todos_sin_datos(eventos)


async def test_un_turnstile_invalido_emite_login_fallido(eventos):
    app, sb, _ = app_de_prueba(verificador_turnstile=_turnstile(exito=False))
    _ok(sb)
    r = await _login(http(app), turnstile_token="malo")
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "turnstile_invalido"
    [evento] = eventos.todos()
    assert evento["evento"] == "login_fallido" and evento["motivo"] == "turnstile_invalido"
    assert sb.llamadas == []


async def test_turnstile_caido_emite_fallo_de_integracion_y_no_un_login_fallido(eventos):
    app, sb, _ = app_de_prueba(verificador_turnstile=_turnstile(estado=500))
    r = await _login(http(app), turnstile_token="x")
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "turnstile"
    assert evento["motivo"] == "no_disponible"


async def test_supabase_caido_emite_un_solo_fallo_de_integracion(eventos):
    app, sb, _ = app_de_prueba()
    sb.fallar_red("POST", "/auth/v1/token")
    r = await _login(http(app))
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "supabase_auth"
    assert evento["actor_id"] is None


# --- segundo factor e invitación -----------------------------------------------------------------------------------


async def test_el_codigo_totp_incorrecto_emite_mfa_fallido_con_el_actor(eventos):
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 400, {"error_code": "mfa_verification_failed"})
    aal1 = token(user_id=USUARIO, tenant_id=TENANT, is_owner=True, aal="aal1")
    r = await http(app).post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "654321"},
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"},
    )
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "codigo_mfa_invalido"
    [evento] = eventos.todos()
    assert evento["evento"] == "mfa_fallido" and evento["resultado"] == "fallido" and evento["recurso"] == "mfa"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO)) and evento[
        "tenant_id"
    ] == str(TENANT)
    assert apariciones("654321", evento) == []
    _sin_datos(evento)


async def test_el_segundo_factor_correcto_emite_login_ok_de_la_mfa(eventos):
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    aal1 = token(user_id=USUARIO, tenant_id=TENANT, is_owner=True, aal="aal1")
    aal2 = token(user_id=USUARIO, tenant_id=TENANT, is_owner=True, aal="aal2")
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=aal2))
    r = await http(app).post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "123456"},
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"},
    )
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "login_ok" and evento["recurso"] == "mfa"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO))


async def test_agotar_el_limite_de_la_mfa_emite_mfa_fallido(eventos):
    app, sb, _ = app_de_prueba(config=_config_con_limites(por_ip=1))
    aal1 = token(user_id=USUARIO, tenant_id=TENANT, is_owner=True, aal="aal1")
    cuerpo = {"factor_id": FACTOR, "codigo": "123456"}
    cabeceras = {**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"}
    cliente = http(app)
    await cliente.post("/auth/mfa/verificar", json=cuerpo, headers=cabeceras)
    r = await cliente.post("/auth/mfa/verificar", json=cuerpo, headers=cabeceras)
    assert r.status_code == 429
    [evento] = [e for e in eventos.de("mfa_fallido") if e["motivo"] == "limite_ip"]
    assert evento["actor_id"] is None and evento["huella_ip"]


async def test_aceptar_una_invitacion_emite_login_ok_de_la_invitacion(eventos):
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/verify", 200, sesion_json(access=token(user_id=USUARIO, tenant_id=TENANT)))
    sb.responder("PUT", "/auth/v1/user", 200, {"id": str(USUARIO)})
    r = await http(app).post(
        "/auth/invitacion/aceptar",
        json={"token_hash": "hash-" + secrets.token_urlsafe(8), "password": CLAVE_USUARIO},
        headers=ORIGEN_H,
    )
    assert r.status_code == 200, r.text
    [evento] = eventos.todos()
    assert evento["evento"] == "login_ok" and evento["recurso"] == "invitacion"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO))


# --- acceso_denegado -----------------------------------------------------------------------------------------------


async def test_un_pedido_sin_sesion_emite_acceso_denegado_sin_actor(eventos):
    app, _ = app_staff()
    r = await http(app).get("/staff")
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "no_autenticado"
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["resultado"] == "denegado"
    assert evento["recurso"] == _RECURSO_SESION and evento["motivo"] == "no_autenticado"
    assert evento["actor_id"] is None and evento["tenant_id"] is None
    _sin_datos(evento)


async def test_un_token_vencido_emite_acceso_denegado_sin_actor(eventos):
    app, _ = app_staff()
    vencido = token(user_id=USUARIO, tenant_id=TENANT, exp=-60)
    r = await http(app).get("/staff", headers={"Cookie": f"__Host-dash_acceso={vencido}"})
    assert r.status_code == 401
    [evento] = eventos.todos()
    assert evento["actor_id"] is None and evento["motivo"] == r.json()["detail"]["codigo"]


async def test_un_permiso_que_falta_emite_acceso_denegado_con_el_actor_y_el_negocio(eventos):
    app, conn = app_staff()
    _como(conn, owner=False, tiene_permiso=False)
    r = await http(app).get("/staff", headers=_h(owner=False, escribe=False))
    assert r.status_code == 403
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["recurso"] == "staff"
    assert evento["motivo"] == r.json()["detail"]["codigo"]
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO_STAFF)) and evento[
        "tenant_id"
    ] == str(TENANT_STAFF)
    _sin_datos(evento)


async def test_un_recurso_ajeno_o_inexistente_es_404_y_emite_acceso_denegado_con_el_recurso(eventos):
    app, conn = app_staff()
    _como(conn, owner=True)
    ajeno = uuid.uuid4()
    r = await http(app).put(f"/staff/{ajeno}/owner", json={"is_owner": True}, headers=_h(owner=True))
    # La respuesta es la de siempre: no distingue un recurso de otro negocio de uno que no existe.
    assert r.status_code == 404
    assert r.json() == {"detail": {"codigo": "no_encontrado", "mensaje": "La persona del equipo no existe."}}
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["resultado"] == "denegado"
    assert evento["recurso"] == f"staff:{ajeno}" and evento["motivo"] == "recurso_ajeno_o_inexistente"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO_STAFF)) and evento[
        "tenant_id"
    ] == str(TENANT_STAFF)
    _sin_datos(evento)


async def test_un_id_que_no_es_uuid_no_hace_caer_el_evento_ni_cambia_la_respuesta(eventos):
    app, conn = app_staff()
    _como(conn, owner=True)
    r = await http(app).put("/staff/no-es-un-uuid/owner", json={"is_owner": True}, headers=_h(owner=True))
    assert r.status_code == 422
    assert eventos.todos() == []  # un 422 de validación no es un acceso denegado


async def test_una_ruta_inexistente_y_un_metodo_no_permitido_no_emiten_eventos(eventos):
    app, _ = app_staff()
    assert (await http(app).get("/no-existe")).status_code == 404
    assert (await http(app).delete("/staff", headers=ORIGEN_H)).status_code == 405
    assert eventos.todos() == []


async def test_cada_rechazo_emite_un_unico_evento_aunque_se_repita(eventos):
    app, conn = app_staff()
    _como(conn, owner=True)
    for _ in range(3):
        await http(app).put(f"/staff/{uuid.uuid4()}/owner", json={"is_owner": True}, headers=_h(owner=True))
    assert eventos.tipos() == ["acceso_denegado"] * 3
    assert len({e["request_id"] for e in eventos.todos()}) == 3


# --- staff: cambio_permisos y baja_staff ---------------------------------------------------------------------------

USUARIO_STAFF = uuid.UUID(int=0)  # se reemplaza abajo por el que usa `_h` de los tests de staff
TENANT_STAFF = uuid.UUID(int=0)


def _identidad_de_staff():
    from dashboard_backend.tests import test_staff_unitario as t

    return t.YO, t.TENANT


USUARIO_STAFF, TENANT_STAFF = _identidad_de_staff()


async def test_cambiar_permisos_emite_un_evento_con_la_persona_y_el_negocio(eventos):
    app, conn = app_staff()
    destino = conn.agregar(permisos=("view_bookings",))
    _como(conn, owner=True)
    r = await http(app).put(
        f"/staff/{destino}/permisos", json={"permission_keys": ["view_bookings", "edit_prices"]}, headers=_h(owner=True)
    )
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "cambio_permisos" and evento["resultado"] == "ok"
    assert evento["recurso"] == f"staff:{destino}" and evento["motivo"] == "permisos_cambiados"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO_STAFF)) and evento[
        "tenant_id"
    ] == str(TENANT_STAFF)
    _sin_datos(evento)


async def test_repetir_los_mismos_permisos_no_emite_nada(eventos):
    app, conn = app_staff()
    destino = conn.agregar(permisos=("view_bookings",))
    _como(conn, owner=True)
    r = await http(app).put(
        f"/staff/{destino}/permisos", json={"permission_keys": ["view_bookings"]}, headers=_h(owner=True)
    )
    assert r.status_code == 200
    assert eventos.todos() == []


async def test_un_cambio_rechazado_o_invalido_no_emite_cambio_permisos(eventos):
    app, conn = app_staff()
    destino = conn.agregar(permisos=("view_bookings",))
    _como(conn, owner=True)
    r = await http(app).put(
        f"/staff/{destino}/permisos", json={"permission_keys": ["no_existe"]}, headers=_h(owner=True)
    )
    assert r.status_code == 422
    conn.sin_destinatario = True
    r = await http(app).put(f"/staff/{destino}/permisos", json={"permission_keys": []}, headers=_h(owner=True))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "sin_destinatario_de_avisos"
    assert eventos.de("cambio_permisos") == []


@pytest.mark.parametrize(
    ("es_owner", "motivo"), [(True, "owner_otorgado"), (False, "owner_revocado")], ids=["otorga", "revoca"]
)
async def test_dar_o_quitar_owner_emite_cambio_permisos(eventos, es_owner, motivo):
    app, conn = app_staff()
    destino = conn.agregar(is_owner=not es_owner)
    _como(conn, owner=True)
    r = await http(app).put(f"/staff/{destino}/owner", json={"is_owner": es_owner}, headers=_h(owner=True))
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "cambio_permisos" and evento["motivo"] == motivo
    # Pedir lo que ya está no cambia nada ni emite nada.
    await http(app).put(f"/staff/{destino}/owner", json={"is_owner": es_owner}, headers=_h(owner=True))
    assert len(eventos.todos()) == 1


async def test_desactivar_emite_baja_staff_y_reactivar_emite_cambio_permisos(eventos):
    app, conn = app_staff()
    destino = conn.agregar()
    _como(conn, owner=True)
    assert (await http(app).post(f"/staff/{destino}/desactivar", headers=_h(owner=True))).status_code == 200
    assert (await http(app).post(f"/staff/{destino}/desactivar", headers=_h(owner=True))).status_code == 200
    assert (await http(app).post(f"/staff/{destino}/reactivar", headers=_h(owner=True))).status_code == 200
    assert eventos.tipos() == ["baja_staff", "cambio_permisos"]
    baja, alta = eventos.todos()
    assert baja["motivo"] == "staff_desactivado" and baja["recurso"] == f"staff:{destino}"
    assert alta["motivo"] == "staff_reactivado"
    _todos_sin_datos(eventos)


async def test_desactivar_al_ultimo_owner_es_409_y_no_emite_baja_staff(eventos):
    app, conn = app_staff()
    destino = conn.agregar(is_owner=True)
    _como(conn, owner=True)
    conn.ultimo_owner = True
    r = await http(app).post(f"/staff/{destino}/desactivar", headers=_h(owner=True))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "ultimo_owner"
    assert eventos.de("baja_staff") == []


async def test_si_el_commit_falla_no_queda_el_evento_del_cambio(eventos):
    app, conn = app_staff()
    destino = conn.agregar(is_owner=False)
    _como(conn, owner=True)
    ejecutar = conn.execute

    async def execute(sql, *args):
        if sql == "COMMIT":
            raise asyncpg.PostgresConnectionError("se cortó")
        return await ejecutar(sql, *args)

    conn.execute = execute
    r = await http(app).put(f"/staff/{destino}/owner", json={"is_owner": True}, headers=_h(owner=True))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "resultado_incierto"
    # No hay `cambio_permisos`: no se sabe si se guardó. Sí queda el fallo de la base.
    assert eventos.tipos() == ["fallo_integracion"]
    assert eventos.todos()[0]["recurso"] == "base_de_datos" and eventos.todos()[0]["motivo"] == "resultado_incierto"


async def test_un_evento_que_falla_tras_el_commit_no_deshace_el_cambio(eventos, monkeypatch):
    from dashboard_backend import eventos as modulo

    def explota(*_a, **_k):
        raise RuntimeError("falla del evento")

    monkeypatch.setattr(modulo, "cambio_permisos", explota)
    app, conn = app_staff()
    destino = conn.agregar(permisos=("view_bookings",))
    _como(conn, owner=True)
    r = await http(app).put(f"/staff/{destino}/permisos", json={"permission_keys": []}, headers=_h(owner=True))
    assert r.status_code == 200 and conn.staff[destino]["permission_keys"] == []


# --- invitaciones ----------------------------------------------------------------------------------------------------


async def test_invitar_emite_cambio_permisos_de_la_invitacion(eventos):
    app, conn = app_staff(cliente_admin=AuthAdminSimulado())
    _como(conn, owner=True)
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": "nuevo@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": ["view_bookings"]},
        headers=_h(owner=True),
    )
    assert r.status_code == 201
    [evento] = eventos.todos()
    assert evento["evento"] == "cambio_permisos" and evento["motivo"] == "invitacion"
    assert evento["recurso"] == f"staff:{r.json()['tenant_user_id']}"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO_STAFF))
    _todos_sin_datos(eventos)
    assert "ejemplo.invalid" not in str(evento) and "Ana" not in str(evento)


@pytest.mark.parametrize(("reintentable", "motivo"), [(True, "invitacion_no_enviada"), (False, "invitacion_rechazada")])
async def test_una_invitacion_que_la_api_no_acepta_emite_fallo_de_integracion(eventos, reintentable, motivo):
    admin = AuthAdminSimulado(error=ErrorInvitacion("detalle interno", reintentable=reintentable))
    app, conn = app_staff(cliente_admin=admin)
    _como(conn, owner=True)
    r = await http(app).post(
        "/staff/invitaciones",
        json={"email": "a@ejemplo.invalid", "nombre": "Ana Pérez", "permission_keys": []},
        headers=_h(owner=True),
    )
    assert r.status_code in (502, 503)
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "auth_admin"
    assert evento["motivo"] == motivo and evento["tenant_id"] == str(TENANT_STAFF)


# --- borrado de datos ------------------------------------------------------------------------------------------------


async def test_anonimizar_un_cliente_emite_borrado_datos_despues_del_commit(eventos):
    from dashboard_backend.tests.soporte_clientes import CalendarioSimulado, app_clientes
    from dashboard_backend.tests.test_clientes_unitario import STAFF, _cliente_con_eventos
    from dashboard_backend.tests.test_clientes_unitario import TENANT as TENANT_CLIENTES
    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    app, conn, _ = app_clientes(servicio=CalendarioSimulado)
    cid = _cliente_con_eventos(conn)
    r = await http(app).post(f"/clientes/{cid}/anonimizar", headers=_h_clientes(escribe=True, aal="aal2", totp_hace=0))
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "borrado_datos" and evento["resultado"] == "ok"
    assert evento["recurso"] == f"cliente:{cid}" and evento["motivo"] == "anonimizacion"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, STAFF)) and evento[
        "tenant_id"
    ] == str(TENANT_CLIENTES)
    _sin_datos(evento)


async def test_anonimizar_un_cliente_ajeno_emite_acceso_denegado_y_no_borrado_datos(eventos):
    from dashboard_backend.tests.soporte_clientes import app_clientes
    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    app, _conn, _ = app_clientes()
    ajeno = uuid.uuid4()
    r = await http(app).post(
        f"/clientes/{ajeno}/anonimizar", headers=_h_clientes(escribe=True, aal="aal2", totp_hace=0)
    )
    assert r.status_code == 404
    assert eventos.tipos() == ["acceso_denegado"]
    assert eventos.todos()[0]["recurso"] == f"clientes:{ajeno}"


# --- lectura de clientes ---------------------------------------------------------------------------------------------


async def test_abrir_la_ficha_de_un_cliente_emite_lectura_cliente(eventos):
    from dashboard_backend.tests.soporte_clientes import app_clientes
    from dashboard_backend.tests.test_clientes_unitario import STAFF, _cliente_con_eventos
    from dashboard_backend.tests.test_clientes_unitario import TENANT as TENANT_CLIENTES
    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    app, conn, _ = app_clientes()
    cid = _cliente_con_eventos(conn)
    r = await http(app).get(f"/clientes/{cid}", headers=_h_clientes())
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "lectura_cliente" and evento["resultado"] == "ok"
    assert evento["recurso"] == f"cliente:{cid}" and evento["motivo"] is None
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, STAFF)) and evento[
        "tenant_id"
    ] == str(TENANT_CLIENTES)
    _sin_datos(evento)


async def test_la_ficha_de_un_cliente_ajeno_no_emite_lectura_cliente(eventos):
    from dashboard_backend.tests.soporte_clientes import app_clientes
    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    app, _conn, _ = app_clientes()
    r = await http(app).get(f"/clientes/{uuid.uuid4()}", headers=_h_clientes())
    assert r.status_code == 404
    assert eventos.de("lectura_cliente") == []


# --- fallos de integración -------------------------------------------------------------------------------------------


async def test_la_base_caida_emite_un_fallo_de_integracion_y_responde_503(eventos):
    app, conn = app_staff()
    _como(conn, owner=True)

    async def cae(*_a, **_k):
        raise asyncpg.PostgresConnectionError("se cortó")

    conn.fetch = cae
    r = await http(app).get("/staff", headers=_h(owner=True, escribe=False))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "servicio_no_disponible"
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "base_de_datos"
    assert evento["motivo"] == "no_disponible"


async def test_un_conflicto_de_concurrencia_no_es_un_fallo_de_integracion(eventos):
    app, conn = app_staff()
    destino = conn.agregar(permisos=("view_bookings",))
    _como(conn, owner=True)

    async def conflicto(*_a, **_k):
        raise asyncpg.SerializationError("conflicto")

    conn.fetch = conflicto
    r = await http(app).put(f"/staff/{destino}/permisos", json={"permission_keys": []}, headers=_h(owner=True))
    assert r.status_code == 409
    assert eventos.todos() == []


@pytest.mark.parametrize(
    ("google", "motivo", "recurso"),
    [("red", "no_disponible", "google_calendar"), ("rechazo", "google_rechazo", "google_calendar")],
)
async def test_las_fallas_de_google_calendar_emiten_fallo_de_integracion(eventos, google, motivo, recurso):
    from dashboard_backend.tests import test_calendar_unitario as t
    from dashboard_backend.tests.soporte_calendar import GoogleSimulado, app_calendar

    simulado = GoogleSimulado(red=True) if google == "red" else GoogleSimulado(estado=500, cuerpo={"error": "x"})
    app, conn, simulado = app_calendar(google=simulado)
    prof = conn.agregar_profesional(t.TENANT, vinculado_a=t.YO)
    t._como(conn)
    r = await http(app).post(
        "/calendar/callback", json={"code": "c", "state": simulado.state_de(t.TENANT, prof, t.YO)}, headers=t._h()
    )
    assert r.status_code in (502, 503)
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == recurso and evento["motivo"] == motivo
    assert evento["tenant_id"] == str(t.TENANT)


async def test_un_state_invalido_de_calendar_no_es_un_fallo_de_integracion(eventos):
    from dashboard_backend.tests import test_calendar_unitario as t
    from dashboard_backend.tests.soporte_calendar import app_calendar

    app, conn, _ = app_calendar()
    t._como(conn)
    r = await http(app).post("/calendar/callback", json={"code": "c", "state": "roto"}, headers=t._h())
    assert r.status_code == 400
    assert eventos.de("fallo_integracion") == []


async def test_el_almacenamiento_caido_emite_fallo_de_integracion(eventos):
    from dashboard_backend.tests.test_marca_unitario import PNG, _app_con, _responder
    from dashboard_backend.tests.test_marca_unitario import TENANT as TENANT_MARCA

    e = _app_con(_responder(500))
    r = await e.pedir("POST", "/local/logo", contenido=PNG)
    assert r.status_code == 503
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "almacenamiento"
    assert evento["tenant_id"] == str(TENANT_MARCA)


# --- la comprobación misma y los bordes del helper ---------------------------------------------------------------


def test_la_comprobacion_falla_si_un_evento_lleva_un_dato_personal():
    base = {
        "evento": "login_ok",
        "actor_id": None,
        "tenant_id": None,
        "recurso": "sesion",
        "resultado": "ok",
        "request_id": None,
        "huella_ip": None,
        "motivo": None,
    }
    for dato in (EMAIL, IP, "2001:db8:0:0:0:0:0:7a3", "+54 9 11 5555-0123"):
        with pytest.raises(AssertionError):
            _sin_datos({**base, "motivo": dato})


@pytest.mark.parametrize(
    ("estado", "detalle"),
    [
        (401, "texto suelto"),  # un detalle que no es un código
        (401, {"mensaje": "sin código"}),
        (401, {"codigo": 5}),
        (429, {"codigo": "demasiados_intentos"}),  # no es un acceso denegado
        (500, {"codigo": "error"}),
        (404, None),
    ],
)
def test_solo_los_401_403_y_404_con_codigo_propio_son_accesos_denegados(eventos, estado, detalle):
    class _Pedido:
        class app:  # noqa: N801 - doble mínimo de `Request`
            class state:  # noqa: N801
                pass

        headers: dict = {}
        scope: dict = {}
        path_params: dict = {}
        client = None

    eventos_sesion.acceso_denegado_de_pedido(_Pedido(), estado, detalle, incluir_404=True)
    assert eventos.todos() == []


def test_el_404_no_cuenta_si_el_backend_no_lo_pide(eventos):
    class _Pedido:
        class app:  # noqa: N801
            class state:  # noqa: N801
                pass

        headers: dict = {}
        scope: dict = {}
        path_params: dict = {}
        client = None

    detalle = {"codigo": "no_encontrado", "mensaje": "x"}
    eventos_sesion.acceso_denegado_de_pedido(_Pedido(), 404, detalle, incluir_404=False)
    assert eventos.todos() == []
    eventos_sesion.acceso_denegado_de_pedido(_Pedido(), 404, detalle, incluir_404=True)
    assert eventos.tipos() == ["acceso_denegado"]


# --- bordes: concurrencia, valores extremos y la clave del servicio ------------------------------------------


async def test_pedidos_rechazados_a_la_vez_emiten_cada_uno_su_evento_con_su_request_id(eventos):
    import asyncio

    app, _ = app_staff()
    cliente = http(app)
    respuestas = await asyncio.gather(*(cliente.get("/staff") for _ in range(30)))
    assert {r.status_code for r in respuestas} == {401}
    todos = eventos.todos()
    assert len(todos) == 30 and {e["evento"] for e in todos} == {"acceso_denegado"}
    assert len({e["request_id"] for e in todos}) == 30


async def test_un_email_en_el_largo_maximo_igual_deja_su_login_fallido(eventos):
    app, sb, _ = app_de_prueba()
    _mal(sb)
    email = "a" * (254 - len("@ejemplo.test")) + "@ejemplo.test"
    r = await _login(http(app), email=email)
    assert r.status_code == 401
    [evento] = eventos.todos()
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.EMAIL, email))


async def test_el_seudonimo_es_estable_con_la_misma_clave_y_cambia_con_otra(eventos):
    clave = secrets.token_urlsafe(32)
    for _ in range(2):
        app, sb, _ = app_de_prueba(config=config_prueba(clave_hmac=clave))
        _ok(sb)
        await _login(http(app))
    a, b = eventos.de("login_ok")
    assert a["actor_id"] == b["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO))
    app, sb, _ = app_de_prueba(config=config_prueba(clave_hmac=secrets.token_urlsafe(32)))
    _ok(sb)
    await _login(http(app))
    assert eventos.de("login_ok")[-1]["actor_id"] != a["actor_id"]


def test_la_config_exige_la_clave_de_los_eventos_en_produccion_y_su_largo_minimo():
    from turnos_config import ConfigInvalida

    from dashboard_backend.config import Config
    from dashboard_backend.tests.test_sesion_duracion_unitario import _ENTORNO

    produccion = {
        **_ENTORNO,
        "RENDER": "true",
        "TURNSTILE_SECRET_KEY": "0x-prueba",
        "SESION_ACTIVIDAD_CLAVE": secrets.token_urlsafe(32),
    }
    with pytest.raises(ConfigInvalida, match="DASHBOARD_CLAVE_HMAC"):
        Config.desde_entorno(produccion)
    with pytest.raises(ConfigInvalida, match="DASHBOARD_CLAVE_HMAC"):
        Config.desde_entorno({**produccion, "DASHBOARD_CLAVE_HMAC": "corta"})
    clave = secrets.token_urlsafe(32)
    assert Config.desde_entorno({**produccion, "DASHBOARD_CLAVE_HMAC": clave}).clave_hmac == clave
    assert "DASHBOARD_CLAVE_HMAC" not in repr(Config.desde_entorno({**produccion, "DASHBOARD_CLAVE_HMAC": clave}))
    # En desarrollo, sin la variable, cada proceso genera la suya.
    assert Config.desde_entorno(_ENTORNO).clave_hmac != Config.desde_entorno(_ENTORNO).clave_hmac


# --- el actor_id: el mismo usuario, el mismo seudónimo en el login y en el evento que sigue -----------------------


async def test_el_login_y_el_fallo_del_segundo_factor_del_mismo_usuario_comparten_actor_id(eventos):
    app, sb, pool = app_de_prueba()
    pool.conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    _ok(sb)
    cliente = http(app)
    assert (await _login(cliente)).status_code == 200
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 400, {"error_code": "mfa_verification_failed"})
    aal1 = token(user_id=USUARIO, tenant_id=TENANT, is_owner=True, aal="aal1")
    r = await cliente.post(
        "/auth/mfa/verificar",
        json={"factor_id": FACTOR, "codigo": "654321"},
        headers={**ORIGEN_H, "Cookie": f"__Host-dash_acceso={aal1}"},
    )
    assert r.status_code == 401
    [login] = eventos.de("login_ok")
    [fallo] = eventos.de("mfa_fallido")
    assert login["actor_id"] == fallo["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO))
    for evento in (login, fallo):
        assert re.fullmatch(r"[a-p]{16}", evento["actor_id"])
        sin_datos_personales(evento, EMAIL, str(USUARIO))
        assert str(USUARIO) not in json.dumps(evento)


async def test_un_usuario_distinto_tiene_otro_actor_id():
    otro = uuid.uuid4()
    uno = actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, USUARIO))
    assert uno != actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, otro))


# --- lectura masiva: el listado paginado cuenta ----------------------------------------------------------------------


def _alertas_de_lectura(umbral, notificadas):
    from turnos_observabilidad import alertas_seguridad as al

    detector = al.DetectorDeAlertas(notificador=notificadas.append, umbrales=al.Umbrales(clientes_distintos=umbral))
    return al.configurar_detector(detector)


def _app_con_fichas(cantidad, tenant=None):
    from dashboard_backend.tests.soporte_clientes import app_clientes
    from dashboard_backend.tests.test_clientes_unitario import TENANT as TENANT_CLIENTES

    app, conn, _ = app_clientes()
    ids = []
    for i in range(cantidad):
        fila = conn._fila(tenant_id=tenant or TENANT_CLIENTES, phone=None, name=f"Cliente {i}")
        conn.clientes[fila["id"]] = fila
        ids.append(str(fila["id"]))
    return app, conn, ids


async def test_cada_ficha_de_una_pagina_del_listado_emite_lectura_cliente(eventos):
    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    app, _conn, ids = _app_con_fichas(3)
    r = await http(app).get("/clientes", headers=_h_clientes())
    assert r.status_code == 200
    assert sorted(e["recurso"] for e in eventos.de("lectura_cliente")) == sorted(f"cliente:{i}" for i in ids)
    for e in eventos.todos():
        _sin_datos(e)


async def test_una_pagina_vacia_no_emite_lectura_cliente(eventos):
    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    app, _conn, _ids = _app_con_fichas(2)
    r = await http(app).get("/clientes?offset=50", headers=_h_clientes())
    assert r.status_code == 200 and r.json()["clientes"] == []
    assert eventos.de("lectura_cliente") == []


async def test_paginar_hasta_pasar_el_umbral_alerta_una_sola_vez():
    from turnos_observabilidad import alertas_seguridad as al

    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    notificadas: list = []
    anterior = _alertas_de_lectura(5, notificadas)
    try:
        app, _conn, _ids = _app_con_fichas(8)
        cliente = http(app)
        for offset in (0, 2, 4):
            r = await cliente.get(f"/clientes?limite=2&offset={offset}", headers=_h_clientes())
            assert r.status_code == 200
            assert len(notificadas) == (1 if offset == 4 else 0)
        [alerta] = notificadas
        assert alerta["alerta"] == al.LECTURA_MASIVA_DE_CLIENTES and alerta["umbral"] == 5
        assert set(alerta) == {"alerta", "tenant_id", "cantidad", "umbral", "ventana_seg", "actor_id"}
        sin_datos_personales_en_alerta = " ".join(str(v) for v in alerta.values())
        assert "Cliente" not in sin_datos_personales_en_alerta
    finally:
        al.configurar_detector(anterior)


async def test_repetir_la_misma_pagina_o_cambiar_el_filtro_no_cuenta_doble():
    from turnos_observabilidad import alertas_seguridad as al

    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    notificadas: list = []
    anterior = _alertas_de_lectura(5, notificadas)
    try:
        app, _conn, _ids = _app_con_fichas(4)
        cliente = http(app)
        for url in ("/clientes", "/clientes", "/clientes?busqueda=Cliente", "/clientes?limite=2"):
            assert (await cliente.get(url, headers=_h_clientes())).status_code == 200
        assert notificadas == []
    finally:
        al.configurar_detector(anterior)


async def test_el_listado_de_otro_negocio_no_suma_al_contador_de_este():
    from turnos_observabilidad import alertas_seguridad as al

    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    notificadas: list = []
    anterior = _alertas_de_lectura(5, notificadas)
    try:
        app, conn, _ids = _app_con_fichas(3)
        for _ in range(4):
            fila = conn._fila(tenant_id=uuid.uuid4(), name="Ajeno")
            conn.clientes[fila["id"]] = fila
        assert (await http(app).get("/clientes", headers=_h_clientes())).status_code == 200
        assert notificadas == []
    finally:
        al.configurar_detector(anterior)


async def test_pedidos_simultaneos_del_mismo_actor_dan_una_sola_alerta():
    import asyncio

    from turnos_observabilidad import alertas_seguridad as al

    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    notificadas: list = []
    anterior = _alertas_de_lectura(8, notificadas)
    try:
        app, _conn, _ids = _app_con_fichas(8)
        cliente = http(app)
        respuestas = await asyncio.gather(
            *(cliente.get(f"/clientes?limite=2&offset={o}", headers=_h_clientes()) for o in (0, 2, 4, 6))
        )
        assert [r.status_code for r in respuestas] == [200] * 4
        assert len(notificadas) == 1 and notificadas[0]["cantidad"] == 8
    finally:
        al.configurar_detector(anterior)


def test_hilos_simultaneos_del_mismo_actor_dan_una_sola_alerta():
    import threading

    from turnos_observabilidad import alertas_seguridad as al

    notificadas: list = []
    detector = al.DetectorDeAlertas(notificador=notificadas.append, umbrales=al.Umbrales(clientes_distintos=50))
    tenant, actor = str(uuid.uuid4()), "a" * 16

    def leer(desde):
        for i in range(desde, desde + 10):
            detector.observar(
                {"evento": "lectura_cliente", "tenant_id": tenant, "actor_id": actor, "recurso": f"cliente:{i:08d}"}
            )

    hilos = [threading.Thread(target=leer, args=(d,)) for d in range(0, 50, 10)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(notificadas) == 1


@pytest.mark.parametrize(
    ("fichas", "limite", "umbral", "alertas"),
    [(4, 50, 5, 0), (5, 50, 5, 1), (6, 50, 5, 1), (199, 200, 200, 0), (200, 200, 200, 1)],
)
async def test_el_borde_exacto_del_umbral_en_una_pagina(fichas, limite, umbral, alertas):
    from turnos_observabilidad import alertas_seguridad as al

    from dashboard_backend.tests.test_clientes_unitario import _h as _h_clientes

    notificadas: list = []
    anterior = _alertas_de_lectura(umbral, notificadas)
    try:
        app, _conn, _ids = _app_con_fichas(fichas)
        r = await http(app).get(f"/clientes?limite={limite}", headers=_h_clientes())
        assert r.status_code == 200 and len(r.json()["clientes"]) == min(fichas, limite)
        assert len(notificadas) == alertas
    finally:
        al.configurar_detector(anterior)


def test_el_contador_no_mezcla_dos_negocios_con_el_mismo_actor():
    from turnos_observabilidad import alertas_seguridad as al

    notificadas: list = []
    detector = al.DetectorDeAlertas(notificador=notificadas.append, umbrales=al.Umbrales(clientes_distintos=4))
    negocio_a, negocio_b, actor = str(uuid.uuid4()), str(uuid.uuid4()), "b" * 16

    def leer(tenant, n):
        detector.observar(
            {"evento": "lectura_cliente", "tenant_id": tenant, "actor_id": actor, "recurso": f"cliente:{n:08d}"}
        )

    for n in range(3):
        leer(negocio_a, n)
        leer(negocio_b, 100 + n)
    assert notificadas == []
    leer(negocio_a, 3)
    [alerta] = notificadas
    assert alerta["tenant_id"] == negocio_a and alerta["actor_id"] == actor


# --- lectura de clientes al abrir turnos -----------------------------------------------------------------------------


def _app_con_turnos():
    """App de turnos y una función que abre el detalle de un turno de la ficha que se le pasa."""
    from dashboard_backend.tests.soporte_turnos import app_turnos, fila_turno
    from dashboard_backend.tests.test_turnos_unitario import TENANT as TENANT_TURNOS
    from dashboard_backend.tests.test_turnos_unitario import _h as _h_turnos

    app, conn, _, _ = app_turnos()
    cliente_http = http(app)

    async def abrir(cliente_id):
        turno_id = uuid.uuid4()
        conn.detalle = fila_turno(TENANT_TURNOS, id=turno_id, end_customer_id=cliente_id, status="confirmed")
        return await cliente_http.get(f"/turnos/{turno_id}", headers=_h_turnos(escribe=False))

    return app, conn, abrir


async def test_abrir_el_detalle_de_un_turno_emite_lectura_cliente(eventos):
    from dashboard_backend.tests.test_turnos_unitario import STAFF
    from dashboard_backend.tests.test_turnos_unitario import TENANT as TENANT_TURNOS

    _app, _conn, abrir = _app_con_turnos()
    cliente = uuid.uuid4()
    assert (await abrir(cliente)).status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "lectura_cliente" and evento["recurso"] == f"cliente:{cliente}"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, STAFF))
    assert evento["tenant_id"] == str(TENANT_TURNOS)
    _sin_datos(evento)


async def test_un_turno_que_no_existe_no_emite_lectura_cliente(eventos):
    from dashboard_backend.tests.test_turnos_unitario import _h as _h_turnos

    app, _conn, _abrir = _app_con_turnos()
    r = await http(app).get(f"/turnos/{uuid.uuid4()}", headers=_h_turnos(escribe=False))
    assert r.status_code == 404
    assert eventos.de("lectura_cliente") == []


@pytest.mark.parametrize(("clientes", "alertas"), [(99, 0), (100, 1), (101, 1)])
async def test_abrir_turnos_de_muchos_clientes_dispara_la_alerta_de_lectura_masiva(clientes, alertas):
    from turnos_observabilidad import alertas_seguridad as al

    notificadas: list = []
    anterior = _alertas_de_lectura(al.UMBRAL_CLIENTES_DISTINTOS, notificadas)
    try:
        _app, _conn, abrir = _app_con_turnos()
        for _ in range(clientes):
            assert (await abrir(uuid.uuid4())).status_code == 200
        assert [a["alerta"] for a in notificadas] == [al.LECTURA_MASIVA_DE_CLIENTES] * alertas
    finally:
        al.configurar_detector(anterior)


async def test_una_jornada_de_agenda_no_dispara_la_alerta_de_lectura_masiva():
    """Sesenta clientes, cada turno abierto varias veces, y la agenda pedida una y otra vez: no hay alerta."""
    from turnos_observabilidad import alertas_seguridad as al

    from dashboard_backend.tests.soporte_turnos import fila_turno
    from dashboard_backend.tests.test_turnos_unitario import TENANT as TENANT_TURNOS
    from dashboard_backend.tests.test_turnos_unitario import _h as _h_turnos

    notificadas: list = []
    anterior = _alertas_de_lectura(al.UMBRAL_CLIENTES_DISTINTOS, notificadas)
    try:
        app, conn, abrir = _app_con_turnos()
        clientes = [uuid.uuid4() for _ in range(60)]
        for _ in range(3):
            for cliente in clientes:
                assert (await abrir(cliente)).status_code == 200
        # El listado trae solo nombres y el panel lo pide todo el tiempo: no cuenta.
        conn.listado = [fila_turno(TENANT_TURNOS) for _ in range(150)]
        url = "/turnos?desde=2030-03-04T00:00:00-03:00&hasta=2030-03-11T00:00:00-03:00&limite=200"
        r = await http(app).get(url, headers=_h_turnos(escribe=False))
        assert r.status_code == 200 and len(r.json()["turnos"]) == 150
        assert notificadas == []
    finally:
        al.configurar_detector(anterior)
