# ruff: noqa: F811 - `negocios` es una fixture importada: el parámetro de cada test la redefine a propósito
"""Recorrido completo: la persona borra sus datos con Google caído y el job de purga deja el evento sin su nombre.

Contra Postgres real: el enviador (rol `enviador`) agota los reclamos de la sincronización sin poder reescribir el
evento y deja `calendar_scrub_failed` con su id y su integración; el job de purga (rol `purge_job`) lo anonimiza cuando
Google vuelve, o lo da por resuelto si Google dice que ya no existe (404 o 410), y la limpieza deja de estar pendiente.
"""

import asyncio
import json

import httpx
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


# --- El job solo le quita el nombre a un evento cuando la regla vale AL MOMENTO de limpiar ----------------------------


async def _falla_final_de_una_creacion(conectar_como, db_superuser, d, google):
    """La creación del evento de un turno confirmado falla en el último reclamo (se perdió la respuesta de Google)."""
    google.error_de_red = httpx.ReadTimeout("tardó")
    id_ = await _encolar_sincronizacion(db_superuser, d, intentos=4)
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    assert (await _fila(db_superuser, id_))["status"] == "failed"
    google.error_de_red = None
    google.pedidos.clear()
    (pendiente,) = await _pendientes(db_superuser)
    assert pendiente["event_id"] == str(d["booking"]).replace("-", "")  # el id determinístico, por si se creó


async def test_falla_final_y_sincronizacion_posterior_exitosa_el_job_deja_el_evento_con_su_nombre(
    conectar_como,
    db_superuser,
    negocios,  # noqa: F811
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    await _falla_final_de_una_creacion(conectar_como, db_superuser, d, google)
    # un movimiento posterior desde la web crea (o adopta) el evento con el mismo id y lo guarda
    await _encolar_sincronizacion(db_superuser, d)
    await _enviador_con_google(await conectar_como("enviador"), google).ciclo(asyncio.Event())
    evento = str(d["booking"]).replace("-", "")
    assert google.eventos[evento]["summary"].startswith("S —")  # el evento existe y su id quedó guardado
    antes = json.dumps(google.eventos[evento])
    google.pedidos.clear()

    resultado = await _correr_job(conectar_como, google)

    assert resultado.resueltas == 1 and resultado.vigentes == 1 and resultado.ok
    assert "PATCH" not in google.metodos() and json.dumps(google.eventos[evento]) == antes  # conserva su nombre
    assert await _pendientes(db_superuser) == []


@pytest.mark.parametrize("cambio", ["cancelado", "ficha_anonimizada"])
async def test_falla_final_y_despues_se_cancela_el_turno_o_se_anonimiza_la_ficha_el_job_limpia_el_evento(
    conectar_como,
    db_superuser,
    negocios,
    cambio,  # noqa: F811
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    evento = str(d["booking"]).replace("-", "")
    google.eventos[evento] = {"summary": "S — Ana Perez", "description": "Cliente: Ana Perez"}  # llegó a Google
    await _falla_final_de_una_creacion(conectar_como, db_superuser, d, google)
    if cambio == "cancelado":
        await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["booking"])
    else:
        await db_superuser.execute("update public.end_customers set deleted_at = now() where id = $1", d["cliente"])

    resultado = await _correr_job(conectar_como, google)

    assert resultado.resueltas == 1 and resultado.vigentes == 0 and resultado.ok
    if cambio == "cancelado":  # el turno cancelado libera el horario: el evento se borra
        assert evento not in google.eventos and google.metodos() == ["DELETE"]
    else:  # la ficha anonimizada con el turno en pie: el evento queda, sin el nombre
        assert "Ana" not in json.dumps(google.eventos[evento]) and google.metodos() == ["PATCH"]
    assert await _pendientes(db_superuser) == []


async def test_falla_final_y_el_job_corre_con_el_turno_todavia_confirmado_no_toca_el_evento(
    conectar_como,
    db_superuser,
    negocios,  # noqa: F811
):
    d = await negocios(bot=False)
    await _con_calendar(conectar_como, d)
    google = GoogleSimulado()
    evento = str(d["booking"]).replace("-", "")
    google.eventos[evento] = {"summary": "S — Ana Perez", "description": "Cliente: Ana Perez"}
    await _falla_final_de_una_creacion(conectar_como, db_superuser, d, google)

    resultado = await _correr_job(conectar_como, google)

    assert resultado.resueltas == 1 and resultado.vigentes == 1 and resultado.ok
    assert google.pedidos == [] and "Ana" in json.dumps(google.eventos[evento])  # el evento sano no se toca
    assert await _pendientes(db_superuser) == []
