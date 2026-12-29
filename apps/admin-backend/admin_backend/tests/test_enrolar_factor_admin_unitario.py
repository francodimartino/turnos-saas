"""Agregar un factor desde el panel admin: aviso por email al administrador y TOTP reciente si la sesión ya es aal2."""

import uuid

import pytest
from turnos_email import ErrorEmail

from admin_backend.tests.soporte import app_de_prueba, bearer, http

FACTOR = str(uuid.uuid4())
EMAIL_ADMIN = "franco@ejemplo.test"
RESPUESTA = {"id": FACTOR, "totp": {"qr_code": "q", "secret": "S3CR3T0", "uri": "otpauth://x"}}
VERIFICADO = {"id": FACTOR, "factor_type": "totp", "status": "verified"}


class CorreoFalso:
    def __init__(self, falla=False):
        self.falla = falla
        self.enviados: list[dict] = []

    async def enviar(self, destino, asunto, texto, html=None, *, clave_idempotencia=None, cabeceras=None):
        if self.falla:
            raise ErrorEmail(estado_http=502)
        self.enviados.append({"destino": destino, "asunto": asunto, "texto": texto})


def _armar(*, correo="por_defecto", factores=()):
    app, sb, pool = app_de_prueba()
    sb.responder("GET", "/auth/v1/user", 200, {"id": FACTOR, "email": EMAIL_ADMIN, "factors": list(factores)})
    sb.responder("POST", "/auth/v1/factors", 200, RESPUESTA)
    app.state.cliente_email = CorreoFalso() if correo == "por_defecto" else correo
    return app, sb, app.state.cliente_email


async def _enrolar(app, **sesion):
    async with http(app) as c:
        return await c.post("/auth/mfa/enrolar", headers=bearer(**sesion))


async def test_el_primer_enrolamiento_avisa_por_email_al_administrador_sin_datos_sensibles():
    app, _, correo = _armar()
    r = await _enrolar(app, aal="aal1", totp_hace=None)
    assert r.status_code == 200, r.text
    [mensaje] = correo.enviados
    assert mensaje["destino"] == EMAIL_ADMIN and "verificación" in mensaje["asunto"].lower()
    assert "S3CR3T0" not in mensaje["texto"] and "otpauth" not in mensaje["texto"] and FACTOR not in mensaje["texto"]


async def test_agregar_otro_factor_con_totp_reciente_pasa_y_avisa():
    app, _, correo = _armar(factores=[VERIFICADO])
    r = await _enrolar(app, aal="aal2", totp_hace=30)
    assert r.status_code == 200, r.text
    assert len(correo.enviados) == 1


@pytest.mark.parametrize("totp_hace", [301, 3600, 7 * 3600, None])
async def test_agregar_otro_factor_con_una_sesion_aal2_vieja_pide_reautenticar(totp_hace):
    app, sb, correo = _armar(factores=[VERIFICADO])
    r = await _enrolar(app, aal="aal2", totp_hace=totp_hace)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "reautenticacion_requerida"
    assert ("POST", "/auth/v1/factors") not in [(c.method, c.url.path) for c in sb.llamadas]
    assert correo.enviados == []


@pytest.mark.parametrize("caso", ["sin_cliente_de_email", "proveedor_caido"])
async def test_si_el_aviso_no_sale_el_enrolamiento_igual_responde_bien(caso):
    app, _, _ = _armar(correo=None if caso == "sin_cliente_de_email" else CorreoFalso(falla=True))
    assert (await _enrolar(app, aal="aal1", totp_hace=None)).status_code == 200
