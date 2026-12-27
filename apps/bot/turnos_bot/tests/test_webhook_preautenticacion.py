"""El webhook no toca la base antes de autenticar: lo que cualquiera en internet puede mandar sin el secreto cuesta
cero conexiones (o una cantidad acotada), y la clave inexistente y el secreto incorrecto se ven idénticos."""

import asyncio
import json
import secrets
import time
import uuid

import httpx
import pytest
from turnos_http import salud
from turnos_seguridad_http import ConfigOrigen

from turnos_bot import Despachador, crear_app
from turnos_bot.preautenticacion import (
    INTENTOS_SECRETO_POR_CLAVE,
    RAFAGA_RESOLUCIONES,
    RESOLUCIONES_POR_SEG,
    VIGENCIA_CLAVE_SEG,
    VIGENCIA_NEGATIVA_SEG,
    Accion,
    Preautenticacion,
)
from turnos_bot.tests.conftest import PoolFalso, TelegramFalso, update

CABECERA = "X-Telegram-Bot-Api-Secret-Token"
RUTA = "/api/bot/telegram/clave-no-secreta"


def _secreto() -> str:
    return secrets.token_urlsafe(48)


def montar(pool, **extra):
    telegram = TelegramFalso(pool)
    app = crear_app(pool=pool, despachador=Despachador(()), cliente_http=telegram.cliente(), **extra)
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transporte, base_url="http://bot")


def _resoluciones(pool) -> int:
    return pool.eventos.count("resolver_tenant")


# --- Lo que no trae un secreto con forma válida no llega a la base ----------------------------------------


@pytest.mark.parametrize(
    "secreto", [None, "", "corto", "a" * 63, "a" * 257, "con espacios " + "a" * 60, "a" * 63 + "!"]
)
async def test_un_secreto_ausente_o_con_forma_invalida_da_401_sin_tocar_la_base(pool, secreto):
    cliente = montar(pool)
    cabeceras = {} if secreto is None else {CABECERA: secreto}
    r = await cliente.post(RUTA, json=update(), headers=cabeceras)
    assert r.status_code == 401
    assert pool.eventos == []


async def test_clave_inexistente_y_secreto_incorrecto_responden_igual(datos_bot):
    desconocida = PoolFalso(None, None)
    conocida = PoolFalso(uuid.uuid4(), json.dumps({"bot_token": datos_bot[0], "webhook_secret": datos_bot[1]}))
    r1 = await montar(desconocida).post(RUTA, json=update(), headers={CABECERA: _secreto()})
    r2 = await montar(conocida).post(RUTA, json=update(), headers={CABECERA: _secreto()})
    assert (r1.status_code, r1.content, r1.headers.get("content-type")) == (
        r2.status_code,
        r2.content,
        r2.headers.get("content-type"),
    )
    assert r1.status_code == 401


async def test_clave_gigante_o_rara_da_401_y_nunca_500(pool):
    cliente = montar(pool)
    for clave in ("x" * 5000, "a" * 257):
        r = await cliente.post(f"/api/bot/telegram/{clave}", json=update(), headers={CABECERA: _secreto()})
        assert r.status_code == 401, clave
    assert pool.eventos == []  # una clave más larga que cualquiera válida ni se pregunta a la base
    for clave in ("%00", "..%2f..", "a%20b", "%E2%82%AC"):
        r = await cliente.post(f"/api/bot/telegram/{clave}", json=update(), headers={CABECERA: _secreto()})
        assert r.status_code in (401, 404), clave


# --- Claves inexistentes: caché y tope de resoluciones ----------------------------------------


async def test_cincuenta_pedidos_con_la_misma_clave_inexistente_hacen_una_consulta():
    pool = PoolFalso(None, None)
    cliente = montar(pool)
    codigos = {(await cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()})).status_code for _ in range(50)}
    assert codigos == {401}
    assert _resoluciones(pool) == 1


async def test_claves_distintas_inexistentes_no_pasan_del_tope_de_resoluciones():
    pool = PoolFalso(None, None)
    cliente = montar(pool)
    inicio = time.monotonic()
    respuestas = [
        await cliente.post(f"/api/bot/telegram/{uuid.uuid4()}", json=update(), headers={CABECERA: _secreto()})
        for _ in range(RAFAGA_RESOLUCIONES * 5)
    ]
    transcurrido = time.monotonic() - inicio
    # La ráfaga más lo que se recargó mientras corría el test.
    assert _resoluciones(pool) <= RAFAGA_RESOLUCIONES + RESOLUCIONES_POR_SEG * transcurrido + 2
    ocupadas = [r for r in respuestas if r.status_code == 503]
    assert ocupadas and all(r.headers["retry-after"] == "5" for r in ocupadas)
    assert all(r.json()["detail"]["codigo"] == "servicio_ocupado" for r in ocupadas)
    assert {r.status_code for r in respuestas} <= {401, 503}


# --- Clave conocida con secreto distinto: tope por clave ----------------------------------------


async def test_secretos_incorrectos_contra_una_clave_conocida_hacen_pocas_consultas(pool):
    cliente = montar(pool)
    codigos = {(await cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()})).status_code for _ in range(60)}
    assert codigos == {401}
    assert pool.eventos.count("leer_secret") <= INTENTOS_SECRETO_POR_CLAVE + 1  # el primero va con la resolución
    assert _resoluciones(pool) == 1


async def test_el_secreto_correcto_sigue_pasando_aunque_atacan_con_secretos_malos(pool, datos_bot):
    cliente = montar(pool)
    r = await cliente.post(RUTA, json=update(1), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200
    for _ in range(40):
        await cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()})
    for numero in (2, 3, 4):
        r = await cliente.post(RUTA, json=update(numero), headers={CABECERA: datos_bot[1]})
        assert r.status_code == 200
    assert _resoluciones(pool) == 1  # la clave quedó en la caché desde el primer update legítimo
    assert pool.eventos.count("leer_secret") <= 4 + INTENTOS_SECRETO_POR_CLAVE + 1


async def test_tras_rotar_el_secreto_el_nuevo_se_acepta(pool, datos_bot):
    cliente = montar(pool)
    assert (await cliente.post(RUTA, json=update(1), headers={CABECERA: datos_bot[1]})).status_code == 200
    nuevo = _secreto()
    pool.secret = json.dumps({"bot_token": datos_bot[0], "webhook_secret": nuevo})
    r = await cliente.post(RUTA, json=update(2), headers={CABECERA: nuevo})
    assert r.status_code == 200
    assert (await cliente.post(RUTA, json=update(3), headers={CABECERA: nuevo})).status_code == 200
    assert (await cliente.post(RUTA, json=update(4), headers={CABECERA: datos_bot[1]})).status_code == 401


async def test_un_update_legitimo_con_el_secreto_correcto_pasa_igual(pool, datos_bot):
    cliente = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200
    assert pool.eventos[0] == "resolver_tenant" and "dedup" in pool.eventos


async def test_la_base_caida_al_resolver_da_503_y_no_deja_la_clave_cacheada(datos_bot, pool):
    original = pool.fetchrow
    estado = {"cae": True}

    async def fetchrow(sql, *args):
        if estado["cae"] and "resolve_inbound_tenant" in sql:
            raise ConnectionError("sin base")
        return await original(sql, *args)

    pool.fetchrow = fetchrow
    cliente = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 503
    estado["cae"] = False
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200


# --- Vigencias y límites de la caché (reloj propio) ----------------------------------------


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


def test_la_clave_positiva_y_la_negativa_vencen_a_su_hora():
    reloj = Reloj()
    pre = Preautenticacion(reloj=reloj)
    secreto = _secreto()
    assert pre.evaluar("pos", secreto).accion is Accion.RESOLVER
    pre.registrar_resolucion("pos", (uuid.uuid4(), uuid.uuid4()))
    assert pre.evaluar("neg", secreto).accion is Accion.RESOLVER
    pre.registrar_resolucion("neg", None)
    assert pre.evaluar("pos", secreto).accion is Accion.CONTINUAR
    assert pre.evaluar("neg", secreto).accion is Accion.RECHAZAR
    reloj.ahora += VIGENCIA_NEGATIVA_SEG + 1
    assert pre.evaluar("neg", secreto).accion is Accion.RESOLVER
    assert pre.evaluar("pos", secreto).accion is Accion.CONTINUAR
    reloj.ahora += VIGENCIA_CLAVE_SEG
    assert pre.evaluar("pos", secreto).accion is Accion.RESOLVER


def test_el_presupuesto_de_resoluciones_se_recarga_con_el_tiempo():
    reloj = Reloj()
    pre = Preautenticacion(reloj=reloj)
    secreto = _secreto()
    acciones = [pre.evaluar(f"k{i}", secreto).accion for i in range(RAFAGA_RESOLUCIONES + 5)]
    assert acciones.count(Accion.RESOLVER) == RAFAGA_RESOLUCIONES
    assert acciones.count(Accion.OCUPADO) == 5
    reloj.ahora += 10
    assert pre.evaluar("otra", secreto).accion is Accion.RESOLVER


def test_la_caché_tiene_tope_de_entradas():
    pre = Preautenticacion(reloj=Reloj(), maximo_entradas=10)
    for i in range(50):
        pre.registrar_resolucion(f"k{i}", None)
    assert pre.cantidad_de_entradas() <= 10


def test_el_secreto_correcto_cacheado_se_acepta_sin_gastar_intentos():
    pre = Preautenticacion(reloj=Reloj())
    ids = (uuid.uuid4(), uuid.uuid4())
    secreto = _secreto()
    pre.registrar_resolucion("k", ids)
    pre.registrar_autenticado("k", secreto)
    for _ in range(INTENTOS_SECRETO_POR_CLAVE * 4):
        veredicto = pre.evaluar("k", secreto)
        assert veredicto.accion is Accion.CONTINUAR and veredicto.resuelto == ids


# --- Origen de Cloudflare y /health ----------------------------------------


def _origen():
    return ConfigOrigen.desde_entorno(
        {"ORIGEN_CABECERA_NOMBRE": "X-Origen-Verificado", "ORIGEN_CABECERA_SECRETO": secrets.token_urlsafe(32)}
    )


async def test_sin_la_cabecera_de_origen_el_webhook_da_403_y_no_toca_la_base(pool, datos_bot):
    config = _origen()
    cliente = montar(pool, config_origen=config)
    for secreto in (datos_bot[1], _secreto(), None):
        cabeceras = {} if secreto is None else {CABECERA: secreto}
        r = await cliente.post(RUTA, json=update(), headers=cabeceras)
        assert r.status_code == 403
    assert pool.eventos == []


async def test_con_la_cabecera_de_origen_el_webhook_legitimo_pasa(pool, datos_bot):
    config = _origen()
    cliente = montar(pool, config_origen=config)
    cabeceras = {config.nombre: config.secreto, CABECERA: datos_bot[1]}
    assert (await cliente.post(RUTA, json=update(), headers=cabeceras)).status_code == 200


async def test_health_queda_exento_del_origen(pool):
    cliente = montar(pool, config_origen=_origen())
    assert (await cliente.get("/health")).status_code == 200


def test_sin_variables_de_origen_ni_excepcion_el_bot_no_arranca(monkeypatch):
    from turnos_config import ConfigInvalida

    for nombre in ("ORIGEN_CABECERA_NOMBRE", "ORIGEN_CABECERA_SECRETO", "ORIGEN_SIN_VERIFICAR_SOLO_DESARROLLO"):
        monkeypatch.delenv(nombre, raising=False)
    with pytest.raises(ConfigInvalida):
        crear_app(pool=PoolFalso(None, None))


async def test_cien_sondeos_concurrentes_de_health_hacen_una_sola_consulta(pool, monkeypatch):
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 5.0)
    original = pool.fetchrow
    en_uso = {"ahora": 0, "maximo": 0}

    async def lento(sql, *args):
        en_uso["ahora"] += 1
        en_uso["maximo"] = max(en_uso["maximo"], en_uso["ahora"])
        try:
            await asyncio.sleep(0.05)
            return await original(sql, *args)
        finally:
            en_uso["ahora"] -= 1

    pool.fetchrow = lento
    cliente = montar(pool)
    respuestas = await asyncio.gather(*(cliente.get("/health") for _ in range(100)))
    assert {r.status_code for r in respuestas} == {200}
    assert pool.eventos.count("rol") == 1
    assert en_uso["maximo"] == 1
