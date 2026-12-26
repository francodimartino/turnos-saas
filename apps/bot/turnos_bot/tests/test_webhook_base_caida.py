"""Con la base caída el webhook responde 503 con un código estable y sin el detalle de la falla; el canal reintenta."""

import json

import asyncpg
import pytest

from turnos_bot.tests.conftest import update
from turnos_bot.tests.test_webhook_unitario import CABECERA, RUTA, montar

FALLAS = (
    OSError("conexión cortada: detalle interno"),
    asyncpg.exceptions.ConnectionDoesNotExistError("conexión cortada: detalle interno"),
    asyncpg.exceptions.TooManyConnectionsError("demasiadas conexiones: detalle interno"),
    asyncpg.exceptions.AdminShutdownError("apagado: detalle interno"),
    asyncpg.InterfaceError("pool cerrado: detalle interno"),
)


@pytest.mark.parametrize("falla", FALLAS, ids=lambda f: type(f).__name__)
async def test_la_base_caida_al_resolver_el_negocio_da_503_con_codigo_y_sin_detalle(pool, datos_bot, falla):
    original = pool.fetchrow

    async def fetchrow_caido(sql, *args):
        raise falla

    pool.fetchrow = fetchrow_caido
    cliente, telegram = montar(pool)
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    pool.fetchrow = original
    assert r.status_code == 503
    assert r.headers["retry-after"] == "5"
    assert r.json()["detail"]["codigo"] == "base_no_disponible"
    assert "detalle interno" not in r.text
    assert pool.marcas == set() and telegram.llamadas == []


async def test_un_error_de_programacion_sigue_siendo_500_para_que_el_canal_reintente(pool, datos_bot):
    async def handler(ctx):
        raise RuntimeError("defecto")

    cliente, _ = montar(pool, [handler])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 500
    assert json.loads(r.text) == {"detail": "error interno"}


async def test_una_falla_al_leer_la_anticipacion_maxima_da_503_con_retry_after_y_nunca_500(pool, datos_bot):
    from turnos_dominio import limites

    async def handler(ctx):
        falla = limites.AnticipacionMaximaNoDisponible(limites.CODIGO_ANTICIPACION_NO_DISPONIBLE)
        falla.__cause__ = RuntimeError("detalle interno de la consulta")
        raise falla

    cliente, telegram = montar(pool, [handler])
    r = await cliente.post(RUTA, json=update(), headers={CABECERA: datos_bot[1]})
    assert r.status_code == 503
    assert r.headers["retry-after"] == "5"
    assert r.json()["detail"]["codigo"] == limites.CODIGO_ANTICIPACION_NO_DISPONIBLE
    assert "detalle interno" not in r.text
    assert pool.marcas == set() and telegram.llamadas == []
