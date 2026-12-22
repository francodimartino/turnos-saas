"""Un update inválido de Telegram nunca devuelve 500: Telegram reintentaría para siempre un cuerpo que no va a cambiar.

Con el secret correcto, un cuerpo vacío, ilegible, con tipos erróneos, sin campos requeridos o con anidado absurdo
responde 200, no deja marca de deduplicación, no llega a ningún handler y se registra como `update_descartado` con
`motivo=payload_invalido` y los campos con problema (sin sus valores). Los campos de más se ignoran.
"""

import json
import logging

import pytest

from turnos_bot import ContextoMensaje
from turnos_bot.tests.conftest import update
from turnos_bot.tests.test_webhook_unitario import CABECERA, RUTA, montar

SECRETO_DE_PRUEBA = "dato-personal-que-no-debe-quedar-en-el-log"


class Llamados:
    def __init__(self):
        self.ids: list[str] = []

    async def handler(self, ctx: ContextoMensaje) -> bool:
        self.ids.append(ctx.mensaje.update_id)
        ctx.responder("hola")
        return True


async def _enviar_crudo(cliente, datos_bot, cuerpo: bytes):
    return await cliente.post(
        RUTA, content=cuerpo, headers={CABECERA: datos_bot[1], "Content-Type": "application/json"}
    )


def _invalido(**cambios):
    base = update()
    base["message"].update(cambios)
    return base


CUERPOS_INVALIDOS = [
    pytest.param(b"", id="vacio"),
    pytest.param(b"null", id="nulo"),
    pytest.param(b"[]", id="lista"),
    pytest.param(b"5", id="numero"),
    pytest.param(b'"texto"', id="texto"),
    pytest.param(b"{}", id="objeto_vacio"),
    pytest.param(b'{"message": {"text": "x"}}', id="sin_update_id"),
    pytest.param(json.dumps(_invalido(text=SECRETO_DE_PRUEBA * 400)).encode(), id="texto_enorme"),
    pytest.param(json.dumps(_invalido(text=12345)).encode(), id="texto_numerico"),
    pytest.param(json.dumps(_invalido(chat={"id": SECRETO_DE_PRUEBA})).encode(), id="chat_con_id_texto"),
    pytest.param(json.dumps({**update(), "update_id": "7"}).encode(), id="update_id_texto"),
    pytest.param(json.dumps({**update(), "update_id": None}).encode(), id="update_id_nulo"),
    pytest.param(b"\xff\xfe\x00 no es utf8", id="bytes_basura"),
    pytest.param(b"[" * 200_000, id="anidado_sin_cerrar"),
    pytest.param(b"[" * 200_000 + b"]" * 200_000, id="anidado_profundo"),
    pytest.param(b'{"a":' * 100_000, id="objetos_anidados_sin_cerrar"),
]


@pytest.mark.parametrize("cuerpo", CUERPOS_INVALIDOS)
async def test_un_cuerpo_invalido_responde_200_sin_marca_ni_handler(pool, datos_bot, cuerpo):
    llamados = Llamados()
    cliente, telegram = montar(pool, [llamados.handler])
    r = await _enviar_crudo(cliente, datos_bot, cuerpo)
    assert r.status_code == 200
    assert "dedup" not in pool.eventos and pool.marcas == set()
    assert llamados.ids == [] and telegram.llamadas == []


async def test_el_descarte_se_registra_con_motivo_y_campos_pero_sin_datos(pool, datos_bot, caplog):
    cliente, _ = montar(pool)
    cuerpo = json.dumps(_invalido(chat={"id": SECRETO_DE_PRUEBA}, text=SECRETO_DE_PRUEBA)).encode()
    with caplog.at_level(logging.INFO, logger="bot.webhook"):
        r = await _enviar_crudo(cliente, datos_bot, cuerpo)
    assert r.status_code == 200
    (registro,) = [x for x in caplog.records if x.getMessage() == "update_descartado"]
    assert registro.motivo == "payload_invalido"
    assert "message.chat.id" in registro.campos_invalidos
    assert SECRETO_DE_PRUEBA not in caplog.text


async def test_un_cuerpo_ilegible_se_registra_como_descartado(pool, datos_bot, caplog):
    cliente, _ = montar(pool)
    with caplog.at_level(logging.INFO, logger="bot.webhook"):
        r = await _enviar_crudo(cliente, datos_bot, b"[" * 200_000)
    assert r.status_code == 200
    (registro,) = [x for x in caplog.records if x.getMessage() == "update_descartado"]
    assert registro.motivo == "payload_invalido"
    assert not [x for x in caplog.records if x.levelno >= logging.ERROR]


async def test_un_update_invalido_no_consume_el_id_y_el_valido_con_ese_id_se_procesa(pool, datos_bot):
    llamados = Llamados()
    cliente, _ = montar(pool, [llamados.handler])
    malo = _invalido(text=999)
    assert (await _enviar_crudo(cliente, datos_bot, json.dumps(malo).encode())).status_code == 200
    assert (await _enviar_crudo(cliente, datos_bot, json.dumps(update(1)).encode())).status_code == 200
    assert llamados.ids == ["1"]


async def test_los_campos_de_mas_se_ignoran_y_el_update_se_procesa(pool, datos_bot):
    llamados = Llamados()
    cliente, _ = montar(pool, [llamados.handler])
    payload = update(4)
    payload["campo_nuevo_de_telegram"] = {"a": [1, 2, 3]}
    payload["message"]["entities"] = [{"type": "bold", "offset": 0, "length": 2}]
    payload["message"]["relleno"] = "x" * 500_000
    r = await _enviar_crudo(cliente, datos_bot, json.dumps(payload).encode())
    assert r.status_code == 200
    assert llamados.ids == ["4"]


async def test_un_cuerpo_invalido_con_secret_incorrecto_sigue_siendo_401(pool, datos_bot):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, content=b"[]", headers={CABECERA: "incorrecto"})
    assert r.status_code == 401


async def test_un_fallo_real_de_procesamiento_sigue_siendo_500_para_que_telegram_reintente(pool, datos_bot):
    async def explota(ctx):
        raise RuntimeError("falla de la base")

    cliente, _ = montar(pool, [explota])
    r = await _enviar_crudo(cliente, datos_bot, json.dumps(update(9)).encode())
    assert r.status_code == 500
    assert pool.marcas == set()
