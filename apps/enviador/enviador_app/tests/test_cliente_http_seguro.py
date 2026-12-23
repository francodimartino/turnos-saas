"""El cliente HTTP del enviador sale por `TransporteSeguro`: un destino privado o ajeno no envía el pedido y el aviso
no se pierde (la fila queda `pending` para reintentar)."""

import httpx
import pytest
from fastapi.testclient import TestClient
from turnos_config import ConfigInvalida
from turnos_seguridad_http import transporte_seguro_para

from enviador_app import app as modulo
from enviador_app.app import crear_app, crear_cliente_http
from enviador_app.config import Config
from enviador_app.tests.soporte import CorreoSimulado, Mundo, Reportes, Telegram, fila, telegram
from enviador_app.tests.test_app import ENTORNO
from enviador_app.tests.test_procesador import REINTENTO, TENANT, _cierre, _mundo, _procesador, _procesar


async def _privado(host: str) -> list[str]:
    return ["10.0.0.5"]


async def _publico(host: str) -> list[str]:
    return ["93.184.216.34"]


@pytest.fixture(autouse=True)
def _fuera_de_produccion(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("CALENDAR_OAUTH_ENTORNO", raising=False)


def _telegram_con_transporte_seguro(resolvedor) -> Telegram:
    tg = Telegram()
    tg.cliente = httpx.AsyncClient(
        transport=transporte_seguro_para(
            "https://api.telegram.org", interno=httpx.MockTransport(tg._responder), resolvedor=resolvedor
        )
    )
    return tg


async def test_un_host_de_telegram_que_resuelve_a_una_ip_privada_no_envia_y_el_aviso_queda_para_reintentar():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    tg = _telegram_con_transporte_seguro(_privado)
    proc, _, _ = _procesador(m, tg)
    salida = await _procesar(proc, f)
    assert tg.pedidos == []
    assert salida.tipo == "reprogramada" and salida.canales[0].codigo == "red"
    assert _cierre(m, f)[:3:2] == ("pending", REINTENTO)


async def test_con_un_host_publico_el_mismo_transporte_envia():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    tg = _telegram_con_transporte_seguro(_publico)
    proc, _, _ = _procesador(m, tg)
    salida = await _procesar(proc, f)
    assert len(tg.pedidos) == 1 and salida.tipo != "reprogramada"


@pytest.mark.parametrize(
    "url", ["https://otro-host.example/x", "https://169.254.169.254/", "http://api.telegram.org/x"]
)
async def test_el_cliente_de_produccion_rechaza_un_destino_ajeno_sin_enviar(url):
    pedidos: list[httpx.Request] = []

    def manejar(p):
        pedidos.append(p)
        return httpx.Response(200)

    async with crear_cliente_http(
        "https://api.telegram.org", interno=httpx.MockTransport(manejar), resolvedor=_publico
    ) as cliente:
        with pytest.raises(httpx.UnsupportedProtocol):
            await cliente.get(url)
    assert pedidos == []


def test_un_loopback_de_telegram_en_produccion_falla_al_construir_la_app(monkeypatch):
    monkeypatch.setenv("CALENDAR_OAUTH_ENTORNO", "produccion")
    config = Config.desde_entorno({**ENTORNO, "TELEGRAM_API_BASE_URL": "http://localhost:8120"})
    with pytest.raises(ConfigInvalida):
        crear_app(config, pool=Mundo(), cliente_email=CorreoSimulado(), reportar=Reportes())


def test_un_loopback_de_telegram_fuera_de_produccion_se_admite():
    config = Config.desde_entorno({**ENTORNO, "TELEGRAM_API_BASE_URL": "http://localhost:8120"})
    assert crear_app(config, pool=Mundo(), cliente_email=CorreoSimulado(), reportar=Reportes()) is not None


def test_sin_cliente_inyectado_el_lifespan_arma_el_cliente_por_el_transporte_seguro(monkeypatch):
    armados: list[httpx.AsyncClient] = []
    original = modulo.crear_cliente_http

    def espiar(*args, **kw):
        cliente = original(*args, **kw)
        armados.append(cliente)
        return cliente

    monkeypatch.setattr(modulo, "crear_cliente_http", espiar)
    config = Config.desde_entorno(ENTORNO)
    app = crear_app(config, pool=Mundo(), cliente_email=CorreoSimulado(), reportar=Reportes())
    with TestClient(app) as cliente:
        assert cliente.get("/health").status_code == 200
    assert len(armados) == 1 and armados[0].is_closed
