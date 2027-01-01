"""El webhook no toca la base antes de autenticar: lo que cualquiera en internet puede mandar sin el secreto cuesta
cero conexiones (o una cantidad acotada), y la clave inexistente y el secreto incorrecto se ven idénticos."""

import asyncio
import contextlib
import json
import secrets
import time
import uuid

import httpx
import pytest
from turnos_http import salud
from turnos_observabilidad.testing import capturar_eventos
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
    PresupuestoAgotado,
)
from turnos_bot.tests.conftest import ConnFalsa, PoolFalso, TelegramFalso, update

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


@pytest.mark.parametrize(
    "clave", ["x" * 5000, "a" * 65, "%00", "..%2f..", "a%20b", "%E2%82%AC", "%0a", "a.b", "a%2Fb", "%ff%fe"]
)
async def test_una_clave_con_forma_invalida_da_401_sin_llegar_al_pool(pool, clave):
    cliente = montar(pool)
    r = await cliente.post(f"/api/bot/telegram/{clave}", json=update(), headers={CABECERA: _secreto()})
    # 404 solo cuando la ruta ni siquiera matchea (una barra codificada parte el segmento).
    assert r.status_code == (404 if "%2F" in clave.upper() else 401), clave
    assert pool.eventos == []


async def test_una_clave_que_postgres_rechaza_nunca_da_500(pool, datos_bot):
    import asyncpg

    async def fetchrow(sql, *args):
        raise asyncpg.exceptions.CharacterNotInRepertoireError("secuencia de bytes no válida")

    pool.fetchrow = fetchrow
    cliente = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 401


async def test_cien_pedidos_concurrentes_con_secreto_incorrecto_sobre_una_clave_existente_no_pasan_del_tope(pool):
    original = pool.fetchrow

    async def lento(sql, *args):
        await asyncio.sleep(0.05)
        return await original(sql, *args)

    pool.fetchrow = lento
    cliente = montar(pool)
    respuestas = await asyncio.gather(
        *(cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()}) for _ in range(100))
    )
    assert {r.status_code for r in respuestas} == {401}
    assert _resoluciones(pool) == 1
    lecturas = pool.eventos.count("leer_secret_webhook")  # el secreto del webhook; "leer_secret" es el token del bot
    assert 1 <= lecturas <= INTENTOS_SECRETO_POR_CLAVE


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
    # Agotado el presupuesto la respuesta es la misma que la de una clave inexistente: nunca un 503 distinguible.
    assert {r.status_code for r in respuestas} == {401}
    assert len({r.content for r in respuestas}) == 1 and all("retry-after" not in r.headers for r in respuestas)


# --- Clave conocida con secreto distinto: tope por clave ----------------------------------------


async def test_secretos_incorrectos_contra_una_clave_conocida_hacen_pocas_consultas(pool):
    cliente = montar(pool)
    codigos = {(await cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()})).status_code for _ in range(60)}
    assert codigos == {401}
    lecturas = pool.eventos.count("leer_secret_webhook")  # "leer_secret" es el token: con secreto malo nunca se lee
    assert 1 <= lecturas <= INTENTOS_SECRETO_POR_CLAVE + 1  # el primero va con la resolución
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
    # Una lectura por cada update legítimo (4) más, como mucho, los intentos que el tope deja pasar a los inventados.
    assert pool.eventos.count("leer_secret_webhook") <= 4 + INTENTOS_SECRETO_POR_CLAVE
    assert pool.eventos.count("leer_secret") == 4  # el token solo se lee con el secreto correcto


async def test_tras_rotar_el_secreto_el_nuevo_se_acepta(pool, datos_bot):
    cliente = montar(pool)
    assert (await cliente.post(RUTA, json=update(1), headers={CABECERA: datos_bot[1]})).status_code == 200
    nuevo = _secreto()
    pool.webhook_secret = nuevo  # el secreto del webhook se guarda aparte del token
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


async def _resolver(pre: Preautenticacion, clave: str, resultado=None):
    async def consulta():
        return resultado

    return await pre.resolver(clave, consulta)


async def test_el_presupuesto_de_claves_nuevas_se_agota_y_se_recarga_con_el_tiempo():
    reloj = Reloj()
    pre = Preautenticacion(reloj=reloj)
    agotados = 0
    for i in range(RAFAGA_RESOLUCIONES + 5):
        try:
            await _resolver(pre, f"k{i}")
        except PresupuestoAgotado:
            agotados += 1
    assert agotados == 5
    reloj.ahora += 10
    await _resolver(pre, "otra")


async def test_una_inundacion_de_claves_al_azar_no_deja_sin_presupuesto_a_las_claves_ya_conocidas():
    reloj, secreto = Reloj(), _secreto()
    pre = Preautenticacion(reloj=reloj)
    ids = (uuid.uuid4(), uuid.uuid4())
    await _resolver(pre, "negocio", ids)
    reloj.ahora += VIGENCIA_CLAVE_SEG + 1  # la resolución venció: hay que volver a preguntar
    for i in range(RAFAGA_RESOLUCIONES * 3):
        with contextlib.suppress(PresupuestoAgotado):
            await _resolver(pre, f"azar{i}")
    with pytest.raises(PresupuestoAgotado):
        await _resolver(pre, "otra-al-azar")
    assert pre.evaluar("negocio", secreto).accion is Accion.RESOLVER
    assert await _resolver(pre, "negocio", ids) == ids  # el presupuesto de las conocidas está intacto


async def test_pedidos_concurrentes_con_la_misma_clave_hacen_una_sola_resolucion():
    pre = Preautenticacion(reloj=Reloj())
    llamadas = []

    async def consulta():
        llamadas.append(1)
        await asyncio.sleep(0.05)
        return

    resultados = await asyncio.gather(*(pre.resolver("clave", consulta) for _ in range(100)))
    assert resultados == [None] * 100
    assert len(llamadas) == 1


async def test_si_la_resolucion_en_vuelo_falla_todos_los_que_esperaban_la_reciben_y_nada_queda_guardado():
    pre = Preautenticacion(reloj=Reloj())
    llamadas = []

    async def consulta():
        llamadas.append(1)
        await asyncio.sleep(0.02)
        raise ConnectionError("sin base")

    resultados = await asyncio.gather(*(pre.resolver("k", consulta) for _ in range(10)), return_exceptions=True)
    assert all(isinstance(r, ConnectionError) for r in resultados) and len(llamadas) == 1
    assert pre.evaluar("k", _secreto()).accion is Accion.RESOLVER  # no quedó cacheada


async def test_cien_pedidos_concurrentes_con_una_clave_inexistente_hacen_una_sola_consulta():
    pool = PoolFalso(None, None)
    original = pool.fetchrow

    async def lento(sql, *args):
        await asyncio.sleep(0.05)
        return await original(sql, *args)

    pool.fetchrow = lento
    cliente = montar(pool)
    secreto = _secreto()
    respuestas = await asyncio.gather(
        *(cliente.post(RUTA, json=update(), headers={CABECERA: secreto}) for _ in range(100))
    )
    assert {r.status_code for r in respuestas} == {401}
    assert _resoluciones(pool) == 1


async def test_atacar_una_clave_conocida_no_corta_al_secreto_legitimo_aunque_venza_la_resolucion():
    reloj, legitimo = Reloj(), _secreto()
    pre = Preautenticacion(reloj=reloj)
    ids = (uuid.uuid4(), uuid.uuid4())
    await _resolver(pre, "negocio", ids)
    pre.registrar_secreto_vigente("negocio", legitimo)
    reloj.ahora += VIGENCIA_CLAVE_SEG + 1  # vence la resolución cacheada
    acciones = []
    for _ in range(INTENTOS_SECRETO_POR_CLAVE * 3):
        veredicto = pre.evaluar("negocio", _secreto())
        acciones.append(veredicto.accion)
        if veredicto.lector is not None:  # la lectura de cada intento que pasa a la base termina antes de la siguiente
            pre.liberar_lectura("negocio", veredicto.lector)
    assert acciones.count(Accion.RECHAZAR) == INTENTOS_SECRETO_POR_CLAVE * 2  # los inventados se agotan
    assert pre.evaluar("negocio", legitimo).accion is Accion.RESOLVER  # el legítimo sigue pasando
    assert await _resolver(pre, "negocio", ids) == ids
    assert pre.evaluar("negocio", legitimo).accion is Accion.CONTINUAR


async def test_un_negocio_suspendido_con_la_clave_cacheada_deja_de_atenderse_de_inmediato(pool, datos_bot):
    cliente = montar(pool)
    cabeceras = {CABECERA: datos_bot[1]}
    assert (await cliente.post(RUTA, json=update(1), headers=cabeceras)).status_code == 200
    pool.estado_tenant = "suspended"  # dentro de la vigencia de la caché de la resolución
    pool.eventos.clear()
    r = await cliente.post(RUTA, json=update(2), headers=cabeceras)
    assert r.status_code == 401
    assert "dedup" not in pool.eventos and pool.marcas == {"1"}
    pool.eventos.clear()
    assert (await cliente.post(RUTA, json=update(3), headers=cabeceras)).status_code == 401
    assert pool.eventos == []  # la clave quedó invalidada: ni siquiera se consulta
    pool.estado_tenant = "active"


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
    pre.registrar_secreto_vigente("k", secreto)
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
    monkeypatch.setattr(salud, "VIGENCIA_SONDEO_SEG", 60.0)
    # Acá se cuenta cuántas consultas hay, no cuánto tardan: con la máquina cargada el plazo de `/health` respondía 503.
    monkeypatch.setattr("turnos_bot.app.TIMEOUT_HEALTH_SEG", 60.0)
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


# --- Respuestas iguales con el presupuesto agotado y ataque sostenido ---------------------------------


async def test_con_el_presupuesto_de_resoluciones_agotado_la_respuesta_es_igual_a_la_de_una_clave_inexistente(
    pool, datos_bot
):
    desconocida = PoolFalso(None, None)
    cliente = montar(desconocida)
    secreto = _secreto()
    respuestas = []
    for i in range(RAFAGA_RESOLUCIONES + 10):
        respuestas.append(await cliente.post(f"/api/bot/telegram/azar{i}", json=update(), headers={CABECERA: secreto}))
    assert _resoluciones(desconocida) < RAFAGA_RESOLUCIONES + 10  # el presupuesto se agotó de verdad
    primera, ultima = respuestas[0], respuestas[-1]
    assert primera.status_code == ultima.status_code == 401
    assert (primera.content, primera.headers.get("content-type")) == (
        ultima.content,
        ultima.headers.get("content-type"),
    )
    assert "retry-after" not in ultima.headers
    # Y es la misma que da una clave conocida con un secreto incorrecto.
    incorrecto = await montar(pool).post(RUTA, json=update(), headers={CABECERA: _secreto()})
    assert (incorrecto.status_code, incorrecto.content) == (ultima.status_code, ultima.content)


async def test_un_ataque_sostenido_sin_huella_previa_no_deja_sin_servicio_al_secreto_correcto(pool, datos_bot):
    cliente = montar(pool)  # app recién armada (deploy): todavía no hay huella del secreto vigente
    for _ in range(INTENTOS_SECRETO_POR_CLAVE * 8):
        assert (await cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()})).status_code == 401
    for numero in (1, 2, 3):
        r = await cliente.post(RUTA, json=update(numero), headers={CABECERA: datos_bot[1]})
        assert r.status_code == 200


async def test_un_ataque_sostenido_tras_rotar_el_secreto_no_deja_sin_servicio_al_nuevo(pool, datos_bot):
    cliente = montar(pool)
    assert (await cliente.post(RUTA, json=update(1), headers={CABECERA: datos_bot[1]})).status_code == 200
    nuevo = _secreto()
    pool.webhook_secret = nuevo  # el secreto del webhook se guarda aparte del token
    for _ in range(INTENTOS_SECRETO_POR_CLAVE * 8):
        await cliente.post(RUTA, json=update(), headers={CABECERA: _secreto()})
    assert (await cliente.post(RUTA, json=update(2), headers={CABECERA: nuevo})).status_code == 200


# --- Lectura única del secreto vigente: concurrencia sin huella previa ---------------------------------


def _con_latencia(pool, monkeypatch, segundos: float = 0.02):
    """La resolución de la clave y las lecturas de la base tardan: todos los pedidos concurrentes se pisan."""
    original = pool.fetchrow

    async def fetchrow(sql, *args):
        await asyncio.sleep(segundos)
        return await original(sql, *args)

    pool.fetchrow = fetchrow
    leer = ConnFalsa.fetchval

    async def fetchval(self, sql, *args):
        await asyncio.sleep(segundos)
        return await leer(self, sql, *args)

    monkeypatch.setattr(ConnFalsa, "fetchval", fetchval)


async def test_cuarenta_updates_legitimos_concurrentes_sobre_una_app_recien_armada_pasan_todos(
    pool, datos_bot, monkeypatch, capturados
):
    _con_latencia(pool, monkeypatch)
    cliente = montar(pool)  # recién armada (deploy): sin huella del secreto vigente
    respuestas = await asyncio.gather(
        *(cliente.post(RUTA, json=update(numero), headers={CABECERA: datos_bot[1]}) for numero in range(1, 61))
    )
    assert [r.status_code for r in respuestas] == [200] * 60
    assert _resoluciones(pool) == 1
    # Cada update legítimo verifica el secreto contra la base (nunca se acepta solo por la huella): 60 lecturas, ni una
    # más, y ninguna lectura de más por el cobro de intentos.
    assert pool.eventos.count("leer_secret_webhook") == 60
    assert capturados.de("acceso_denegado") == []


async def test_updates_legitimos_concurrentes_tras_rotar_el_secreto_pasan_todos(pool, datos_bot, monkeypatch):
    _con_latencia(pool, monkeypatch)
    cliente = montar(pool)
    assert (await cliente.post(RUTA, json=update(1000), headers={CABECERA: datos_bot[1]})).status_code == 200
    nuevo = _secreto()
    pool.webhook_secret = nuevo
    respuestas = await asyncio.gather(
        *(cliente.post(RUTA, json=update(numero), headers={CABECERA: nuevo}) for numero in range(1, 41))
    )
    assert [r.status_code for r in respuestas] == [200] * 40


async def test_correctos_e_incorrectos_concurrentes_pasan_los_correctos_y_las_lecturas_siguen_acotadas(
    pool, datos_bot, monkeypatch
):
    _con_latencia(pool, monkeypatch)
    cliente = montar(pool)
    pedidos = []
    for numero in range(1, 81):
        malo = numero % 2 == 0
        secreto = _secreto() if malo else datos_bot[1]
        pedidos.append(cliente.post(RUTA, json=update(numero), headers={CABECERA: secreto}))
    respuestas = await asyncio.gather(*pedidos)
    codigos = {numero: r.status_code for numero, r in zip(range(1, 81), respuestas, strict=True)}
    assert all(codigos[n] == 200 for n in codigos if n % 2 == 1)
    assert all(codigos[n] == 401 for n in codigos if n % 2 == 0)
    incorrectos_leidos = pool.eventos.count("leer_secret_webhook") - 40  # 40 correctos leen una vez cada uno
    assert 0 <= incorrectos_leidos <= INTENTOS_SECRETO_POR_CLAVE


@pytest.fixture
def capturados():
    with capturar_eventos() as eventos_capturados:
        yield eventos_capturados


# --- Una lectura que falla por la base no gasta el presupuesto del secreto correcto ------------------------------


def _lectura_del_secreto_falla(monkeypatch, fallas: dict):
    leer = ConnFalsa.fetchval

    async def fetchval(self, sql, *args):
        if "get_integration_webhook_secret" in sql and fallas["activa"]:
            raise ConnectionError("base caída")
        return await leer(self, sql, *args)

    monkeypatch.setattr(ConnFalsa, "fetchval", fetchval)


async def test_si_la_lectura_del_secreto_falla_tras_resolver_da_503_y_al_recuperarse_pasa_el_correcto(
    pool, datos_bot, monkeypatch, capturados
):
    fallas = {"activa": True}
    _lectura_del_secreto_falla(monkeypatch, fallas)
    cliente = montar(pool)
    for numero in range(1, INTENTOS_SECRETO_POR_CLAVE * 2):
        r = await cliente.post(RUTA, json=update(numero), headers={CABECERA: datos_bot[1]})
        assert r.status_code == 503, numero  # nunca 401: el secreto no se pudo comparar
    assert _resoluciones(pool) == 1  # la resolución sí salió bien y quedó en la caché
    fallas["activa"] = False
    r = await cliente.post(RUTA, json=update(100), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200
    assert capturados.de("acceso_denegado") == []


async def test_una_lectura_cancelada_devuelve_el_intento():
    reloj = Reloj()
    pre = Preautenticacion(reloj=reloj)
    await _resolver(pre, "k", (uuid.uuid4(), uuid.uuid4()))
    for _ in range(INTENTOS_SECRETO_POR_CLAVE * 3):
        veredicto = pre.evaluar("k", _secreto())
        assert veredicto.accion is Accion.CONTINUAR and veredicto.lector is not None
        pre.liberar_lectura("k", veredicto.lector, devolver_intento=True)  # la lectura no llegó a la base
    # Con lecturas que sí obtienen respuesta el tope sigue en pie.
    aceptadas = 0
    for _ in range(INTENTOS_SECRETO_POR_CLAVE * 3):
        veredicto = pre.evaluar("k", _secreto())
        if veredicto.accion is Accion.CONTINUAR:
            aceptadas += 1
            pre.liberar_lectura("k", veredicto.lector)
    assert aceptadas == INTENTOS_SECRETO_POR_CLAVE


async def test_dos_lectores_solapados_cada_uno_cierra_solo_su_lectura():
    pre = Preautenticacion(reloj=Reloj())
    await _resolver(pre, "k", (uuid.uuid4(), uuid.uuid4()))
    a = pre.evaluar("k", _secreto()).lector
    assert a is not None
    pre.registrar_secreto_vigente("k", _secreto(), a)  # A terminó de leer: cierra la suya y despierta a los demás
    b = pre.evaluar("k", _secreto()).lector  # otro secreto distinto de la huella: B abre una lectura nueva
    assert b is not None and b is not a and not b.espera.done()
    pre.liberar_lectura("k", a, devolver_intento=True)  # el cierre tardío de A (el `finally`) no toca nada
    assert not b.espera.done()
    assert pre.evaluar("k", _secreto()).accion is Accion.ESPERAR  # la lectura de B sigue en vuelo
    pre.liberar_lectura("k", b)
    assert b.espera.done()
