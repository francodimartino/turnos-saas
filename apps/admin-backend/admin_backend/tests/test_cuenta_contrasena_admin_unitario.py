"""Quien administra la plataforma cambia su propia contraseña: segundo factor reciente, contraseña actual, política,
tope de intentos por cuenta y por IP, cierre de las demás sesiones, auditoría, aviso por email y eventos sin datos.
Supabase Auth es simulado."""

import secrets
import uuid

import pytest
from turnos_email import ErrorEmail
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales

from admin_backend.tests.soporte import ORIGEN, app_de_prueba, bearer, config_prueba, http, sesion_json

EMAIL = "marta.gomez@ejemplo.test"
RUTA = "/cuenta/contrasena"


def _clave() -> str:
    """Una contraseña que cumple la política, distinta en cada llamada."""
    return "Aa1!" + secrets.token_urlsafe(14)


ACTUAL = _clave()
NUEVA = _clave()
# Las que la política tiene que rechazar, armadas en cada corrida: corta, larga, común, con el email y del producto.
DEBILES = (
    "c" * 5,
    "a" * 129,
    "".join(("pass", "word", str(1234))),
    f"{EMAIL.partition('@')[0]}.{2026}!",
    "-".join(["admin"] * 2 + [str(2026)]),
)


class CorreoFalso:
    def __init__(self, falla=False):
        self.falla = falla
        self.enviados: list[dict] = []

    async def enviar(self, destino, asunto, texto, html=None, *, clave_idempotencia=None, cabeceras=None):
        if self.falla:
            raise ErrorEmail(estado_http=502)
        self.enviados.append({"destino": destino, "asunto": asunto, "texto": texto})


@pytest.fixture
def eventos():
    with capturar_eventos() as capturados:
        yield capturados


def _app(*, correo=None, **config):
    app, sb, pool = app_de_prueba(config=config_prueba(**config))
    app.state.cliente_email = correo
    sb.responder("GET", "/auth/v1/user", 200, {"id": str(uuid.uuid4()), "email": EMAIL})
    sb.responder("POST", "/auth/v1/token", 200, sesion_json())
    sb.responder("POST", "/auth/v1/logout", 204)
    sb.responder("PUT", "/auth/v1/user", 200, {"id": "usuario"})
    return app, sb, pool


async def _pedir(app, *, actual=ACTUAL, nueva=NUEVA, cabeceras=None, **jwt):
    async with http(app) as c:
        return await c.post(
            RUTA,
            json={"contrasena_actual": actual, "contrasena_nueva": nueva},
            headers={**(bearer(**jwt) if cabeceras is None else cabeceras), "Origin": ORIGEN},
        )


def _rutas(sb):
    return [(r.method, r.url.path, r.url.params.get("scope")) for r in sb.llamadas]


def _cambio(sb) -> bool:
    return ("PUT", "/auth/v1/user", None) in _rutas(sb)


def _codigo(r):
    return r.json()["detail"]["codigo"]


async def test_cambia_la_contrasena_cierra_las_demas_sesiones_audita_y_avisa(eventos):
    correo = CorreoFalso()
    app, sb, pool = _app(correo=correo)
    r = await _pedir(app)
    assert r.status_code == 200 and r.json() == {"otras_sesiones_cerradas": True}
    assert r.headers["cache-control"] == "no-store"
    assert _rutas(sb)[-1] == ("POST", "/auth/v1/logout", "others")
    assert _cambio(sb)
    filas = [a for a in pool.conn.auditados if "auth_password_changed" in a]
    assert len(filas) == 1
    assert ACTUAL not in str(pool.conn.auditados) and NUEVA not in str(pool.conn.auditados)
    assert [m["destino"] for m in correo.enviados] == [EMAIL]
    assert ACTUAL not in str(correo.enviados) and NUEVA not in str(correo.enviados)
    assert ACTUAL not in r.text and NUEVA not in r.text
    [evento] = eventos.de("cambio_credenciales")
    assert (evento["resultado"], evento["recurso"], evento["motivo"]) == ("ok", "cuenta", "contrasena_cambiada")
    for e in eventos.todos():
        sin_datos_personales(e, EMAIL, "marta.gomez", ACTUAL, NUEVA)


async def test_sin_sesion_no_llega_a_nada():
    app, sb, _ = _app()
    r = await _pedir(app, cabeceras={})
    assert r.status_code == 401 and sb.llamadas == []


@pytest.mark.parametrize(
    ("jwt", "estado"), [({"is_platform_admin": False}, 403), ({"aal": "aal1", "totp_hace": None}, 403)]
)
async def test_sin_rol_o_sin_segundo_factor_no_puede(jwt, estado):
    app, sb, _ = _app()
    r = await _pedir(app, **jwt)
    assert r.status_code == estado and sb.llamadas == []


async def test_quien_ya_no_es_administrador_no_puede_aunque_su_token_lo_diga():
    app, sb, pool = _app()
    pool.conn.es_admin = False
    r = await _pedir(app)
    assert r.status_code == 403 and sb.llamadas == []


@pytest.mark.parametrize("totp_hace", [None, 301, 10_000])
async def test_sin_segundo_factor_reciente_pide_reautenticarse_y_no_toca_nada(totp_hace):
    app, sb, _ = _app()
    r = await _pedir(app, totp_hace=totp_hace)
    assert r.status_code == 403 and _codigo(r) == "reautenticacion_requerida"
    assert sb.llamadas == []


async def test_la_contrasena_actual_incorrecta_no_cambia_nada(eventos):
    correo = CorreoFalso()
    app, sb, pool = _app(correo=correo)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    r = await _pedir(app)
    assert r.status_code == 400 and _codigo(r) == "contrasena_actual_incorrecta"
    assert not _cambio(sb) and correo.enviados == []
    assert not [a for a in pool.conn.auditados if "auth_password_changed" in a]
    [evento] = eventos.de("cambio_credenciales")
    assert (evento["resultado"], evento["motivo"]) == ("fallido", "contrasena_actual_incorrecta")


async def test_los_intentos_fallidos_tienen_tope_por_cuenta():
    app, sb, _ = _app(login_limite_email=3, login_limite_ip=100)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    admin = uuid.uuid4()
    for _ in range(3):
        assert (await _pedir(app, user_id=admin)).status_code == 400
    antes = len(sb.llamadas)
    r = await _pedir(app, user_id=admin)
    assert r.status_code == 429 and _codigo(r) == "demasiados_intentos"
    assert int(r.headers["retry-after"]) >= 1
    assert len(sb.llamadas) == antes


async def test_los_intentos_fallidos_tienen_tope_por_ip_aunque_cambie_la_cuenta(eventos):
    app, sb, _ = _app(login_limite_email=100, login_limite_ip=2)
    sb.responder("POST", "/auth/v1/token", 400, {"error": "invalid_grant"})
    for _ in range(2):
        assert (await _pedir(app)).status_code == 400
    antes = len(sb.llamadas)
    r = await _pedir(app)
    assert r.status_code == 429 and len(sb.llamadas) == antes
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "limite_intentos"


@pytest.mark.parametrize("nueva", DEBILES, ids=["corta", "larga", "comun", "del_email", "del_producto"])
async def test_una_contrasena_que_no_cumple_la_politica_no_se_cambia(nueva):
    app, sb, _ = _app()
    r = await _pedir(app, nueva=nueva)
    assert r.status_code == 422 and _codigo(r) == "contrasena_debil"
    assert not _cambio(sb)
    assert nueva not in r.text


async def test_la_nueva_tiene_que_ser_distinta_de_la_actual():
    app, sb, _ = _app()
    r = await _pedir(app, nueva=ACTUAL)
    assert r.status_code == 422 and _codigo(r) == "contrasena_igual_a_la_actual"
    assert not _cambio(sb)


async def test_un_cuerpo_invalido_no_devuelve_lo_que_se_mando():
    app, sb, _ = _app()
    async with http(app) as c:
        r = await c.post(RUTA, json={"contrasena_nueva": NUEVA}, headers={**bearer(), "Origin": ORIGEN})
    assert r.status_code == 422 and NUEVA not in r.text and sb.llamadas == []


@pytest.mark.parametrize("estado", [500, 401])
async def test_si_no_se_cierran_las_demas_sesiones_dice_que_la_contrasena_si_cambio(eventos, estado):
    correo = CorreoFalso()
    app, sb, pool = _app(correo=correo)

    original = sb._atender

    def atender(request):
        if request.url.path == "/auth/v1/logout" and request.url.params.get("scope") == "others":
            sb.llamadas.append(request)
            return __import__("httpx").Response(estado, json={"msg": "x"})
        return original(request)

    sb.cliente_http._transport.handler = atender
    r = await _pedir(app)
    assert r.status_code == 502 and _codigo(r) == "sesiones_no_cerradas"
    assert _cambio(sb)
    assert [a for a in pool.conn.auditados if "auth_password_changed" in a]
    assert correo.enviados
    assert eventos.de("cambio_credenciales")[-1]["motivo"] == "sesiones_no_cerradas"


async def test_el_aviso_manda_a_soporte_y_no_a_quien_administre_un_negocio():
    correo = CorreoFalso()
    app, _, _ = _app(correo=correo)
    assert (await _pedir(app)).status_code == 200
    [mensaje] = correo.enviados
    assert "avisale enseguida a soporte" in mensaje["texto"]
    assert "negocio" not in mensaje["texto"]


@pytest.mark.parametrize("correo", [None, CorreoFalso(falla=True)])
async def test_si_el_aviso_no_sale_el_cambio_igual_se_responde(correo):
    app, sb, _ = _app(correo=correo)
    assert (await _pedir(app)).status_code == 200
