"""El límite de 72 bytes de bcrypt no le llega a la persona: una contraseña más larga se reduce igual cada vez."""

import json
import secrets
import unicodedata

import httpx
import pytest

from turnos_supabase_proxy import ClienteSupabaseAuth, para_gotrue

URL = "https://proyecto.supabase.co"
SESION = {"access_token": "a-1", "refresh_token": "r-1", "expires_in": 3600, "user": {"factors": []}}


def test_hasta_72_bytes_se_manda_tal_cual():
    assert para_gotrue("a" * 72) == "a" * 72
    assert para_gotrue("ñ" * 36) == "ñ" * 36  # 72 bytes justos


def test_mas_de_72_bytes_se_reduce_a_algo_que_bcrypt_acepta_y_siempre_igual():
    larga = "ñandú pingüino cigüeña ñoño mañana ñu camión águila " * 2
    assert len(larga) < 128 and len(larga.encode()) > 72
    reducida = para_gotrue(larga)
    assert len(reducida.encode()) <= 72 and larga not in reducida
    assert para_gotrue(larga) == reducida
    assert para_gotrue(larga + "x") != reducida


def test_la_misma_frase_con_acentos_compuestos_o_descompuestos_da_lo_mismo():
    larga = "una frase muy larga con ñ y acentos: camión, pingüino, cigüeña, árbol, ñandú, mañana"
    assert para_gotrue(unicodedata.normalize("NFC", larga)) == para_gotrue(unicodedata.normalize("NFD", larga))


@pytest.mark.parametrize("operacion", ["login", "cambiar", "invitacion"])
async def test_todas_las_vias_mandan_la_misma_forma_reducida(operacion):
    larga = "ñ" * 60 + secrets.token_hex(4)
    cuerpos: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        cuerpos.append(json.loads(request.content or b"{}"))
        return httpx.Response(200, json=SESION)

    cliente = ClienteSupabaseAuth(URL, "anon", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    if operacion == "login":
        await cliente.login_password("a@ejemplo.test", larga)
    elif operacion == "cambiar":
        await cliente.cambiar_contrasena("a-1", larga)
    else:
        await cliente.aceptar_invitacion("token-hash-de-prueba", larga)
    enviadas = [c.get("password") for c in cuerpos if "password" in c]
    assert enviadas == [para_gotrue(larga)]
    assert larga not in json.dumps(cuerpos)
