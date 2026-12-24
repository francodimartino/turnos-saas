"""Los clientes HTTP del bot salen por `TransporteSeguro`: un destino privado o ajeno falla sin enviar el pedido."""

import secrets

import httpx
import pytest
from platform_notifications import ErrorEnvio, TelegramAdapter
from turnos_config import ConfigInvalida

from turnos_bot import compartido
from turnos_bot.app import crear_app
from turnos_bot.compartido import crear_cliente_http
from turnos_bot.despachador import Recursos
from turnos_bot.reserva import liberados


async def _privado(host: str) -> list[str]:
    return ["10.0.0.5"]


async def _publico(host: str) -> list[str]:
    return ["93.184.216.34"]


class _Espia:
    def __init__(self) -> None:
        self.pedidos: list[httpx.Request] = []

    def transporte(self) -> httpx.MockTransport:
        def manejar(pedido: httpx.Request) -> httpx.Response:
            self.pedidos.append(pedido)
            return httpx.Response(200, json={"ok": True})

        return httpx.MockTransport(manejar)


@pytest.fixture(autouse=True)
def _fuera_de_produccion(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("CALENDAR_OAUTH_ENTORNO", raising=False)
    monkeypatch.delenv("TELEGRAM_API_BASE_URL", raising=False)


async def test_un_host_que_resuelve_a_una_ip_privada_no_envia_el_pedido():
    espia = _Espia()
    cliente = crear_cliente_http(interno=espia.transporte(), resolvedor=_privado)
    async with cliente:
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.post("https://api.telegram.org/bot/sendMessage", json={})
    assert espia.pedidos == []


@pytest.mark.parametrize(
    "url", ["https://otro-host.example/x", "https://169.254.169.254/latest", "http://api.telegram.org/x"]
)
async def test_un_destino_fuera_de_la_lista_no_envia_el_pedido(url):
    espia = _Espia()
    async with crear_cliente_http(interno=espia.transporte(), resolvedor=_publico) as cliente:
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.get(url)
    assert espia.pedidos == []


async def test_los_hosts_de_telegram_y_google_pasan():
    espia = _Espia()
    async with crear_cliente_http(interno=espia.transporte(), resolvedor=_publico) as cliente:
        for url in (
            "https://api.telegram.org/x",
            "https://oauth2.googleapis.com/token",
            "https://www.googleapis.com/y",
        ):
            assert (await cliente.get(url)).status_code == 200
    assert len(espia.pedidos) == 3


async def test_el_aviso_se_trata_como_falla_de_la_integracion_de_telegram():
    espia = _Espia()
    token = secrets.token_hex(8)
    async with crear_cliente_http(interno=espia.transporte(), resolvedor=_privado) as cliente:
        adaptador = TelegramAdapter(token, cliente)
        with pytest.raises(ErrorEnvio) as error:
            await adaptador.send_message("222", "hola")
    assert error.value.codigo == "red"
    assert token not in str(error.value)
    assert espia.pedidos == []


async def test_el_envio_de_liberados_sin_cliente_inyectado_usa_el_transporte_seguro(monkeypatch):
    armados: list[httpx.AsyncClient] = []
    original = liberados.crear_cliente_http

    def espiar(*args, **kw):
        cliente = original(*args, interno=_Espia().transporte(), resolvedor=_privado, **kw)
        armados.append(cliente)
        return cliente

    monkeypatch.setattr(liberados, "crear_cliente_http", espiar)

    async def sin_avisos(recursos, avisos, cliente):
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.get("https://api.telegram.org/x")

    monkeypatch.setattr(liberados, "_enviar", sin_avisos)
    await liberados.enviar_avisos_liberados([])(Recursos(None, None, None))
    assert len(armados) == 1 and armados[0].is_closed


def test_el_cliente_de_calendar_de_la_identidad_se_arma_con_el_transporte_seguro():
    from turnos_bot.identidad import calendario

    assert calendario.crear_cliente_http is compartido.crear_cliente_http


def test_la_app_arma_el_cliente_http_una_vez_al_construirse():
    app = crear_app(pool=object())
    assert isinstance(app.state.cliente_http, httpx.AsyncClient)
    inyectado = httpx.AsyncClient()
    assert crear_app(pool=object(), cliente_http=inyectado).state.cliente_http is inyectado


def test_un_loopback_de_telegram_en_produccion_falla_al_construir_la_app(monkeypatch):
    monkeypatch.setenv("TELEGRAM_API_BASE_URL", "http://localhost:8120")
    monkeypatch.setenv("CALENDAR_OAUTH_ENTORNO", "produccion")
    monkeypatch.setenv("BOT_CLAVE_HMAC", secrets.token_urlsafe(48))
    with pytest.raises(ConfigInvalida):
        crear_app(pool=object(), fabrica_calendario=lambda conn, cliente: None)


def test_un_loopback_de_telegram_fuera_de_produccion_se_admite(monkeypatch):
    monkeypatch.setenv("TELEGRAM_API_BASE_URL", "http://localhost:8120")
    assert crear_app(pool=object()).state.base_url_telegram == "http://localhost:8120"


class _PoolDelBot:
    async def fetchrow(self, consulta):
        return {"actual": "bot_service", "sesion": "bot_service"}


async def test_la_app_cierra_el_cliente_que_armo_al_apagarse():
    app = crear_app(pool=_PoolDelBot())
    cliente = app.state.cliente_http
    async with app.router.lifespan_context(app):
        pass
    assert cliente.is_closed


async def test_si_la_app_arranca_de_nuevo_arma_otro_cliente_porque_el_anterior_se_cerro():
    app = crear_app(pool=_PoolDelBot())
    primero = app.state.cliente_http
    for _ in range(2):
        async with app.router.lifespan_context(app):
            assert not app.state.cliente_http.is_closed
    assert app.state.cliente_http is not primero
