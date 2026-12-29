"""Eventos de seguridad del admin-backend: cuáles emite, que cada hecho da un solo evento y que ninguno lleva datos
personales. Las respuestas HTTP son las de siempre. La base es el doble en memoria; el catálogo y el formato están en
`turnos_observabilidad`."""

import asyncio
import json
import re
import secrets
import uuid

import asyncpg
import platform_admin as pa
import pytest
from turnos_observabilidad import ActorEvento, TipoIdentidad, actor_id_de
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales

from admin_backend.tests.soporte import (
    ORIGEN,
    apariciones,
    app_de_prueba,
    bearer,
    config_prueba,
    http,
    sesion_json,
    token,
)
from admin_backend.tests.test_impersonacion_unitario import TENANT, escenario  # noqa: F401 - fixture compartida

ADMIN = uuid.UUID("00000000-0000-0000-0000-0000000000ad")
FACTOR = str(uuid.uuid4())
EMAIL = "franco.admin@ejemplo.test"
CLAVE_USUARIO = "clave-" + secrets.token_urlsafe(12)
ORIGEN_H = {"Origin": ORIGEN}
IP = "127.0.0.1"


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


def _sin_datos(evento: dict) -> None:
    sin_datos_personales(evento, EMAIL, "franco.admin", CLAVE_USUARIO, IP)


def _login(cliente, email=EMAIL):
    return cliente.post("/auth/login", json={"email": email, "password": CLAVE_USUARIO}, headers=ORIGEN_H)


def _ok(sb, **claims):
    sb.responder(
        "POST",
        "/auth/v1/token",
        200,
        sesion_json(
            access=token(user_id=ADMIN, **claims),
            factores=[{"id": FACTOR, "factor_type": "totp", "status": "verified"}],
        ),
    )


# --- login y segundo factor ----------------------------------------


async def test_el_login_de_un_admin_emite_un_solo_login_ok_con_su_id_como_actor(eventos):
    app, sb, _ = app_de_prueba()
    _ok(sb)
    r = await _login(http(app))
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "login_ok" and evento["resultado"] == "ok" and evento["recurso"] == "sesion"
    assert (
        evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN))
        and evento["tenant_id"] is None
    )
    assert evento["huella_ip"] is not None and uuid.UUID(evento["request_id"])
    _sin_datos(evento)


async def test_las_credenciales_incorrectas_emiten_login_fallido_con_el_email_seudonimizado(eventos):
    app, sb, _ = app_de_prueba()
    sb.responder("POST", "/auth/v1/token", 400, {"error_code": "invalid_credentials"})
    r = await _login(http(app))
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "credenciales_invalidas"
    [evento] = eventos.todos()
    assert evento["evento"] == "login_fallido" and evento["motivo"] == "credenciales_invalidas"
    assert evento["actor_id"] == actor_id_de(
        ActorEvento(TipoIdentidad.EMAIL, EMAIL)
    )  # todavía no hay usuario: el email, seudonimizado
    _sin_datos(evento)


async def test_una_cuenta_que_no_es_admin_emite_un_solo_login_fallido(eventos):
    app, sb, _ = app_de_prueba()
    _ok(sb, is_platform_admin=False)
    r = await _login(http(app))
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "sin_acceso_admin"
    # El rechazo ya es un `login_fallido`: no se repite como `acceso_denegado`.
    [evento] = eventos.todos()
    assert evento["evento"] == "login_fallido" and evento["motivo"] == "sin_acceso_admin"
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN))


async def test_el_limite_de_intentos_emite_login_fallido(eventos):
    app, sb, _ = app_de_prueba(config=config_prueba(login_limite_ip=100, login_limite_email=2))
    sb.responder("POST", "/auth/v1/token", 400, {"error_code": "invalid_credentials"})
    cliente = http(app)
    estados = [(await _login(cliente)).status_code for _ in range(3)]
    assert estados == [401, 401, 429]
    assert [e["motivo"] for e in eventos.de("login_fallido")] == [
        "credenciales_invalidas",
        "credenciales_invalidas",
        "limite_email",
    ]
    _sin_datos(eventos.todos()[-1])


async def test_supabase_caido_emite_un_solo_fallo_de_integracion(eventos):
    app, sb, _ = app_de_prueba()
    sb.fallar_red("POST", "/auth/v1/token")
    r = await _login(http(app))
    assert r.status_code == 502
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "supabase_auth"


async def test_el_codigo_totp_incorrecto_emite_mfa_fallido_y_el_correcto_login_ok_de_la_mfa(eventos):
    app, sb, _ = app_de_prueba()
    aal1 = token(user_id=ADMIN, aal="aal1")
    cabeceras = {**ORIGEN_H, "Cookie": f"__Host-adm_acceso={aal1}"}
    cuerpo = {"factor_id": FACTOR, "codigo": "654321"}
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/challenge", 200, {"id": "desafio"})
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 400, {"error_code": "mfa_verification_failed"})
    r = await http(app).post("/auth/mfa/verificar", json=cuerpo, headers=cabeceras)
    assert r.status_code == 401
    sb.responder("POST", f"/auth/v1/factors/{FACTOR}/verify", 200, sesion_json(access=token(user_id=ADMIN)))
    r = await http(app).post("/auth/mfa/verificar", json=cuerpo, headers=cabeceras)
    assert r.status_code == 200
    fallido, ok = eventos.todos()
    assert fallido["evento"] == "mfa_fallido" and fallido["actor_id"] == actor_id_de(
        ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN)
    )
    assert ok["evento"] == "login_ok" and ok["recurso"] == "mfa" and ok["actor_id"] == fallido["actor_id"]
    assert apariciones("654321", eventos.todos()) == []


# --- acceso_denegado ----------------------------------------


async def test_un_pedido_sin_sesion_emite_acceso_denegado_sin_actor(eventos):
    app, _, _ = app_de_prueba()
    r = await http(app).get("/tenants")
    assert r.status_code == 401
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["recurso"] == "sesion"
    assert evento["motivo"] == r.json()["detail"]["codigo"] and evento["actor_id"] is None
    _sin_datos(evento)


async def test_un_usuario_que_no_es_admin_emite_acceso_denegado_con_su_id(eventos):
    app, _, _ = app_de_prueba()
    r = await http(app).get("/tenants", headers=bearer(user_id=ADMIN, is_platform_admin=False))
    assert r.status_code == 403
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["resultado"] == "denegado"
    assert evento["recurso"] == "tenants" and evento["motivo"] == r.json()["detail"]["codigo"]
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN))


async def test_un_admin_sin_la_mfa_hecha_emite_acceso_denegado(eventos):
    app, _, _ = app_de_prueba()
    r = await http(app).get("/tenants", headers=bearer(user_id=ADMIN, aal="aal1"))
    assert r.status_code == 403
    assert eventos.tipos() == ["acceso_denegado"]


async def test_un_tenant_inexistente_es_404_y_no_es_un_acceso_denegado(eventos, monkeypatch):
    async def obtener(*_a, **_k):
        raise pa.TenantNoEncontrado("el tenant no existe")

    monkeypatch.setattr(pa, "obtener_tenant", obtener)
    app, _, _ = app_de_prueba()
    r = await http(app).get(f"/tenants/{TENANT}", headers=bearer(user_id=ADMIN))
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "tenant_no_encontrado"
    assert eventos.todos() == []


async def test_pedidos_rechazados_a_la_vez_emiten_cada_uno_su_evento(eventos):
    app, _, _ = app_de_prueba()
    cliente = http(app)
    respuestas = await asyncio.gather(*(cliente.get("/tenants") for _ in range(30)))
    assert {r.status_code for r in respuestas} == {401}
    assert len({e["request_id"] for e in eventos.todos()}) == 30


# --- acceso_admin_negocio ----------------------------------------


@pytest.mark.parametrize(
    ("ruta", "vista"),
    [
        ("servicios", "servicios"),
        ("profesionales", "profesionales"),
        ("clientes", "clientes"),
        ("packs", "packs"),
        ("bookings?desde=2026-03-01T00:00:00Z&hasta=2026-03-08T00:00:00Z", "bookings"),
    ],
)
async def test_cada_vista_de_impersonacion_emite_acceso_admin_negocio(eventos, escenario, ruta, vista):  # noqa: F811
    app, *_ = escenario
    union = "&" if "?" in ruta else "?"
    r = await http(app).post(
        f"/tenants/{TENANT}/impersonar/{ruta}{union}motivo=consulta+del+soporte", headers=bearer(user_id=ADMIN)
    )
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_admin_negocio" and evento["resultado"] == "ok"
    assert evento["recurso"] == f"negocio:{TENANT}" and evento["motivo"] == vista
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN)) and evento[
        "tenant_id"
    ] == str(TENANT)
    _sin_datos(evento)


async def test_ver_un_turno_emite_el_evento_aunque_no_exista_y_no_lleva_el_id_del_turno(eventos, escenario):  # noqa: F811
    app, _, _, pool_ro = escenario
    r = await http(app).post(
        f"/tenants/{TENANT}/impersonar/bookings/{uuid.uuid4()}?motivo=consulta+del+soporte",
        headers=bearer(user_id=ADMIN),
    )
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["motivo"] == "booking" and "booking" not in evento["recurso"]


async def test_impersonar_un_tenant_inexistente_no_emite_acceso_admin_negocio(eventos, escenario):  # noqa: F811
    app, _, pool_admin, _ = escenario

    async def sin_tenant(sql, *args):
        return None

    pool_admin.conn.fetchval = sin_tenant
    r = await http(app).post(
        f"/tenants/{TENANT}/impersonar/servicios?motivo=consulta+del+soporte", headers=bearer(user_id=ADMIN)
    )
    assert r.status_code == 404
    assert eventos.de("acceso_admin_negocio") == []


async def test_una_vista_con_parametros_invalidos_no_emite_nada(eventos, escenario):  # noqa: F811
    app, *_ = escenario
    r = await http(app).post(f"/tenants/{TENANT}/impersonar/servicios?limite=0", headers=bearer(user_id=ADMIN))
    assert r.status_code == 422
    assert eventos.todos() == []


async def test_leer_el_audit_log_de_un_negocio_emite_acceso_admin_negocio(eventos, monkeypatch):
    async def listar(*_a, **_k):
        return []

    monkeypatch.setattr(pa, "listar_audit_log", listar)
    app, _, _ = app_de_prueba()
    r = await http(app).get(f"/tenants/{TENANT}/audit-log", headers=bearer(user_id=ADMIN))
    assert r.status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_admin_negocio" and evento["motivo"] == "audit_log"
    assert evento["recurso"] == f"negocio:{TENANT}"


# --- fallos de integración ----------------------------------------


async def test_la_auth_admin_api_caida_emite_fallo_de_integracion(eventos, monkeypatch):
    async def resetear(*_a, **_k):
        raise pa.FactoresNoDisponibles("factores")

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba()
    r = await http(app).post(
        f"/tenants/{TENANT}/owner/reset-totp", json={"motivo": "llamada de verificación"}, headers=bearer(user_id=ADMIN)
    )
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "auth_no_disponible"
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "auth_admin"


async def test_otro_error_de_dominio_no_es_un_fallo_de_integracion(eventos, monkeypatch):
    async def resetear(*_a, **_k):
        raise pa.MotivoInvalido("motivo")

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba()
    r = await http(app).post(f"/tenants/{TENANT}/owner/reset-totp", json={"motivo": "x"}, headers=bearer())
    assert r.status_code == 422
    assert eventos.todos() == []


async def test_la_base_caida_emite_fallo_de_integracion(eventos, monkeypatch):
    async def listar(*_a, **_k):
        raise asyncpg.PostgresConnectionError("se cortó")

    monkeypatch.setattr(pa, "listar_tenants", listar)
    app, _, _ = app_de_prueba()
    r = await http(app).get("/tenants", headers=bearer(user_id=ADMIN))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "base_de_datos"
    assert evento["motivo"] == "no_disponible"


# --- la clave del servicio ----------------------------------------


async def test_el_seudonimo_es_estable_con_la_misma_clave_y_cambia_con_otra(eventos):
    clave = secrets.token_urlsafe(32)
    for _ in range(2):
        app, _, _ = app_de_prueba(config=config_prueba(clave_hmac=clave))
        await http(app).get("/tenants", headers=bearer(user_id=ADMIN, is_platform_admin=False))
    a, b = eventos.de("acceso_denegado")
    assert a["actor_id"] == b["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN))
    app, _, _ = app_de_prueba(config=config_prueba(clave_hmac=secrets.token_urlsafe(32)))
    await http(app).get("/tenants", headers=bearer(user_id=ADMIN, is_platform_admin=False))
    assert eventos.de("acceso_denegado")[-1]["actor_id"] != a["actor_id"]


def test_la_config_exige_la_clave_de_los_eventos_en_produccion_y_su_largo_minimo():
    from turnos_config import ConfigInvalida

    from admin_backend.config import Config
    from admin_backend.tests.test_sesion_duracion_unitario import _ENTORNO

    produccion = {
        **_ENTORNO,
        "RENDER": "true",
        "RESEND_API_KEY": "re_clave",
        "EMAIL_REMITENTE": "avisos@agendemos.ar",
        "TURNSTILE_SECRET_KEY": "0x-prueba",
        "SESION_ACTIVIDAD_CLAVE": secrets.token_urlsafe(32),
    }
    with pytest.raises(ConfigInvalida, match="ADMIN_CLAVE_HMAC"):
        Config.desde_entorno(produccion)
    with pytest.raises(ConfigInvalida, match="ADMIN_CLAVE_HMAC"):
        Config.desde_entorno({**produccion, "ADMIN_CLAVE_HMAC": "corta"})
    clave = secrets.token_urlsafe(32)
    config = Config.desde_entorno({**produccion, "ADMIN_CLAVE_HMAC": clave})
    assert config.clave_hmac == clave and clave not in repr(config)
    assert Config.desde_entorno(_ENTORNO).clave_hmac != Config.desde_entorno(_ENTORNO).clave_hmac


def test_el_admin_backend_arma_el_detector_que_alerta_los_ingresos_de_la_plataforma():
    from turnos_observabilidad import alertas_seguridad

    anterior = alertas_seguridad.detector_actual()
    try:
        app_de_prueba()
        assert alertas_seguridad.detector_actual().alertar_ingresos_plataforma is True
    finally:
        alertas_seguridad.configurar_detector(anterior)


# --- el actor_id: el mismo administrador, el mismo seudónimo en el login y en el evento que sigue -------------------


async def test_el_login_y_el_acceso_a_un_negocio_del_mismo_admin_comparten_actor_id(eventos, escenario):  # noqa: F811
    app_login, sb, _ = app_de_prueba()
    _ok(sb)
    assert (await _login(http(app_login))).status_code == 200
    app, *_ = escenario
    r = await http(app).post(
        f"/tenants/{TENANT}/impersonar/servicios?motivo=consulta+del+soporte", headers=bearer(user_id=ADMIN)
    )
    assert r.status_code == 200
    [login] = eventos.de("login_ok")
    [acceso] = eventos.de("acceso_admin_negocio")
    assert login["actor_id"] == acceso["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, ADMIN))
    for evento in (login, acceso):
        assert re.fullmatch(r"[a-p]{16}", evento["actor_id"])
        sin_datos_personales(evento, EMAIL, str(ADMIN))
        assert str(ADMIN) not in json.dumps({k: v for k, v in evento.items() if k != "recurso"})
