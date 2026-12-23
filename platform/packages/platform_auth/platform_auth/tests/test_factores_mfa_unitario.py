"""Factores MFA por la Auth Admin API: listado de TOTP y borrado, con el transporte de httpx simulado."""

import secrets
import uuid

import httpx
import pytest

from platform_auth import ErrorFactoresMfa, SupabaseAuthAdmin

URL = "https://proyecto.invalid"
CLAVE = secrets.token_urlsafe(32)
USUARIO = uuid.uuid4()


def _cliente(handler):
    return SupabaseAuthAdmin(URL, CLAVE, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_lista_solo_los_factores_totp_del_usuario():
    totp_a, totp_b, telefono = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(
            200,
            json={
                "id": str(USUARIO),
                "factors": [
                    {"id": str(totp_a), "factor_type": "totp", "status": "verified"},
                    {"id": str(telefono), "factor_type": "phone", "status": "verified"},
                    {"id": str(totp_b), "factor_type": "totp", "status": "unverified"},
                ],
            },
        )

    assert await _cliente(handler).listar_factores_totp(USUARIO) == [str(totp_a), str(totp_b)]
    assert vistos[0].method == "GET" and vistos[0].url.path == f"/auth/v1/admin/users/{USUARIO}"
    assert vistos[0].headers["authorization"] == f"Bearer {CLAVE}"


@pytest.mark.parametrize("cuerpo", [{"id": "x"}, {"id": "x", "factors": None}, {"id": "x", "factors": []}])
async def test_sin_factores_es_lista_vacia(cuerpo):
    assert await _cliente(lambda r: httpx.Response(200, json=cuerpo)).listar_factores_totp(USUARIO) == []


async def test_cuenta_inexistente_es_lista_vacia():
    assert await _cliente(lambda r: httpx.Response(404, json={})).listar_factores_totp(USUARIO) == []


@pytest.mark.parametrize(
    "respuesta",
    [
        httpx.Response(500, json={}),
        httpx.Response(401, json={}),
        httpx.Response(200, content=b"no es json"),
        httpx.Response(200, json=["lista"]),
        httpx.Response(200, json={"factors": [{"factor_type": "totp"}]}),
        httpx.Response(200, json={"factors": [{"id": "no-uuid", "factor_type": "totp"}]}),
        httpx.Response(200, json={"factors": ["texto"]}),
    ],
)
async def test_respuesta_inesperada_al_listar_es_error_de_factores_sin_filtrar_el_cuerpo(respuesta):
    with pytest.raises(ErrorFactoresMfa) as e:
        await _cliente(lambda r: respuesta).listar_factores_totp(USUARIO)
    assert CLAVE not in str(e.value)


async def test_red_caida_al_listar_o_borrar_es_error_de_factores():
    def handler(request):
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(ErrorFactoresMfa):
        await _cliente(handler).listar_factores_totp(USUARIO)
    with pytest.raises(ErrorFactoresMfa):
        await _cliente(handler).eliminar_factor(USUARIO, str(uuid.uuid4()))


async def test_elimina_el_factor_por_su_ruta():
    factor = uuid.uuid4()
    vistos = []

    def handler(request):
        vistos.append(request)
        return httpx.Response(200, json={})

    assert await _cliente(handler).eliminar_factor(USUARIO, str(factor)) is True
    assert vistos[0].method == "DELETE"
    assert vistos[0].url.path == f"/auth/v1/admin/users/{USUARIO}/factors/{factor}"


async def test_factor_ya_borrado_es_false_y_otro_fallo_es_error():
    assert await _cliente(lambda r: httpx.Response(404, json={})).eliminar_factor(USUARIO, str(uuid.uuid4())) is False
    with pytest.raises(ErrorFactoresMfa):
        await _cliente(lambda r: httpx.Response(500, json={})).eliminar_factor(USUARIO, str(uuid.uuid4()))


async def test_ids_que_no_son_uuid_no_llegan_a_la_ruta():
    llamadas = []
    cliente = _cliente(lambda r: llamadas.append(r) or httpx.Response(200, json={}))
    with pytest.raises(ValueError):
        await cliente.eliminar_factor(USUARIO, "../../admin/users")
    with pytest.raises(ValueError):
        await cliente.eliminar_factor("no-uuid", str(uuid.uuid4()))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        await cliente.listar_factores_totp("no-uuid")  # type: ignore[arg-type]
    assert llamadas == []
