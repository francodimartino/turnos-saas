"""Todo rechazo 401 o 403 del bot emite `acceso_denegado`: se recorren las rutas del servicio y los secretos que el
webhook puede recibir. Lo que no es un acceso denegado (404, 405, 413, 422, el pedido válido) no emite nada."""

import httpx
import pytest
from turnos_observabilidad.testing import capturar_eventos

from turnos_bot import crear_app
from turnos_bot.tests.conftest import update
from turnos_bot.tests.test_webhook_unitario import CABECERA, RUTA, montar

RUTA_WEBHOOK = "/api/bot/telegram/{webhook_key}"


@pytest.fixture
def capturados():
    with capturar_eventos() as eventos_capturados:
        yield eventos_capturados


def _rutas_con_metodo(app):
    """(ruta, método) de todo lo que el servicio declara, tomado del esquema OpenAPI (incluye los routers incluidos)."""
    for ruta, operaciones in app.openapi()["paths"].items():
        for metodo in sorted(operaciones):
            yield ruta, metodo.upper()


def test_el_webhook_es_la_unica_ruta_que_rechaza_con_401_o_403():
    """Cada ruta del bot es `/health` o el webhook: una ruta nueva obliga a decidir si rechaza y a cubrirla acá."""
    rutas = {ruta for ruta, _ in _rutas_con_metodo(crear_app(pool=None))}
    assert rutas == {"/health", RUTA_WEBHOOK}


async def test_ninguna_ruta_distinta_del_webhook_rechaza_con_401_o_403(capturados):
    app = crear_app(pool=None)
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://bot") as c:
        for ruta, metodo in _rutas_con_metodo(app):
            if ruta == RUTA_WEBHOOK:
                continue
            r = await c.request(metodo, ruta)
            assert r.status_code not in (401, 403), (metodo, ruta)
        for metodo, ruta in (("GET", "/no-existe"), ("POST", "/health"), ("GET", RUTA)):
            r = await c.request(metodo, ruta)
            assert r.status_code in (404, 405), (metodo, ruta)
    assert capturados.de("acceso_denegado") == []


@pytest.mark.parametrize("secreto", [None, "", " ", "x", "x" * 500, "ñandú", "\u00e9" * 64])
async def test_todo_secreto_incorrecto_del_webhook_da_401_y_un_solo_evento(pool, datos_bot, capturados, secreto):
    cliente, _ = montar(pool)
    cabeceras = {} if secreto is None else {CABECERA: secreto.encode("utf-8")}
    r = await cliente.post(RUTA, json=update(), headers=cabeceras)
    assert r.status_code == 401
    [evento] = capturados.todos()
    assert evento["evento"] == "acceso_denegado" and evento["motivo"] == "secret_invalido"


async def test_el_secreto_repetido_o_con_un_sufijo_se_rechaza_una_sola_vez(pool, datos_bot, capturados):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers=[(CABECERA, datos_bot[1] + "x"), (CABECERA, datos_bot[1])])
    assert r.status_code == 401
    assert capturados.tipos() == ["acceso_denegado"]


async def test_un_cuerpo_invalido_con_secreto_incorrecto_se_rechaza_por_el_secreto(pool, datos_bot, capturados):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, content=b"{", headers={CABECERA: "incorrecto", "Content-Type": "application/json"})
    assert r.status_code == 401
    assert [e["motivo"] for e in capturados.de("acceso_denegado")] == ["secret_invalido"]
