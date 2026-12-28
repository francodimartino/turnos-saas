"""Cliente HTTP de la Auth Admin API de Supabase, con el transporte de httpx simulado (sin red ni credenciales)."""

import json
import secrets
import uuid

import httpx
import pytest

from platform_auth import EmailEnUso, ErrorCambioEmail, ErrorInvitacion, SupabaseAuthAdmin

URL = "https://proyecto.invalid"
CLAVE = secrets.token_urlsafe(32)  # efímera: se genera en cada corrida
EMAIL = "persona@ejemplo.invalid"


def _cliente(handler, **kw):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SupabaseAuthAdmin(URL, CLAVE, http=http, **kw)


async def test_invita_con_service_role_y_devuelve_el_id():
    nuevo = uuid.uuid4()
    vistos = []

    def handler(request: httpx.Request):
        vistos.append(request)
        return httpx.Response(200, json={"id": str(nuevo), "email": EMAIL})

    assert await _cliente(handler).invitar_por_email(EMAIL) == nuevo
    req = vistos[0]
    assert req.method == "POST"
    assert str(req.url) == f"{URL}/auth/v1/invite"
    assert req.headers["authorization"] == f"Bearer {CLAVE}"
    assert req.headers["apikey"] == CLAVE
    assert json.loads(req.content) == {"email": EMAIL}


async def test_redirect_to_va_como_query():
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(200, json={"id": str(uuid.uuid4())})

    await _cliente(handler, redirect_to="https://app.invalid/aceptar").invitar_por_email(EMAIL)
    assert vistos[0].url.params["redirect_to"] == "https://app.invalid/aceptar"


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
async def test_errores_transitorios_son_reintentables(status):
    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(lambda r: httpx.Response(status, json={"msg": "x"})).invitar_por_email(EMAIL)
    assert e.value.reintentable is True


async def test_fallo_de_red_es_reintentable():
    def handler(request):
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(handler).invitar_por_email(EMAIL)
    assert e.value.reintentable is True


async def test_timeout_es_reintentable():
    def handler(request):
        raise httpx.ReadTimeout("lento", request=request)

    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(handler).invitar_por_email(EMAIL)
    assert e.value.reintentable is True


@pytest.mark.parametrize("status", [400, 401, 403, 422])
async def test_errores_permanentes_no_son_reintentables(status):
    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(lambda r: httpx.Response(status, json={"msg": "x"})).invitar_por_email(EMAIL)
    assert e.value.reintentable is False


@pytest.mark.parametrize("estado", [400, 409, 422])
@pytest.mark.parametrize("codigo", ["email_exists", "user_already_exists"])
async def test_una_cuenta_existente_se_distingue_de_los_demas_rechazos(estado, codigo):
    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(lambda r: httpx.Response(estado, json={"error_code": codigo})).invitar_por_email(EMAIL)
    assert e.value.cuenta_existente is True and e.value.reintentable is False
    assert EMAIL not in str(e.value)


@pytest.mark.parametrize(
    ("estado", "cuerpo"),
    [
        (401, {"error_code": "bad_jwt"}),
        (403, {"error_code": "not_admin"}),
        (422, {"error_code": "email_address_invalid"}),
        (422, {"msg": "email_exists en el texto, no en el código"}),
        (400, "no es un objeto"),
        (422, {"error_code": ["email_exists"]}),
    ],
)
async def test_los_otros_rechazos_no_son_cuenta_existente(estado, cuerpo):
    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(lambda r: httpx.Response(estado, json=cuerpo)).invitar_por_email(EMAIL)
    assert e.value.cuenta_existente is False and e.value.reintentable is False


async def test_respuesta_sin_id_valido_es_error_no_reintentable():
    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(lambda r: httpx.Response(200, json={"id": "no-es-uuid"})).invitar_por_email(EMAIL)
    assert e.value.reintentable is False


async def test_los_errores_no_filtran_la_clave_ni_el_email():
    def handler(request):
        return httpx.Response(500, text=f"fallo con {EMAIL} y {CLAVE}")

    with pytest.raises(ErrorInvitacion) as e:
        await _cliente(handler).invitar_por_email(EMAIL)
    assert CLAVE not in str(e.value)
    assert EMAIL not in str(e.value)


def test_desde_entorno_lee_url_y_clave(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", URL + "/")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", CLAVE)
    assert SupabaseAuthAdmin.desde_entorno(http=httpx.AsyncClient()).base_url == URL


def test_desde_entorno_sin_variables_falla(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    with pytest.raises(ValueError):
        SupabaseAuthAdmin.desde_entorno(http=httpx.AsyncClient())


def test_repr_no_expone_la_clave():
    assert CLAVE not in repr(SupabaseAuthAdmin(URL, CLAVE, http=httpx.AsyncClient()))


async def test_el_nombre_viaja_como_user_metadata_full_name():
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(200, json={"id": str(uuid.uuid4())})

    await _cliente(handler).invitar_por_email(EMAIL, "Ana Pérez")
    assert json.loads(vistos[0].content) == {"email": EMAIL, "data": {"full_name": "Ana Pérez"}}


# --- cambiar el email de acceso ---------------------------------------------------------------------------------


async def test_cambia_el_email_ya_confirmado_con_la_service_role():
    cuenta = uuid.uuid4()
    vistos = []

    def handler(request: httpx.Request):
        vistos.append(request)
        return httpx.Response(200, json={"id": str(cuenta), "email": EMAIL})

    await _cliente(handler).cambiar_email(cuenta, EMAIL)
    req = vistos[0]
    assert req.method == "PUT"
    assert str(req.url) == f"{URL}/auth/v1/admin/users/{cuenta}"
    assert req.headers["authorization"] == f"Bearer {CLAVE}"
    assert json.loads(req.content) == {"email": EMAIL, "email_confirm": True}


@pytest.mark.parametrize("cuerpo", [{"error_code": "email_exists"}, {"code": "user_already_exists"}])
async def test_un_email_de_otra_cuenta_es_un_error_de_dominio(cuerpo):
    with pytest.raises(EmailEnUso):
        await _cliente(lambda r: httpx.Response(422, json=cuerpo)).cambiar_email(uuid.uuid4(), EMAIL)


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
async def test_los_fallos_transitorios_del_cambio_son_reintentables(status):
    with pytest.raises(ErrorCambioEmail) as e:
        await _cliente(lambda r: httpx.Response(status, json={"msg": "x"})).cambiar_email(uuid.uuid4(), EMAIL)
    assert e.value.reintentable is True


@pytest.mark.parametrize("respuesta", [(400, {"msg": "x"}), (404, {}), (422, {"error_code": "otro"}), (422, None)])
async def test_los_rechazos_del_cambio_no_son_reintentables(respuesta):
    status, cuerpo = respuesta

    def handler(request):
        return httpx.Response(status, json=cuerpo) if cuerpo is not None else httpx.Response(status, text="no json")

    with pytest.raises(ErrorCambioEmail) as e:
        await _cliente(handler).cambiar_email(uuid.uuid4(), EMAIL)
    assert e.value.reintentable is False


async def test_el_cambio_sin_red_es_reintentable_y_los_errores_no_filtran_datos():
    def handler(request):
        raise httpx.ConnectError(f"sin red {EMAIL} {CLAVE}", request=request)

    with pytest.raises(ErrorCambioEmail) as e:
        await _cliente(handler).cambiar_email(uuid.uuid4(), EMAIL)
    assert e.value.reintentable is True
    assert EMAIL not in str(e.value) and CLAVE not in str(e.value)


async def test_el_cambio_exige_un_uuid_real_y_no_llama_a_la_api():
    llamadas = []
    cliente = _cliente(lambda r: llamadas.append(r) or httpx.Response(200, json={}))
    with pytest.raises(ValueError):
        await cliente.cambiar_email("../otra-cuenta", EMAIL)  # type: ignore[arg-type]
    assert llamadas == []


async def test_email_de_usuario_lee_el_email_de_la_cuenta_con_la_service_role():
    cuenta = uuid.uuid4()
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(200, json={"id": str(cuenta), "email": EMAIL})

    assert await _cliente(handler).email_de_usuario(cuenta) == EMAIL
    assert vistos[0].method == "GET" and vistos[0].url.path == f"/auth/v1/admin/users/{cuenta}"
    assert vistos[0].headers["authorization"] == f"Bearer {CLAVE}"


@pytest.mark.parametrize(
    "respuesta",
    [
        httpx.Response(404),
        httpx.Response(500),
        httpx.Response(200, json={"id": "x"}),
        httpx.Response(200, json={"email": 7}),
        httpx.Response(200, json={"email": "sin-arroba"}),
        httpx.Response(200, content=b"no es json"),
        httpx.Response(200, json=["lista"]),
    ],
)
async def test_email_de_usuario_devuelve_none_ante_cualquier_respuesta_inutilizable(respuesta):
    assert await _cliente(lambda r: respuesta).email_de_usuario(uuid.uuid4()) is None


async def test_email_de_usuario_devuelve_none_si_no_hay_red():
    def handler(request):
        raise httpx.ConnectError("sin red", request=request)

    assert await _cliente(handler).email_de_usuario(uuid.uuid4()) is None
