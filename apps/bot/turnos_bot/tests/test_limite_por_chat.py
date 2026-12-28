"""Límite de mensajes por chat: un chat que satura el bot no frena a los demás chats ni a los demás negocios."""

import uuid

import httpx

from turnos_bot import ContextoMensaje, Despachador, crear_app
from turnos_bot.limite_chat import (
    BLOQUEO_SEG,
    MAXIMO_POR_VENTANA,
    VENTANA_SEG,
    Decision,
    LimitePorChat,
)
from turnos_bot.tests.conftest import TelegramFalso, update

CABECERA = "X-Telegram-Bot-Api-Secret-Token"
RUTA = "/api/bot/telegram/clave-no-secreta"


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


def test_el_maximo_es_de_30_por_minuto():
    assert (MAXIMO_POR_VENTANA, VENTANA_SEG) == (30, 60.0)


def test_pasado_el_maximo_se_ignora_y_se_avisa_una_sola_vez():
    reloj, limite, tenant = Reloj(), None, uuid.uuid4()
    limite = LimitePorChat(reloj=reloj)
    decisiones = [limite.registrar(tenant, "1") for _ in range(MAXIMO_POR_VENTANA + 10)]
    assert decisiones[:MAXIMO_POR_VENTANA] == [Decision.PERMITIR] * MAXIMO_POR_VENTANA
    assert decisiones[MAXIMO_POR_VENTANA] is Decision.AVISAR
    assert decisiones[MAXIMO_POR_VENTANA + 1 :] == [Decision.IGNORAR] * 9


def test_otro_chat_y_otro_negocio_no_se_afectan():
    limite, tenant = LimitePorChat(reloj=Reloj()), uuid.uuid4()
    for _ in range(MAXIMO_POR_VENTANA + 5):
        limite.registrar(tenant, "1")
    assert limite.registrar(tenant, "2") is Decision.PERMITIR
    assert limite.registrar(uuid.uuid4(), "1") is Decision.PERMITIR


def test_el_chat_vuelve_a_la_normalidad_tras_la_ventana_corta():
    reloj, tenant = Reloj(), uuid.uuid4()
    limite = LimitePorChat(reloj=reloj)
    for _ in range(MAXIMO_POR_VENTANA + 1):
        limite.registrar(tenant, "1")
    reloj.ahora += BLOQUEO_SEG - 1
    assert limite.registrar(tenant, "1") is Decision.IGNORAR
    reloj.ahora += VENTANA_SEG + 1
    assert limite.registrar(tenant, "1") is Decision.PERMITIR


def test_un_ritmo_normal_nunca_se_limita():
    reloj, tenant = Reloj(), uuid.uuid4()
    limite = LimitePorChat(reloj=reloj)
    for _ in range(500):
        reloj.ahora += 3  # 20 por minuto
        assert limite.registrar(tenant, "1") is Decision.PERMITIR


def test_la_memoria_tiene_tope():
    limite = LimitePorChat(reloj=Reloj(), maximo_chats=20)
    for i in range(200):
        limite.registrar(uuid.uuid4(), str(i))
    assert limite.cantidad_de_chats() <= 20


async def test_el_webhook_ignora_los_mensajes_de_mas_y_avisa_una_vez(pool, datos_bot):
    llamados = []

    async def handler(ctx: ContextoMensaje) -> bool:
        llamados.append(1)
        return True

    telegram = TelegramFalso(pool)
    app = crear_app(pool=pool, despachador=Despachador([handler]), cliente_http=telegram.cliente())
    cliente = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://bot"
    )
    cabeceras = {CABECERA: datos_bot[1]}
    for numero in range(1, MAXIMO_POR_VENTANA + 21):
        r = await cliente.post(RUTA, json=update(numero, usuario=111), headers=cabeceras)
        assert r.status_code == 200
    assert len(llamados) == MAXIMO_POR_VENTANA
    avisos = [c for c in telegram.llamadas if "esper" in json_texto(c).lower()]
    assert len(avisos) == 1
    r = await cliente.post(RUTA, json=update(900, usuario=222), headers=cabeceras)  # otro chat
    assert r.status_code == 200 and len(llamados) == MAXIMO_POR_VENTANA + 1


def json_texto(llamada: dict) -> str:
    return str(llamada["cuerpo"].get("text", ""))
