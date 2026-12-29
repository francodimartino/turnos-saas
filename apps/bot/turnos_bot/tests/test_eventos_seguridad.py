"""Eventos de seguridad del bot: cuáles emite, que cada hecho da un solo evento, que un borrado solo deja su evento si
se confirmó y que ninguno lleva datos personales. Las respuestas del webhook son las de siempre."""

import json
import secrets
import uuid

import asyncpg
import pytest
from platform_tenancy import ERRORES_SERVICIO_OCUPADO
from turnos_observabilidad import ActorEvento, TipoIdentidad, actor_id_de
from turnos_observabilidad.testing import capturar_eventos, sin_datos_personales

from turnos_bot.despachador import Recursos
from turnos_bot.tests import test_identidad_flujo as identidad
from turnos_bot.tests.conftest import PoolFalso, update
from turnos_bot.tests.test_identidad_flujo import repo  # noqa: F401 - fixture compartida
from turnos_bot.tests.test_webhook_unitario import CABECERA, RUTA, montar


@pytest.fixture
def capturados():
    with capturar_eventos() as eventos_capturados:
        yield eventos_capturados


def _sin_datos(evento: dict) -> None:
    sin_datos_personales(evento, "111", "5491100000000")


# --- acceso_denegado en el webhook ---------------------------------------------------------------------------------


async def test_un_secret_incorrecto_emite_acceso_denegado_con_el_negocio(pool, datos_bot, capturados):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: "i" * 64})
    assert r.status_code == 401
    [evento] = capturados.todos()
    assert evento["evento"] == "acceso_denegado" and evento["resultado"] == "denegado"
    assert evento["recurso"] == "webhook" and evento["motivo"] == "secret_invalido"
    assert evento["tenant_id"] == str(pool.tenant_id) and evento["actor_id"] is None
    assert uuid.UUID(evento["request_id"])
    _sin_datos(evento)


async def test_un_secret_con_forma_invalida_emite_acceso_denegado_sin_negocio_y_sin_tocar_la_base(
    pool, datos_bot, capturados
):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: "incorrecto"})
    assert r.status_code == 401
    [evento] = capturados.todos()
    assert evento["motivo"] == "secret_invalido" and evento["tenant_id"] is None
    assert pool.eventos == []


async def test_sin_la_cabecera_del_secret_tambien_emite_un_solo_evento(pool, datos_bot, capturados):
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update())
    assert r.status_code == 401
    assert capturados.tipos() == ["acceso_denegado"]


async def test_una_credencial_de_integracion_invalida_emite_acceso_denegado_con_su_motivo(datos_bot, capturados):
    pool = PoolFalso(uuid.uuid4(), json.dumps({"bot_token": "x", "webhook_secret": "corto"}))
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: "c" * 64})
    assert r.status_code == 401
    [evento] = capturados.todos()
    assert evento["motivo"] == "credencial_invalida" and evento["tenant_id"] == str(pool.tenant_id)


async def test_una_clave_de_negocio_desconocida_emite_acceso_denegado_y_responde_401(datos_bot, capturados):
    pool = PoolFalso(None, None)
    cliente, telegram = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 401 and telegram.llamadas == []
    [evento] = capturados.todos()
    assert evento["motivo"] == "clave_desconocida" and evento["tenant_id"] is None
    assert "clave-no-secreta" not in json.dumps(evento)  # la clave del webhook nunca va en el evento


async def test_un_pedido_valido_no_emite_eventos(pool, datos_bot, capturados):
    cliente, _ = montar(pool, [])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200
    assert capturados.todos() == []


async def test_un_payload_invalido_o_duplicado_no_emite_eventos(pool, datos_bot, capturados):
    cliente, _ = montar(pool, [])
    cabeceras = {CABECERA: datos_bot[1]}
    assert (await cliente.post(RUTA, content=b"", headers=cabeceras)).status_code == 200
    assert (await cliente.post(RUTA, json=update(), headers=cabeceras)).status_code == 200
    assert (await cliente.post(RUTA, json=update(), headers=cabeceras)).status_code == 200
    assert capturados.todos() == []


async def test_pedidos_rechazados_a_la_vez_emiten_cada_uno_su_evento_con_su_request_id(pool, datos_bot, capturados):
    import asyncio

    cliente, _ = montar(pool)
    respuestas = await asyncio.gather(
        *(cliente.post(RUTA, json=update(), headers={CABECERA: "x" * 64}) for _ in range(20))
    )
    assert {r.status_code for r in respuestas} == {401}
    assert len({e["request_id"] for e in capturados.todos()}) == 20


# --- fallo_integracion ---------------------------------------------------------------------------------------------


async def test_la_base_caida_emite_fallo_de_integracion_y_responde_503(pool, datos_bot, capturados):
    async def caido(sql, *args):
        raise asyncpg.InterfaceError("pool cerrado: detalle interno")

    pool.fetchrow = caido
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "base_no_disponible"
    [evento] = capturados.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "base_de_datos"
    assert evento["motivo"] == "no_disponible"
    assert "detalle interno" not in json.dumps(evento)


async def test_el_pool_agotado_emite_fallo_de_integracion_y_responde_503(pool, datos_bot, capturados):
    async def agotado(sql, *args):
        raise ERRORES_SERVICIO_OCUPADO[0]()

    pool.fetchrow = agotado
    cliente, _ = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 503
    [evento] = capturados.todos()
    assert evento["evento"] == "fallo_integracion" and evento["motivo"] == "servicio_ocupado"


async def test_un_error_de_programacion_no_es_un_fallo_de_integracion(pool, datos_bot, capturados):
    async def handler(ctx):
        raise RuntimeError("defecto")

    cliente, _ = montar(pool, [handler])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 500
    assert capturados.todos() == []


# --- borrado_datos -------------------------------------------------------------------------------------------------


async def test_confirmar_el_borrado_deja_el_evento_para_despues_del_commit_y_no_lleva_el_chat(repo, capturados):  # noqa: F811
    ficha = identidad._cliente_completo(repo)
    t = identidad.Turno()
    await t.decir("borrar mis datos")
    await t.decir(callback=identidad.flujo.CB_BORRAR_SI)
    # Mientras no hay commit no hay evento: solo está agendado.
    assert capturados.todos() == []
    evento_del_borrado, _limpieza = t.posteriores
    await evento_del_borrado(Recursos(pool=None))
    [evento] = capturados.todos()
    assert evento["evento"] == "borrado_datos" and evento["resultado"] == "ok"
    assert evento["recurso"] == "datos_propios" and evento["motivo"] == "anonimizacion"
    assert evento["tenant_id"] == str(identidad.TENANT)
    # El actor es la ficha (su id estable), nunca el id del chat ni el teléfono.
    assert evento["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.FICHA_CLIENTE, ficha)) and evento[
        "actor_id"
    ] != actor_id_de(ActorEvento(TipoIdentidad.EMAIL, "111"))
    _sin_datos(evento)


async def test_si_el_procesamiento_falla_el_borrado_no_deja_evento(pool, datos_bot, capturados):
    ficha = uuid.uuid4()

    async def handler(ctx):
        ctx.despues_del_commit(identidad.flujo._evento_de_borrado(ctx.tenant_id, ficha))
        raise RuntimeError("falló antes del commit")

    cliente, _ = montar(pool, [handler])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 500
    assert capturados.todos() == []


async def test_un_borrado_confirmado_emite_el_evento_una_sola_vez_por_el_webhook(pool, datos_bot, capturados):
    ficha = uuid.uuid4()

    async def handler(ctx):
        ctx.despues_del_commit(identidad.flujo._evento_de_borrado(ctx.tenant_id, ficha))
        ctx.responder("listo")
        return True

    cliente, _ = montar(pool, [handler])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200
    assert capturados.tipos() == ["borrado_datos"]
    # La misma entrega repetida (deduplicada) no vuelve a borrar ni a emitir.
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 200 and capturados.tipos() == ["borrado_datos"]


# --- la clave del servicio -----------------------------------------------------------------------------------------


def test_la_clave_de_los_eventos_es_obligatoria_en_produccion_y_tiene_largo_minimo():
    from turnos_bot.config import ConfiguracionInvalida, clave_eventos_desde_entorno

    with pytest.raises(ConfiguracionInvalida, match="BOT_CLAVE_HMAC"):
        clave_eventos_desde_entorno({"RENDER": "true"})
    with pytest.raises(ConfiguracionInvalida, match="BOT_CLAVE_HMAC"):
        clave_eventos_desde_entorno({"BOT_CLAVE_HMAC": "corta"})
    clave = secrets.token_urlsafe(32)
    assert clave_eventos_desde_entorno({"RENDER": "true", "BOT_CLAVE_HMAC": clave}) == clave
    assert clave_eventos_desde_entorno({}) != clave_eventos_desde_entorno({})  # en desarrollo, una por proceso


# --- el actor_id: la misma ficha, el mismo seudónimo en cada evento -----------------------------------------------


def test_la_misma_ficha_da_el_mismo_actor_id_en_cada_evento_y_no_sale_en_claro():
    from turnos_bot import eventos as eventos_bot

    ficha = uuid.uuid4()
    with capturar_eventos() as capturados:
        eventos_bot.borrado_datos(identidad.TENANT, ficha)
        eventos_bot.borrado_datos(identidad.TENANT, str(ficha).upper())
        eventos_bot.borrado_datos(identidad.TENANT, uuid.uuid4())
    uno, dos, otro = capturados.todos()
    assert uno["actor_id"] == dos["actor_id"] != otro["actor_id"]
    assert uno["actor_id"] == actor_id_de(ActorEvento(TipoIdentidad.FICHA_CLIENTE, ficha))
    for evento in (uno, dos, otro):
        assert str(ficha) not in json.dumps(evento) and str(ficha).upper() not in json.dumps(evento)
        _sin_datos(evento)


def test_un_id_de_ficha_invalido_descarta_el_evento_sin_romper_al_bot(capturados):
    from turnos_bot import eventos as eventos_bot

    eventos_bot.borrado_datos(identidad.TENANT, "no-es-uuid")  # type: ignore[arg-type]
    eventos_bot.borrado_datos(identidad.TENANT, None)  # type: ignore[arg-type]
    assert capturados.de("borrado_datos") == []
