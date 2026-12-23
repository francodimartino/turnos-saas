"""El 403 de la cabecera secreta de Cloudflare emite `acceso_denegado`: una vez por pedido, con un motivo estable,
sin el valor de la cabecera ni la IP en claro, y sin cambiar la respuesta ni emitir nada en los pedidos aceptados."""

import asyncio
import json
import secrets

import httpx
import pytest
from fastapi import FastAPI
from turnos_observabilidad import alertas_seguridad as al
from turnos_observabilidad import configurar_clave_eventos
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales
from turnos_proteccion_login import ConfigIp

from turnos_seguridad_http import ConfigOrigen, MiddlewareOrigenVerificado, rechazos

NOMBRE = "X-Origen-Verificado"
SECRETO = secrets.token_urlsafe(32)
IP_CLIENTE = "203.0.113.77"
CUERPO_403 = {"detail": {"codigo": "origen_no_permitido", "mensaje": "Acceso no permitido."}}
CONFIG_IP = ConfigIp(header="cf-connecting-ip", exigir_origen_verificado=True)


@pytest.fixture(autouse=True)
def _clave():
    configurar_clave_eventos(secrets.token_urlsafe(32))


@pytest.fixture
def capturados():
    with capturar_eventos() as c:
        yield c


def _app(config_ip=CONFIG_IP):
    app = FastAPI()

    @app.get("/health")
    async def health():
        return {"estado": "ok"}

    @app.get("/x")
    async def x():
        return {"ok": True}

    config = ConfigOrigen.desde_entorno({"ORIGEN_CABECERA_NOMBRE": NOMBRE, "ORIGEN_CABECERA_SECRETO": SECRETO})
    app.add_middleware(MiddlewareOrigenVerificado, config=config, config_ip=config_ip)
    return app


def _cliente(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_sin_cabecera_emite_un_solo_evento_con_su_motivo(capturados):
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={"CF-Connecting-IP": IP_CLIENTE})
    assert r.status_code == 403 and r.json() == CUERPO_403
    [evento] = capturados.todos()
    assert evento["evento"] == "acceso_denegado" and evento["resultado"] == "denegado"
    assert evento["recurso"] == "origen" and evento["motivo"] == "cabecera_ausente"
    assert evento["actor_id"] is None and evento["tenant_id"] is None
    sin_datos_personales(evento, IP_CLIENTE)


async def test_cabecera_incorrecta_y_cabecera_vacia_son_cabecera_incorrecta(capturados):
    async with _cliente(_app()) as c:
        r1 = await c.get("/x", headers={NOMBRE: SECRETO[:-1] + "!"})
        r2 = await c.get("/x", headers={NOMBRE: ""})
    assert (r1.status_code, r2.status_code) == (403, 403)
    assert [e["motivo"] for e in capturados.todos()] == ["cabecera_incorrecta"] * 2


async def test_cabecera_repetida_tiene_su_motivo(capturados):
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers=[(NOMBRE, SECRETO), (NOMBRE, SECRETO)])
    assert r.status_code == 403
    assert [e["motivo"] for e in capturados.todos()] == ["cabecera_repetida"]


async def test_el_valor_de_la_cabecera_nunca_llega_al_evento(capturados):
    intento = secrets.token_urlsafe(40)
    async with _cliente(_app()) as c:
        await c.get("/x", headers={NOMBRE: intento})
        await c.get("/x", headers={NOMBRE: SECRETO + "x"})
    texto = json.dumps(capturados.todos())
    assert intento not in texto and SECRETO not in texto


async def test_con_ip_configurada_sale_solo_la_huella(capturados):
    async with _cliente(_app()) as c:
        await c.get("/x", headers={NOMBRE: "mala", "CF-Connecting-IP": IP_CLIENTE})
        await c.get("/x", headers={NOMBRE: "mala", "CF-Connecting-IP": IP_CLIENTE})
    a, b = capturados.todos()
    assert a["huella_ip"] and a["huella_ip"] == b["huella_ip"]
    assert IP_CLIENTE not in json.dumps([a, b])


async def test_sin_config_ip_el_evento_sale_sin_ip(capturados):
    async with _cliente(_app(config_ip=None)) as c:
        await c.get("/x", headers={"CF-Connecting-IP": IP_CLIENTE})
    [evento] = capturados.todos()
    assert evento["huella_ip"] is None


async def test_una_ip_invalida_en_la_cabecera_no_rompe_el_pedido(capturados):
    async with _cliente(_app()) as c:
        r = await c.get("/x", headers={"CF-Connecting-IP": "no-es-una-ip"})
    assert r.status_code == 403 and r.json() == CUERPO_403
    [evento] = capturados.todos()
    assert evento["motivo"] == "cabecera_ausente"


async def test_un_pedido_aceptado_y_el_health_no_emiten(capturados):
    async with _cliente(_app()) as c:
        ok = await c.get("/x", headers={NOMBRE: SECRETO})
        salud = await c.get("/health")
    assert ok.status_code == 200 and salud.status_code == 200
    assert capturados.todos() == []


async def test_pedidos_concurrentes_emiten_un_evento_por_pedido(capturados):
    async with _cliente(_app()) as c:
        respuestas = await asyncio.gather(*[c.get("/x") for _ in range(25)])
    assert {r.status_code for r in respuestas} == {403}
    assert len(capturados.de("acceso_denegado")) == 25


async def test_si_emitir_falla_el_403_sale_igual(monkeypatch):
    def explota(*args, **kwargs):
        raise RuntimeError("falla del emisor")

    monkeypatch.setattr(rechazos, "emitir_evento_seguridad", explota)
    async with _cliente(_app()) as c:
        r = await c.get("/x")
    assert r.status_code == 403 and r.json() == CUERPO_403


async def test_los_eventos_suman_en_la_alerta_de_accesos_denegados(capturados):
    recibidas: list[dict] = []
    anterior = al.configurar_detector(al.DetectorDeAlertas(notificador=recibidas.append))
    try:
        async with _cliente(_app()) as c:
            for _ in range(al.UMBRAL_ACCESOS_DENEGADOS):
                r = await c.get("/x", headers={"CF-Connecting-IP": IP_CLIENTE})
                assert r.status_code == 403
    finally:
        al.configurar_detector(anterior)
    assert [a["alerta"] for a in recibidas] == [al.ACCESOS_DENEGADOS]
    assert IP_CLIENTE not in json.dumps(recibidas)
