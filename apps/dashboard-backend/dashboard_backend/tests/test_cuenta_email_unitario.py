"""Cambiar el propio email: pedido con confirmación por enlace al email nuevo, aviso al viejo, reautenticación, topes,
aislamiento y errores de dominio. Supabase Auth, la Auth Admin API, el correo y la base son simulados."""

import asyncio
import logging
import secrets
import uuid

import pytest
from platform_auth import EmailEnUso, ErrorCambioEmail
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales

from dashboard_backend import cambio_email
from dashboard_backend.tests.soporte import ORIGEN, config_prueba, http, sesion_json, token
from dashboard_backend.tests.soporte_cuenta_email import AuthAdminSimulado, app_cuenta_email

VIEJO = "ana.perez@ejemplo.test"
NUEVO = "ana.nueva@ejemplo.test"
OTRO = "otra.persona@ejemplo.test"
AHORA = 1_900_000_000
SOLICITAR = "/cuenta/email"
CONFIRMAR = "/cuenta/email/confirmar"


def _clave() -> str:
    return "Aa1!" + secrets.token_urlsafe(14)


ACTUAL = _clave()


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


class Persona:
    """Una sesión del panel: su JWT, su cuenta y su negocio."""

    def __init__(self, *, owner=False, tenant=None):
        self.usuario = uuid.uuid4()
        self.tenant = tenant or uuid.uuid4()
        self.owner = owner
        amr = [{"method": "totp", "timestamp": AHORA}] if owner else None
        self.jwt = token(
            user_id=self.usuario,
            tenant_id=self.tenant,
            is_owner=owner,
            aal="aal2" if owner else "aal1",
            amr=amr,
        )


def _armar(*, owner=False, email_actual=VIEJO, **kwargs):
    config = kwargs.pop("config", None) or config_prueba(reloj_sesion=lambda: AHORA)
    app, sb, conn, admin, correo = app_cuenta_email(config=config, **kwargs)
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": email_actual})
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    sb.responder("POST", "/auth/v1/logout", 204)
    conn.estado_tenant = {"status": "active", "is_owner": owner, "is_active": True, "aceptada": True}
    return app, sb, conn, admin, correo


def _pedir(app, persona, email=NUEVO, actual=ACTUAL, **extra):
    return http(app).post(
        SOLICITAR,
        json={"email_nuevo": email, "contrasena_actual": actual, **extra},
        headers={"Authorization": f"Bearer {persona.jwt}", "Origin": ORIGEN},
    )


def _confirmar(app, persona, valor):
    return http(app).post(
        CONFIRMAR, json={"token": valor}, headers={"Authorization": f"Bearer {persona.jwt}", "Origin": ORIGEN}
    )


def _sin_datos(eventos, *extra):
    for e in eventos.todos():
        sin_datos_personales(e, VIEJO, NUEVO, OTRO, "ana.perez", "ana.nueva", ACTUAL, *extra)


async def _solicitar_y_leer_token(app, persona, correo, email=NUEVO):
    r = await _pedir(app, persona, email)
    assert r.status_code == 202, r.text
    return correo.token_enviado_a(email)


# --- Pedir el cambio ----------------------------------------------------------------------------------------------


async def test_el_staff_pide_el_cambio_y_el_enlace_llega_solo_al_email_nuevo(eventos):
    app, sb, conn, admin, correo = _armar()
    ana = Persona()
    r = await _pedir(app, ana)
    assert r.status_code == 202 and r.json() == {"enviado": True, "vigencia_horas": cambio_email.VIGENCIA_HORAS}
    assert r.headers["cache-control"] == "no-store"
    # un solo mensaje, al email nuevo, con el enlace al panel y sin el email viejo
    [mensaje] = correo.enviados
    assert mensaje["destino"] == NUEVO and VIEJO not in mensaje["texto"]
    token_enlace = correo.token_enviado_a(NUEVO)
    assert f"{ORIGEN}/cuenta/confirmar-email#token={token_enlace}" in mensaje["texto"]
    assert mensaje["cabeceras"]["Auto-Submitted"] == "auto-generated"
    # nada cambió todavía: ni en Supabase Auth ni en la ficha; solo hay una solicitud pendiente con el hash del token
    assert admin.cambios == []
    assert not any(c.method == "PUT" for c in sb.llamadas)
    [solicitud] = conn.solicitudes.values()
    assert solicitud["email_nuevo"] == NUEVO and solicitud["usada_at"] is None
    assert solicitud["token_hash"] == cambio_email.hash_del_token(token_enlace) and token_enlace not in str(
        solicitud.values()
    )
    assert eventos.de("cambio_credenciales") == []
    _sin_datos(eventos, token_enlace)


async def test_el_pedido_queda_auditado_en_el_negocio_activo_y_sin_datos_personales():
    app, _, conn, _, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    [fila] = conn.auditoria
    assert "auth_email_change_requested" in fila
    assert all(dato not in str(fila) for dato in (NUEVO, VIEJO, valor, cambio_email.hash_del_token(valor)))


async def test_el_owner_con_totp_reciente_pide_el_cambio(eventos):
    app, _, conn, _, correo = _armar(owner=True)
    r = await _pedir(app, Persona(owner=True))
    assert r.status_code == 202 and len(conn.solicitudes) == 1 and correo.a(NUEVO)


@pytest.mark.parametrize("totp_hace", [None, 301, 10_000])
async def test_el_owner_sin_totp_reciente_recibe_403_y_no_se_guarda_nada(eventos, totp_hace):
    app, sb, conn, _, correo = _armar(owner=True)
    ana = Persona(owner=True)
    ana.jwt = token(
        user_id=ana.usuario,
        tenant_id=ana.tenant,
        is_owner=True,
        aal="aal2",
        amr=None if totp_hace is None else [{"method": "totp", "timestamp": AHORA - totp_hace}],
    )
    r = await _pedir(app, ana)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert sb.llamadas == [] and conn.solicitudes == {} and correo.enviados == []


async def test_una_contrasena_actual_incorrecta_es_400_y_no_guarda_ni_envia_nada(eventos):
    app, sb, conn, _, correo = _armar()
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    r = await _pedir(app, Persona())
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "contrasena_actual_incorrecta"
    assert conn.solicitudes == {} and correo.enviados == []
    [evento] = eventos.de("cambio_credenciales")
    assert (evento["resultado"], evento["motivo"]) == ("fallido", "contrasena_actual_incorrecta")
    _sin_datos(eventos)


async def test_el_tope_de_intentos_de_contrasena_es_el_mismo_que_el_del_cambio_de_contrasena(eventos):
    app, sb, conn, _, _ = _armar()
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    ana = Persona()
    for _ in range(5):
        assert (await _pedir(app, ana)).status_code == 400
    antes = len(sb.llamadas)
    r = await _pedir(app, ana)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert len(sb.llamadas) == antes and conn.solicitudes == {}
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "limite_intentos"


@pytest.mark.parametrize(
    "email",
    [
        "sin-arroba",
        "dos@@arrobas.test",
        "con espacio@ejemplo.test",
        "sin@punto",
        "@sin-usuario.test",
        "tab\t@ejemplo.test",
        "sal\nto@ejemplo.test",
        "control\x00@ejemplo.test",
        "x" * 250 + "@ejemplo.test",
        "a@b",
        "  ",
    ],
)
async def test_un_email_mal_formado_es_422_sin_gastar_intentos_ni_guardar_nada(eventos, email):
    app, sb, conn, _, correo = _armar()
    r = await _pedir(app, Persona(), email=email)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_invalido"
    assert sb.llamadas == [] and conn.solicitudes == {} and correo.enviados == []
    assert eventos.de("cambio_credenciales")[0]["motivo"] == "email_invalido"
    assert not email.strip() or (email not in r.text and email.strip() not in str(eventos.todos()))


@pytest.mark.parametrize("cuerpo", [{}, {"email_nuevo": NUEVO}, {"contrasena_actual": ACTUAL}, {"email_nuevo": 7}])
async def test_los_campos_faltantes_o_de_otro_tipo_son_422_de_validacion(cuerpo):
    app, sb, conn, _, _ = _armar()
    ana = Persona()
    r = await http(app).post(SOLICITAR, json=cuerpo, headers={"Authorization": f"Bearer {ana.jwt}", "Origin": ORIGEN})
    assert r.status_code == 422 and sb.llamadas == [] and conn.solicitudes == {}


async def test_el_email_en_mayusculas_y_con_espacios_se_normaliza():
    app, _, conn, _, correo = _armar()
    r = await _pedir(app, Persona(), email="  Ana.Nueva@Ejemplo.TEST ")
    assert r.status_code == 202
    assert correo.a(NUEVO) and next(iter(conn.solicitudes.values()))["email_nuevo"] == NUEVO


async def test_pedir_el_mismo_email_que_ya_tiene_es_un_error_de_dominio(eventos):
    app, _, conn, _, correo = _armar(email_actual="Ana.Perez@Ejemplo.test")
    r = await _pedir(app, Persona(), email=VIEJO)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_igual_al_actual"
    assert conn.solicitudes == {} and correo.enviados == []
    assert eventos.de("cambio_credenciales")[0]["motivo"] == "email_igual_al_actual"


async def test_un_email_que_ya_es_de_otra_cuenta_responde_igual_que_uno_libre():
    # el pedido nunca consulta si el email existe: la respuesta y lo que se envía no dependen de eso
    app, _, conn, admin, correo = _armar(admin=AuthAdminSimulado(error=EmailEnUso()))
    ana, beto = Persona(), Persona()
    libre = await _pedir(app, ana, email=NUEVO)
    ocupado = await _pedir(app, beto, email=OTRO)
    assert (libre.status_code, libre.json(), dict(libre.headers).keys()) == (
        ocupado.status_code,
        ocupado.json(),
        dict(ocupado.headers).keys(),
    )
    assert correo.a(NUEVO) and correo.a(OTRO) and admin.cambios == []


async def test_el_tope_de_pedidos_por_persona_y_hora(eventos):
    app, _, conn, _, correo = _armar()
    ana, beto = Persona(), Persona()
    for i in range(cambio_email.LIMITE_SOLICITUDES_POR_HORA):
        assert (await _pedir(app, ana, email=f"nueva{i}@ejemplo.test")).status_code == 202
    r = await _pedir(app, ana, email="una-mas@ejemplo.test")
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiadas_solicitudes"
    assert int(r.headers["retry-after"]) >= 1
    assert correo.a("una-mas@ejemplo.test") == []
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "limite_solicitudes_email"
    # el tope es de la persona: otra no se ve afectada
    assert (await _pedir(app, beto)).status_code == 202
    _sin_datos(eventos)


async def test_una_solicitud_nueva_invalida_la_anterior():
    app, _, conn, admin, correo = _armar()
    ana = Persona()
    primero = await _solicitar_y_leer_token(app, ana, correo, email=NUEVO)
    segundo = await _solicitar_y_leer_token(app, ana, correo, email=OTRO)
    assert primero != segundo and len(conn.solicitudes) == 1
    r = await _confirmar(app, ana, primero)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida"
    assert admin.cambios == []
    assert (await _confirmar(app, ana, segundo)).status_code == 200
    assert admin.cambios == [(ana.usuario, OTRO)]


async def test_si_el_email_no_sale_la_solicitud_se_borra_y_el_error_es_de_dominio(eventos):
    app, _, conn, _, correo = _armar()
    correo.falla["Confirmá"] = True
    r = await _pedir(app, Persona())
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "email_no_enviado"
    assert r.json()["detail"]["reintentable"] is True
    assert conn.solicitudes == {}
    assert eventos.de("fallo_integracion")[0]["recurso"] == "email"
    _sin_datos(eventos)


async def test_sin_cliente_de_email_el_pedido_responde_503_y_no_guarda_nada():
    app, sb, conn, _, _ = _armar(correo=None)
    r = await _pedir(app, Persona())
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "email_no_disponible"
    assert sb.llamadas == [] and conn.solicitudes == {}


async def test_la_base_que_rechaza_el_email_es_un_error_de_dominio():
    app, _, conn, _, correo = _armar()
    conn.email_rechazado_por_la_base = True
    r = await _pedir(app, Persona())
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "email_invalido"
    assert correo.enviados == []


async def test_el_email_nuevo_ni_el_token_van_a_los_logs(caplog, eventos):
    app, _, _, _, correo = _armar()
    ana = Persona()
    with caplog.at_level(logging.DEBUG):
        valor = await _solicitar_y_leer_token(app, ana, correo)
        assert (await _confirmar(app, ana, valor)).status_code == 200
    texto = caplog.text + str(caplog.records) + "".join(str(vars(r)) for r in caplog.records)
    for secreto in (NUEVO, VIEJO, valor, ACTUAL, "ana.nueva"):
        assert secreto not in texto
    _sin_datos(eventos, valor)


async def test_sin_sesion_no_se_puede_pedir_ni_confirmar():
    app, _, conn, _, _ = _armar()
    r = await http(app).post(
        SOLICITAR, json={"email_nuevo": NUEVO, "contrasena_actual": ACTUAL}, headers={"Origin": ORIGEN}
    )
    assert r.status_code == 401
    r = await http(app).post(CONFIRMAR, json={"token": "x" * 43}, headers={"Origin": ORIGEN})
    assert r.status_code == 401 and conn.solicitudes == {}


# --- Confirmar ----------------------------------------------------------------------------------------------------


async def test_confirmar_cambia_el_email_cierra_las_otras_sesiones_y_avisa_al_viejo(eventos):
    app, sb, conn, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 200 and r.json() == {"email_cambiado": True, "otras_sesiones_cerradas": True}
    assert r.headers["cache-control"] == "no-store"
    assert admin.cambios == [(ana.usuario, NUEVO)]
    # las demás sesiones se cierran con el token de esta (scope=others)
    cierres = [c for c in sb.llamadas if c.url.path == "/auth/v1/logout" and c.url.params.get("scope") == "others"]
    assert len(cierres) == 1 and cierres[0].headers["authorization"] == f"Bearer {ana.jwt}"
    # el aviso va al email viejo, sin decir a cuál cambió
    [aviso] = correo.a(VIEJO)
    assert NUEVO not in aviso["texto"] and "otra dirección" in aviso["texto"]
    assert next(iter(conn.solicitudes.values()))["usada_at"] is not None
    [evento] = eventos.de("cambio_credenciales")
    assert (evento["resultado"], evento["recurso"], evento["motivo"]) == ("ok", "cuenta", "email_cambiado")
    assert any("auth_email_changed" in a for a in conn.auditoria)
    assert NUEVO not in str(conn.auditoria) and VIEJO not in str(conn.auditoria)
    _sin_datos(eventos, valor)


async def test_el_owner_tambien_confirma_con_su_sesion():
    app, _, _, admin, correo = _armar(owner=True)
    ana = Persona(owner=True)
    valor = await _solicitar_y_leer_token(app, ana, correo)
    assert (await _confirmar(app, ana, valor)).status_code == 200
    assert admin.cambios == [(ana.usuario, NUEVO)]


async def test_un_token_usado_no_vuelve_a_servir(eventos):
    app, _, _, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    assert (await _confirmar(app, ana, valor)).status_code == 200
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_usada"
    assert admin.cambios == [(ana.usuario, NUEVO)] and len(correo.a(VIEJO)) == 1
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "solicitud_email_usada"


async def test_un_token_vencido_es_un_error_de_dominio_y_no_cambia_nada(eventos):
    app, _, conn, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    next(iter(conn.solicitudes.values()))["expira_at"] = conn.ahora  # vence justo ahora
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_vencida"
    assert admin.cambios == [] and correo.a(VIEJO) == []
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "solicitud_email_vencida"


@pytest.mark.parametrize(
    "valor", [secrets.token_urlsafe(32), "x" * 20, "con espacio " * 3, "../../etc/passwd" * 2, "ñ" * 30, "x" * 500]
)
async def test_un_token_inexistente_o_con_forma_rara_es_invalido(eventos, valor):
    app, _, _, admin, correo = _armar()
    r = await _confirmar(app, Persona(), valor)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida"
    assert admin.cambios == [] and correo.enviados == []
    assert valor not in str(eventos.todos())


@pytest.mark.parametrize("valor", ["", None, 7, {"a": 1}])
async def test_un_token_vacio_o_de_otro_tipo_es_422_de_validacion(valor):
    app, _, _, admin, _ = _armar()
    r = await _confirmar(app, Persona(), valor)
    assert r.status_code == 422 and admin.cambios == []


async def test_el_token_de_otra_persona_del_mismo_negocio_da_el_mismo_error_que_uno_inexistente(eventos):
    app, _, _, admin, correo = _armar()
    negocio = uuid.uuid4()
    ana, beto = Persona(tenant=negocio), Persona(tenant=negocio)
    valor = await _solicitar_y_leer_token(app, ana, correo)
    ajeno = await _confirmar(app, beto, valor)
    inexistente = await _confirmar(app, beto, secrets.token_urlsafe(32))
    assert ajeno.status_code == inexistente.status_code == 400
    assert ajeno.json() == inexistente.json()
    assert admin.cambios == []
    # y el token sigue siendo de Ana
    assert (await _confirmar(app, ana, valor)).status_code == 200
    assert admin.cambios == [(ana.usuario, NUEVO)]


async def test_el_token_de_un_negocio_no_confirma_el_cambio_de_otro_negocio():
    app, _, _, admin, correo = _armar()
    ana, beto = Persona(), Persona()  # cada una en su negocio
    valor = await _solicitar_y_leer_token(app, ana, correo)
    r = await _confirmar(app, beto, valor)
    assert r.status_code == 400 and r.json()["detail"]["codigo"] == "solicitud_email_invalida"
    assert admin.cambios == []


async def test_los_intentos_fallidos_de_confirmar_tienen_tope_aunque_el_token_sea_el_bueno(eventos):
    app, _, _, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    for _ in range(cambio_email.LIMITE_CONFIRMACIONES_FALLIDAS):
        assert (await _confirmar(app, ana, secrets.token_urlsafe(32))).status_code == 400
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiados_intentos"
    assert int(r.headers["retry-after"]) >= 1 and admin.cambios == []


async def test_un_email_que_ya_es_de_otra_cuenta_se_avisa_recien_al_confirmar_y_se_puede_reintentar(eventos):
    admin = AuthAdminSimulado(error=EmailEnUso())
    app, _, conn, _, correo = _armar(admin=admin)
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "email_en_uso"
    assert next(iter(conn.solicitudes.values()))["usada_at"] is None and correo.a(VIEJO) == []
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "email_en_uso"
    _sin_datos(eventos, valor)


@pytest.mark.parametrize(("reintentable", "estado"), [(True, 503), (False, 502)])
async def test_si_falla_la_auth_admin_el_error_es_de_dominio_y_la_solicitud_sigue_valiendo(
    eventos, reintentable, estado
):
    admin = AuthAdminSimulado(error=ErrorCambioEmail("falló", reintentable=reintentable))
    app, sb, conn, _, correo = _armar(admin=admin)
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    r = await _confirmar(app, ana, valor)
    assert r.status_code == estado and r.json()["detail"]["codigo"] == "cambio_email_fallido"
    assert r.json()["detail"]["reintentable"] is reintentable
    assert next(iter(conn.solicitudes.values()))["usada_at"] is None
    assert not any(c.url.params.get("scope") == "others" for c in sb.llamadas) and correo.a(VIEJO) == []
    assert eventos.de("fallo_integracion")[0]["recurso"] == "auth_admin"
    # al reintentar con la API repuesta, se completa
    admin.error = None
    assert (await _confirmar(app, ana, valor)).status_code == 200


async def test_sin_cliente_de_auth_admin_confirmar_responde_503_y_no_toca_nada():
    app, _, conn, _, correo = _armar(admin=None)
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "cambio_email_no_disponible"
    assert next(iter(conn.solicitudes.values()))["usada_at"] is None


async def test_si_el_aviso_al_email_viejo_falla_el_cambio_igual_se_hace(eventos):
    app, _, _, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    correo.falla["Cambió"] = True
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 200 and admin.cambios == [(ana.usuario, NUEVO)]
    assert eventos.de("fallo_integracion")[0]["motivo"] == "aviso_no_enviado"
    _sin_datos(eventos, valor)


async def test_si_no_se_pueden_cerrar_las_otras_sesiones_el_cambio_queda_registrado_y_el_error_es_de_dominio(eventos):
    app, sb, conn, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    sb.responder("POST", "/auth/v1/logout", 500)
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 502 and r.json()["detail"]["codigo"] == "sesiones_no_cerradas"
    assert admin.cambios == [(ana.usuario, NUEVO)] and correo.a(VIEJO)
    assert [(e["resultado"], e["motivo"]) for e in eventos.de("cambio_credenciales")] == [
        ("ok", "email_cambiado"),
        ("fallido", "sesiones_no_cerradas"),
    ]


async def test_dos_confirmaciones_simultaneas_del_mismo_enlace_cambian_una_sola_vez(eventos):
    app, _, _, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)
    a, b = await asyncio.gather(_confirmar(app, ana, valor), _confirmar(app, ana, valor))
    assert sorted([a.status_code, b.status_code]) == [200, 400]
    perdedora = a if a.status_code == 400 else b
    assert perdedora.json()["detail"]["codigo"] == "solicitud_email_usada"
    assert len(correo.a(VIEJO)) == 1  # el aviso sale una sola vez
    assert [e["motivo"] for e in eventos.de("cambio_credenciales") if e["resultado"] == "ok"] == ["email_cambiado"]


async def test_si_el_enlace_vence_mientras_se_confirma_el_cambio_ya_hecho_no_se_pierde(monkeypatch):
    app, _, _, admin, correo = _armar()
    ana = Persona()
    valor = await _solicitar_y_leer_token(app, ana, correo)

    async def vence(*_a, **_k):
        raise cambio_email.SolicitudVencida

    monkeypatch.setattr(cambio_email, "marcar_usada", vence)
    r = await _confirmar(app, ana, valor)
    assert r.status_code == 200 and admin.cambios == [(ana.usuario, NUEVO)]


async def test_el_cliente_de_email_se_cierra_con_la_app():
    app, _, _, _, correo = _armar()
    async with app.router.lifespan_context(app):
        assert not correo.cerrado
    assert correo.cerrado


# --- Reglas de dominio ----------------------------------------------------------------------------------------------


def test_el_hash_del_token_es_sha256_en_hexadecimal_y_distinto_del_token():
    valor = cambio_email.generar_token()
    hash_ = cambio_email.hash_del_token(valor)
    assert len(hash_) == 64 and hash_ == hash_.lower() and valor not in hash_
    assert hash_ != cambio_email.hash_del_token(cambio_email.generar_token())


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("A@B.co", "a@b.co"), (" x@y.zz ", "x@y.zz"), ("salto@ejemplo.test\n", "salto@ejemplo.test")],
)
def test_normalizar_email(valor, esperado):
    assert cambio_email.normalizar_email(valor) == esperado


def test_normalizar_email_rechaza_lo_que_no_es_texto_y_el_largo_excedido():
    for valor in (None, 5, b"a@b.co", ["a@b.co"]):
        with pytest.raises(cambio_email.EmailInvalido):
            cambio_email.normalizar_email(valor)
    with pytest.raises(cambio_email.EmailInvalido):
        cambio_email.normalizar_email("a" * 250 + "@b.co")
    assert cambio_email.normalizar_email("a" * 247 + "@b.co") == "a" * 247 + "@b.co"  # 254: el borde entra
