"""Cada cliente HTTP saliente corta una respuesta más grande que el tope y la informa como falla de su proveedor.

Los clientes se arman como en producción (con `transporte_seguro_para`): solo se reemplazan la red y el DNS.
"""

import asyncio
import gzip
import socket
import uuid

import httpx
import pytest
from platform_auth.auth_admin import ErrorInvitacion, SupabaseAuthAdmin
from platform_auth.jwks import ProveedorJWKS
from platform_calendar.google import CalendarioGoogle, ErrorRedCalendar
from platform_notifications.telegram import ErrorEnvio, TelegramAdapter
from platform_secrets import Secreto
from turnos_almacenamiento.cliente import AlmacenamientoNoDisponible, ClienteAlmacenamiento
from turnos_email.cliente import ClienteEmail
from turnos_email.config import ConfigEmail
from turnos_email.errores import ErrorEmail
from turnos_proteccion_login.turnstile import TurnstileNoDisponible, VerificadorTurnstile
from turnos_seguridad_http import (
    MAXIMO_BYTES_RESPUESTA,
    RespuestaDemasiadoGrande,
    transporte_seguro_para,
)
from turnos_supabase_proxy.cliente import AuthNoDisponible, ClienteSupabaseAuth

SUPABASE = "https://abc.supabase.co"
ENORME = b"x" * (MAXIMO_BYTES_RESPUESTA + 1)


class _Partes(httpx.AsyncByteStream):
    """Cuerpo sin `Content-Length` que llega de a partes y cuenta cuántas se pidieron."""

    def __init__(self, parte: bytes, cantidad: int) -> None:
        self.parte, self.cantidad, self.entregadas, self.cerrado = parte, cantidad, 0, False

    async def __aiter__(self):
        for _ in range(self.cantidad):
            self.entregadas += 1
            yield self.parte

    async def aclose(self) -> None:
        self.cerrado = True


@pytest.fixture
def red(monkeypatch):
    """Reemplaza la red por una respuesta fija y el DNS por una dirección pública."""
    respuesta = {"cuerpo": ENORME, "cabeceras": {}, "estado": 200, "pedidos": []}

    def atender(pedido: httpx.Request) -> httpx.Response:
        respuesta["pedidos"].append(pedido)
        cuerpo = respuesta["cuerpo"]
        flujo = cuerpo if isinstance(cuerpo, _Partes) else _Partes(cuerpo, 1)
        return httpx.Response(respuesta["estado"], headers=respuesta["cabeceras"], stream=flujo)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda *a, **k: httpx.MockTransport(atender))
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    return respuesta


def _pedir(**kw) -> httpx.Response:
    async def probar() -> httpx.Response:
        async with httpx.AsyncClient(transport=transporte_seguro_para(SUPABASE, **kw)) as cliente:
            return await cliente.get(f"{SUPABASE}/x")

    return asyncio.run(probar())


def test_el_tope_es_de_dos_mebibytes():
    assert MAXIMO_BYTES_RESPUESTA == 2 * 1024 * 1024


def test_una_respuesta_justo_en_el_tope_llega_entera(red):
    red["cuerpo"] = ENORME[:-1]
    assert _pedir().content == ENORME[:-1]


def test_un_byte_de_mas_corta(red):
    with pytest.raises(RespuestaDemasiadoGrande):
        _pedir()


def test_deja_de_leer_apenas_supera_el_tope_y_cierra(red):
    flujo = _Partes(b"x" * (64 * 1024), 10_000)
    red["cuerpo"] = flujo
    with pytest.raises(RespuestaDemasiadoGrande):
        _pedir()
    assert flujo.entregadas == MAXIMO_BYTES_RESPUESTA // (64 * 1024) + 1
    assert flujo.cerrado


def test_una_respuesta_comprimida_chica_se_entrega_descomprimida(red):
    red["cuerpo"] = gzip.compress(b'{"ok": true}')
    red["cabeceras"] = {"content-encoding": "gzip"}
    assert _pedir().json() == {"ok": True}
    assert red["pedidos"][0].headers["accept-encoding"] == "gzip"


def test_cuenta_los_bytes_ya_descomprimidos(red):
    red["cuerpo"] = gzip.compress(b"0" * (MAXIMO_BYTES_RESPUESTA * 20))
    assert len(red["cuerpo"]) < MAXIMO_BYTES_RESPUESTA
    red["cabeceras"] = {"content-encoding": "gzip"}
    with pytest.raises(RespuestaDemasiadoGrande):
        _pedir()


@pytest.mark.parametrize(("codificacion", "cuerpo"), [("br", b"abc"), ("gzip", b"esto no es gzip")])
def test_una_codificacion_que_no_se_puede_leer_es_un_error_de_httpx(red, codificacion, cuerpo):
    red["cuerpo"] = cuerpo
    red["cabeceras"] = {"content-encoding": codificacion}
    with pytest.raises(httpx.DecodingError):
        _pedir()


def test_el_transporte_local_de_desarrollo_tambien_tiene_tope(red):
    async def probar() -> None:
        transporte = transporte_seguro_para("http://localhost:54321", entorno={})
        async with httpx.AsyncClient(transport=transporte) as cliente:
            await cliente.get("http://localhost:54321/x")

    with pytest.raises(RespuestaDemasiadoGrande):
        asyncio.run(probar())


def test_email(red):
    async def probar() -> None:
        cliente = ClienteEmail(ConfigEmail(api_key="re_x", remitente="a@agendemos.ar"))
        try:
            await cliente.enviar("b@ejemplo.com", "asunto", "texto")
        finally:
            await cliente.cerrar()

    with pytest.raises(ErrorEmail):
        asyncio.run(probar())
    assert len(red["pedidos"]) == 1


@pytest.mark.parametrize("reutilizar", [True, False])
def test_turnstile(red, reutilizar):
    async def probar() -> None:
        await VerificadorTurnstile("secreto", reutilizar_cliente=reutilizar).verificar("token")

    with pytest.raises(TurnstileNoDisponible):
        asyncio.run(probar())


def test_supabase_auth(red):
    with pytest.raises(AuthNoDisponible):
        asyncio.run(ClienteSupabaseAuth(SUPABASE, "anon").login_password("a@ejemplo.com", "x"))


def test_supabase_auth_admin(red):
    async def probar() -> None:
        async with httpx.AsyncClient(transport=transporte_seguro_para(SUPABASE)) as http:
            await SupabaseAuthAdmin(SUPABASE, "clave", http=http).invitar_por_email("a@ejemplo.com")

    with pytest.raises(ErrorInvitacion) as error:
        asyncio.run(probar())
    assert error.value.reintentable


def test_almacenamiento(red):
    async def probar() -> None:
        cliente = ClienteAlmacenamiento(SUPABASE, "clave")
        try:
            await cliente.existe_bucket()
        finally:
            await cliente.cerrar()

    with pytest.raises(AlmacenamientoNoDisponible):
        asyncio.run(probar())


def test_telegram(red):
    async def probar() -> None:
        transporte = transporte_seguro_para("https://api.telegram.org")
        async with httpx.AsyncClient(transport=transporte) as http:
            await TelegramAdapter("123:abc", http).send_message("1", "hola")

    with pytest.raises(ErrorEnvio) as error:
        asyncio.run(probar())
    assert error.value.codigo == "red"


@pytest.mark.parametrize("operacion", ["token", "revocacion"])
def test_google(red, operacion):
    async def probar() -> None:
        async with httpx.AsyncClient(transport=transporte_seguro_para()) as http:
            config = type("Config", (), {"client_id": "id", "client_secret": "s"})()
            calendario = CalendarioGoogle(config, None, http)
            if operacion == "token":
                await calendario._pedir_token({"grant_type": "refresh_token", "refresh_token": "r"})
            else:
                await calendario.revocar_credencial(Secreto("r"))

    with pytest.raises(ErrorRedCalendar):
        asyncio.run(probar())


def test_google_eventos(red):
    async def probar() -> None:
        async with httpx.AsyncClient(transport=transporte_seguro_para()) as http:
            integracion = uuid.uuid4()
            cache = {integracion: (Secreto("t"), 1e12)}
            calendario = CalendarioGoogle(None, None, http, cache_tokens=cache)
            await calendario._evento(integracion, "DELETE", "ev1")

    with pytest.raises(ErrorRedCalendar):
        asyncio.run(probar())


def test_jwks(red):
    async def probar() -> None:
        url = f"{SUPABASE}/auth/v1/.well-known/jwks.json"
        proveedor = ProveedorJWKS(url, transporte=transporte_seguro_para(url))
        await proveedor.abrir()
        try:
            await proveedor.refrescar()
        finally:
            await proveedor.cerrar()

    with pytest.raises(RespuestaDemasiadoGrande):
        asyncio.run(probar())


@pytest.mark.parametrize("sobran", [1, 8, 20])
def test_una_respuesta_comprimida_y_cortada_es_un_error(red, sobran):
    """Sin el final del gzip lo descomprimido puede estar incompleto: no se entrega como si fuera la respuesta."""
    red["cuerpo"] = gzip.compress(b'{"ok": true, "datos": "0123456789"}')[:-sobran]
    red["cabeceras"] = {"content-encoding": "gzip"}
    with pytest.raises(httpx.DecodingError):
        _pedir()


class _EnPartes(_Partes):
    """Cuerpo que llega en las partes dadas."""

    def __init__(self, *partes: bytes) -> None:
        super().__init__(b"", len(partes))
        self.partes = partes

    async def __aiter__(self):
        for parte in self.partes:
            yield parte


@pytest.mark.parametrize("juntas", [True, False])
@pytest.mark.parametrize("sobran", [0, 8])
def test_lo_que_sigue_al_final_del_gzip_es_un_error(red, juntas, sobran):
    """Un gzip de varios miembros se leería solo hasta el primero: lo que sigue, entero o cortado, no se ignora."""
    primera, segunda = gzip.compress(b'{"ok": true}'), gzip.compress(b'{"resto": "0123456789"}')
    segunda = segunda[: len(segunda) - sobran]
    red["cuerpo"] = primera + segunda if juntas else _EnPartes(primera, segunda)
    red["cabeceras"] = {"content-encoding": "gzip"}
    with pytest.raises(httpx.DecodingError):
        _pedir()


def test_una_respuesta_sin_cuerpo_que_se_declara_comprimida_no_es_un_error(red):
    red["cuerpo"] = b""
    red["cabeceras"] = {"content-encoding": "gzip"}
    assert _pedir().content == b""
