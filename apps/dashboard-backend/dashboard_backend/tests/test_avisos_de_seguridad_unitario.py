"""Avisos por email al titular de la cuenta (cambio de contraseña, alta de un factor) y reautenticación para enrolar
otro factor desde una sesión aal2. Supabase Auth, el correo y la base son simulados."""

import uuid

import pytest

from dashboard_backend.tests.soporte import ORIGEN, config_prueba, http, sesion_json, token
from dashboard_backend.tests.soporte_cuenta_email import app_cuenta_email

EMAIL = "ana.perez@ejemplo.test"
AHORA = 1_900_000_000
ACTUAL = "una frase larga de ejemplo 7391"
NUEVA = "otra frase larguisima y distinta 4826"
FACTOR = str(uuid.uuid4())
RESPUESTA_FACTOR = {
    "id": FACTOR,
    "type": "totp",
    "totp": {"qr_code": "<svg/>", "secret": "S3CR3T0", "uri": "otpauth://x"},
}


def _armar(*, correo="por_defecto", factores=()):
    app, sb, conn, _, correo = app_cuenta_email(
        config=config_prueba(reloj_sesion=lambda: AHORA), correo=correo, conn=None
    )
    conn.estado_tenant = {"status": "active", "is_owner": True, "is_active": True, "aceptada": True}
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": EMAIL, "factors": list(factores)})
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    sb.responder("POST", "/auth/v1/logout", 204)
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "u"})
    sb.responder("POST", "/auth/v1/factors", 200, RESPUESTA_FACTOR)
    return app, sb, correo


def _jwt(*, aal="aal2", totp_hace=10):
    amr = [{"method": "totp", "timestamp": AHORA - totp_hace}] if totp_hace is not None else None
    return token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        is_owner=True,
        aal=aal,
        amr=amr or [{"method": "pwd", "timestamp": AHORA}],
    )


def _cambiar_contrasena(app, jwt):
    return http(app).post(
        "/cuenta/contrasena",
        json={"contrasena_actual": ACTUAL, "contrasena_nueva": NUEVA},
        headers={"Authorization": f"Bearer {jwt}", "Origin": ORIGEN},
    )


def _enrolar(app, jwt):
    return http(app).post("/auth/mfa/enrolar", headers={"Origin": ORIGEN, "Cookie": f"__Host-dash_acceso={jwt}"})


def _sin_datos_sensibles(mensaje):
    for secreto in (ACTUAL, NUEVA, "S3CR3T0", "otpauth", FACTOR, "Bearer"):
        assert secreto not in mensaje["texto"] and secreto not in mensaje["asunto"]


async def test_cambiar_la_contrasena_avisa_por_email_al_titular_sin_datos_sensibles():
    app, _, correo = _armar()
    r = await _cambiar_contrasena(app, _jwt())
    assert r.status_code == 200, r.text
    [mensaje] = correo.a(EMAIL)
    assert "contraseña" in mensaje["asunto"].lower()
    assert "si no fuiste vos" in mensaje["texto"].lower()
    _sin_datos_sensibles(mensaje)
    assert mensaje["cabeceras"]["Auto-Submitted"] == "auto-generated"


async def test_el_aviso_no_promete_mas_de_lo_que_se_hace_con_las_otras_sesiones():
    app, _, correo = _armar()
    await _cambiar_contrasena(app, _jwt())
    texto = correo.a(EMAIL)[0]["texto"]
    assert "cerramos" not in texto.lower()
    assert "no se pueden renovar" in texto and "hasta una hora" in texto


async def test_si_el_aviso_no_se_puede_enviar_el_cambio_de_contrasena_igual_se_hace():
    app, sb, correo = _armar()
    correo.falla["contraseña"] = True
    r = await _cambiar_contrasena(app, _jwt())
    assert r.status_code == 200
    assert correo.enviados == []
    assert ("PUT", "/auth/v1/user") in [(c.method, c.url.path) for c in sb.llamadas]


async def test_sin_cliente_de_email_el_cambio_de_contrasena_igual_se_hace():
    app, _, _ = _armar(correo=None)
    assert (await _cambiar_contrasena(app, _jwt())).status_code == 200


async def test_una_contrasena_rechazada_no_manda_ningun_aviso():
    app, _, correo = _armar()
    r = await http(app).post(
        "/cuenta/contrasena",
        json={"contrasena_actual": ACTUAL, "contrasena_nueva": "Password123!"},
        headers={"Authorization": f"Bearer {_jwt()}", "Origin": ORIGEN},
    )
    assert r.status_code == 422 and correo.enviados == []


async def test_enrolar_un_factor_avisa_por_email_al_titular():
    app, _, correo = _armar()
    r = await _enrolar(app, _jwt())
    assert r.status_code == 200, r.text
    [mensaje] = correo.a(EMAIL)
    assert "verificación" in mensaje["asunto"].lower()
    _sin_datos_sensibles(mensaje)


async def test_el_primer_enrolamiento_desde_aal1_tambien_avisa():
    app, _, correo = _armar()
    r = await _enrolar(app, _jwt(aal="aal1", totp_hace=None))
    assert r.status_code == 200, r.text
    assert len(correo.a(EMAIL)) == 1


@pytest.mark.parametrize("falla", ["correo", "sin_cliente", "sin_email"])
async def test_si_el_aviso_falla_el_enrolamiento_igual_responde_bien(falla):
    app, sb, correo = _armar(correo=None if falla == "sin_cliente" else "por_defecto")
    if falla == "correo":
        correo.falla["verificación"] = True
    if falla == "sin_email":
        sb.responder("GET", "/auth/v1/user", 200, {"id": "u", "factors": []})
    r = await _enrolar(app, _jwt())
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("totp_hace", [301, 3600, 11 * 3600])
async def test_enrolar_otro_factor_con_una_sesion_aal2_vieja_pide_reautenticar(totp_hace):
    app, sb, correo = _armar()
    r = await _enrolar(app, _jwt(totp_hace=totp_hace))
    assert r.status_code == 403
    assert r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert ("POST", "/auth/v1/factors") not in [(c.method, c.url.path) for c in sb.llamadas]
    assert correo.enviados == []


async def test_enrolar_otro_factor_con_una_sesion_aal2_sin_marca_de_totp_pide_reautenticar():
    app, sb, _ = _armar()
    r = await _enrolar(
        app, token(tenant_id=uuid.uuid4(), is_owner=True, aal="aal2", amr=[{"method": "pwd", "timestamp": AHORA}])
    )
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"


async def test_enrolar_con_un_totp_justo_en_el_borde_de_la_ventana_pasa():
    app, _, _ = _armar()
    assert (await _enrolar(app, _jwt(totp_hace=300))).status_code == 200
