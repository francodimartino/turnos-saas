"""Ningún log del webhook guarda el contenido del mensaje, la cabecera secreta ni el token del bot, y el secreto
del webhook exige un largo mínimo."""

import io
import json
import logging
import secrets

import pytest
from turnos_observabilidad import configurar_logging

from turnos_bot.tests.conftest import update
from turnos_bot.tests.test_webhook_unitario import CABECERA, RUTA, montar
from turnos_bot.webhook import LARGO_MINIMO_SECRETO_WEBHOOK


class Recolector(logging.Handler):
    """Guarda todo lo que llega a los loggers, con cualquier nivel: mensaje, argumentos, campos extra y excepción."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.texto: list[str] = []
        self._formato = logging.Formatter()

    def emit(self, record: logging.LogRecord) -> None:
        self.texto.append(self._formato.format(record))
        self.texto.append(repr(record.__dict__))


@pytest.fixture
def registros():
    raiz = logging.getLogger()
    previo = raiz.level
    recolector = Recolector()
    salida = io.StringIO()
    raiz.addHandler(recolector)
    configurar_logging(logging.DEBUG, salida)
    yield recolector, salida
    raiz.removeHandler(recolector)
    raiz.setLevel(previo)


def _todo(registros) -> str:
    recolector, salida = registros
    return "\n".join(recolector.texto) + "\n" + salida.getvalue()


async def test_un_ciclo_completo_no_deja_contenido_ni_secreto_ni_token_en_los_logs(pool, datos_bot, registros):
    token, webhook_secret = datos_bot
    contenido = f"contenido-privado-{secrets.token_hex(8)}"

    async def handler(ctx):
        ctx.responder(f"eco {contenido}")
        return True

    cliente, _ = montar(pool, [handler])
    cabecera_mala = secrets.token_urlsafe(48)
    validos = await cliente.post(RUTA, json=update(1, texto=contenido), headers={CABECERA: webhook_secret})
    duplicado = await cliente.post(RUTA, json=update(1, texto=contenido), headers={CABECERA: webhook_secret})
    sin_cabecera = await cliente.post(RUTA, json=update(2, texto=contenido))
    erronea = await cliente.post(RUTA, json=update(3, texto=contenido), headers={CABECERA: cabecera_mala})
    invalido = await cliente.post(
        RUTA, content=json.dumps({"update_id": "x", "message": {"text": contenido}}), headers={CABECERA: webhook_secret}
    )
    assert [r.status_code for r in (validos, duplicado, sin_cabecera, erronea, invalido)] == [200, 200, 401, 401, 200]

    registrado = _todo(registros)
    assert "update_procesado" in registrado  # el recolector sí ve los registros
    for prohibido in (contenido, webhook_secret, token, cabecera_mala):
        assert prohibido not in registrado


async def test_un_fallo_de_procesamiento_no_deja_el_contenido_en_los_logs(pool, datos_bot, registros):
    token, webhook_secret = datos_bot
    contenido = f"contenido-privado-{secrets.token_hex(8)}"

    async def explota(ctx):
        raise RuntimeError("falla de la base")

    cliente, _ = montar(pool, [explota])
    r = await cliente.post(RUTA, json=update(5, texto=contenido), headers={CABECERA: webhook_secret})
    assert r.status_code == 500
    registrado = _todo(registros)
    assert "error_procesando_update" in registrado
    for prohibido in (contenido, webhook_secret, token):
        assert prohibido not in registrado


def _pool_con_secreto(datos_bot, webhook_secret):
    from turnos_bot.tests.conftest import PoolFalso

    token, _ = datos_bot
    import uuid

    return PoolFalso(uuid.uuid4(), json.dumps({"bot_token": token, "webhook_secret": webhook_secret}))


@pytest.mark.parametrize(
    ("largo", "estado"),
    [
        (LARGO_MINIMO_SECRETO_WEBHOOK - 1, 401),
        (LARGO_MINIMO_SECRETO_WEBHOOK, 200),
        (LARGO_MINIMO_SECRETO_WEBHOOK + 1, 200),
        (256, 200),
    ],
)
async def test_el_secreto_del_webhook_exige_largo_minimo(datos_bot, largo, estado, registros):
    secreto = "a" + secrets.token_hex(largo)[: largo - 1]
    assert len(secreto) == largo
    pool = _pool_con_secreto(datos_bot, secreto)
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(7), headers={CABECERA: secreto})
    assert r.status_code == estado
    assert secreto not in _todo(registros)


def test_el_largo_minimo_es_64():
    assert LARGO_MINIMO_SECRETO_WEBHOOK == 64


async def test_un_secreto_corto_se_registra_sin_su_valor_y_sin_500(datos_bot, registros):
    corto = secrets.token_urlsafe(8)
    pool = _pool_con_secreto(datos_bot, corto)
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(8), headers={CABECERA: "c" * 64})
    assert r.status_code == 401
    registrado = _todo(registros)
    assert "credencial_de_integracion_invalida" in registrado
    assert corto not in registrado


@pytest.mark.parametrize("secreto", ["", "   ", None, 12345, ["a" * 64]])
async def test_un_secreto_vacio_o_de_tipo_incorrecto_da_401_no_500(datos_bot, secreto):
    pool = _pool_con_secreto(datos_bot, secreto)
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(9), headers={CABECERA: "x" * 64})
    assert r.status_code == 401


async def test_requests_concurrentes_con_el_mismo_update_ejecutan_el_handler_una_sola_vez(pool, datos_bot):
    import asyncio

    llamados = []

    async def handler(ctx):
        llamados.append(ctx.mensaje.update_id)
        ctx.responder("hola")
        return True

    _, webhook_secret = datos_bot
    cliente, _ = montar(pool, [handler])
    respuestas = await asyncio.gather(
        *[cliente.post(RUTA, json=update(11), headers={CABECERA: webhook_secret}) for _ in range(5)]
    )
    assert [r.status_code for r in respuestas] == [200] * 5
    assert llamados == ["11"]
