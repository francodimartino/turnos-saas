"""Al resetear el TOTP del owner (baja de su factor), el owner recibe un aviso por email, sin datos sensibles.

El aviso es de mejor esfuerzo: si no hay cliente de email, la dirección no se conoce o el proveedor falla, el reset ya
hecho se responde igual."""

import uuid

import platform_admin as pa
import pytest
from turnos_email import ErrorEmail

from admin_backend.tests.soporte import AuthAdminFalso, app_de_prueba, bearer, http

TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
OWNER = uuid.UUID("00000000-0000-0000-0000-0000000000bb")
CUENTA = uuid.UUID("00000000-0000-0000-0000-0000000000cc")
RUTA = f"/tenants/{TENANT}/owner/reset-totp"
EMAIL_OWNER = "owner@ejemplo.test"


class CorreoFalso:
    def __init__(self, falla=False):
        self.falla = falla
        self.enviados: list[dict] = []

    async def enviar(self, destino, asunto, texto, html=None, *, clave_idempotencia=None, cabeceras=None):
        if self.falla:
            raise ErrorEmail(estado_http=502)
        self.enviados.append({"destino": destino, "asunto": asunto, "texto": texto})


class AuthAdminConEmail(AuthAdminFalso):
    def __init__(self, email=EMAIL_OWNER, falla=False):
        super().__init__()
        self.email = email
        self.falla_email = falla
        self.consultados: list[uuid.UUID] = []

    async def email_de_usuario(self, auth_user_id):
        self.consultados.append(auth_user_id)
        if self.falla_email:
            raise RuntimeError("simulado")
        return self.email


@pytest.fixture
def resultado(monkeypatch):
    async def resetear(pool, cliente, tenant_id, motivo, *, usuario_id, actor_id):
        return pa.ResultadoResetTotp(
            tenant_id=tenant_id, usuario_id=OWNER, factores_eliminados=1, sesiones_cerradas=2, auth_user_id=CUENTA
        )

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)


async def _resetear(app):
    async with http(app) as c:
        return await c.post(RUTA, json={"motivo": "llamada al telefono del alta"}, headers=bearer())


async def test_el_owner_recibe_un_aviso_de_que_se_quito_su_factor(resultado):
    auth_admin, correo = AuthAdminConEmail(), CorreoFalso()
    app, _, _ = app_de_prueba(auth_admin=auth_admin)
    app.state.cliente_email = correo
    r = await _resetear(app)
    assert r.status_code == 200
    assert auth_admin.consultados == [CUENTA]
    [mensaje] = correo.enviados
    assert mensaje["destino"] == EMAIL_OWNER and "verificación" in mensaje["asunto"].lower()
    assert "llamada" not in mensaje["texto"] and str(TENANT) not in mensaje["texto"]


@pytest.mark.parametrize(
    "caso", ["sin_cliente_de_email", "proveedor_caido", "sin_direccion", "consulta_de_cuenta_falla"]
)
async def test_si_el_aviso_no_sale_el_reset_igual_se_responde(resultado, caso):
    auth_admin = AuthAdminConEmail(
        email=None if caso == "sin_direccion" else EMAIL_OWNER, falla=caso == "consulta_de_cuenta_falla"
    )
    app, _, _ = app_de_prueba(auth_admin=auth_admin)
    app.state.cliente_email = None if caso == "sin_cliente_de_email" else CorreoFalso(falla=caso == "proveedor_caido")
    r = await _resetear(app)
    assert r.status_code == 200
    assert r.json()["factores_eliminados"] == 1


async def test_un_cliente_de_auth_sin_busqueda_de_email_no_rompe_el_reset(resultado):
    app, _, _ = app_de_prueba()  # AuthAdminFalso no sabe buscar emails
    app.state.cliente_email = CorreoFalso()
    assert (await _resetear(app)).status_code == 200
    assert app.state.cliente_email.enviados == []


async def test_un_reset_que_falla_sin_borrar_nada_no_avisa(monkeypatch):
    async def resetear(*args, **kwargs):
        raise pa.FactoresNoDisponibles("f")

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    app, _, _ = app_de_prueba(auth_admin=AuthAdminConEmail())
    app.state.cliente_email = correo = CorreoFalso()
    assert (await _resetear(app)).status_code == 502
    assert correo.enviados == []


def _falla_tras_borrar(clase):
    falla = clase("a medias")
    falla.auth_user_id, falla.factores_borrados = CUENTA, 1
    return falla


@pytest.mark.parametrize(("clase", "estado"), [(pa.FactoresNoDisponibles, 502), (pa.SesionesNoCerradasTrasBorrar, 502)])
async def test_un_reset_que_falla_despues_de_borrar_un_factor_igual_avisa_al_owner(monkeypatch, clase, estado):
    async def resetear(*args, **kwargs):
        raise _falla_tras_borrar(clase)

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    auth_admin, correo = AuthAdminConEmail(), CorreoFalso()
    app, _, _ = app_de_prueba(auth_admin=auth_admin)
    app.state.cliente_email = correo
    r = await _resetear(app)
    assert r.status_code == estado
    assert auth_admin.consultados == [CUENTA]
    [mensaje] = correo.enviados
    assert mensaje["destino"] == EMAIL_OWNER


async def test_un_reset_que_falla_al_registrar_el_resultado_tras_borrar_igual_avisa_al_owner(monkeypatch):
    async def resetear(*args, **kwargs):
        falla = RuntimeError("no se pudo registrar")
        falla.auth_user_id, falla.factores_borrados = CUENTA, 1  # type: ignore[attr-defined]
        raise falla

    monkeypatch.setattr(pa, "resetear_totp_owner", resetear)
    auth_admin, correo = AuthAdminConEmail(), CorreoFalso()
    app, _, _ = app_de_prueba(auth_admin=auth_admin)
    app.state.cliente_email = correo
    async with http(app) as c:
        try:
            r = await c.post(RUTA, json={"motivo": "llamada al telefono del alta"}, headers=bearer())
            assert r.status_code >= 500
        except RuntimeError:
            pass  # el servidor de prueba propaga la excepción sin manejar
    assert [m["destino"] for m in correo.enviados] == [EMAIL_OWNER]
