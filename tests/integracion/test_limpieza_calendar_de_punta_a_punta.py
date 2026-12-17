"""Recorrido completo: la persona borra sus datos con Google caído y el job de purga deja el evento sin su nombre.

Contra Postgres real: el enviador (rol `enviador`) agota los reclamos de la sincronización sin poder reescribir el
evento y deja `calendar_scrub_failed` con su id y su integración; el job de purga (rol `purge_job`) lo anonimiza cuando
Google vuelve, o lo da por resuelto si Google dice que ya no existe (404 o 410), y la limpieza deja de estar pendiente.
"""

import asyncio
import json

import pytest
from enviador_app.tests.soporte import GoogleSimulado
from enviador_app.tests.test_integracion import (
    GOOGLE,
    PoolDeUnaConexion,
    _con_calendar,
    _encolar_sincronizacion,
    _enviador_con_google,
    _fila,
    negocios,  # noqa: F401 - fixture
)
from jobs_purga.reintento_calendar import ConfigReintento, reintentar_limpiezas
from platform_calendar import crear_calendario
from platform_secrets import crear_almacen
from turnos_negocio.calendario import TEXTO_EVENTO_ANONIMIZADO

pytestmark = pytest.mark.integracion

asyncpg = pytest.importorskip("asyncpg")


class Reportador:
    def __init__(self):
        self.mensajes, self.excepciones = [], []

    def capturar_mensaje(self, mensaje, **contexto):
        self.mensajes.append((mensaje, contexto))

    def capturar_excepcion(self, exc, **contexto):
        self.excepciones.append((exc, contexto))


async def _persona_borra_sus_datos(db, d):
    await db.execute(
        "update public.bookings set google_calendar_event_id = 'evento-del-turno' where id = $1", d["booking"]
    )
    await db.execute("update public.end_customers set deleted_at = now() where id = $1", d["cliente"])


async def _pendientes(db):
    return await db.fetch("select tenant_id, event_id from public.calendar_scrubs_pending_core(null, null)")


async def _correr_job(conectar_como, google):
    conn = await conectar_como("purge_job")
    pool = PoolDeUnaConexion(conn)

    def fabrica(base):
        return crear_calendario(GOOGLE, crear_almacen(base), google.cliente)

    return await reintentar_limpiezas(
        pool, fabrica, Reportador(), ConfigReintento(), texto_neutro=TEXTO_EVENTO_ANONIMIZADO
    )


async def test_la_persona_borra_sus_datos_con_google_caido_y_el_job_deja_el_evento_sin_su_nombre(
    conectar_como,
    db_superuser,
    negocios,  # noqa: F811
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await _persona_borra_sus_datos(db_superuser, d)
    id_ = await _encolar_sincronizacion(db_superuser, d, intentos=4)
    google = GoogleSimulado()
    google.eventos["evento-del-turno"] = {"summary": "Corte — Ana Perez", "description": "Cliente: Ana Perez"}
    google.errores = [503]  # Google caído justo cuando el enviador reescribe el evento
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id_))["status"] == "failed"
    assert "Ana" in json.dumps(google.eventos["evento-del-turno"])  # el nombre sigue en Google
    (pendiente,) = await _pendientes(db_superuser)
    assert (pendiente["tenant_id"], pendiente["event_id"]) == (d["tenant"], "evento-del-turno")  # y el panel lo ve

    resultado = await _correr_job(conectar_como, google)  # Google volvió
    assert resultado.resueltas == 1 and resultado.ok
    assert "Ana" not in json.dumps(google.eventos["evento-del-turno"])
    assert await _pendientes(db_superuser) == []


async def test_una_limpieza_de_un_evento_que_nunca_existio_la_da_por_resuelta_el_job(
    conectar_como,
    db_superuser,
    negocios,  # noqa: F811
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    await db_superuser.execute("update public.end_customers set deleted_at = now() where id = $1", d["cliente"])
    await _encolar_sincronizacion(db_superuser, d, intentos=5)  # nunca llegó a crearse nada; el reclamo la da de baja
    google = GoogleSimulado()
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    (pendiente,) = await _pendientes(db_superuser)
    assert pendiente["event_id"] == str(d["booking"]).replace("-", "")  # el id determinístico, por si se creó
    resultado = await _correr_job(conectar_como, google)  # Google responde 404
    assert resultado.resueltas == 1 and resultado.persistentes == 0 and resultado.ok
    assert await _pendientes(db_superuser) == []
