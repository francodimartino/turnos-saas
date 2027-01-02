"""Al cambiar de cuenta de Google, los turnos futuros pasan al calendario nuevo (ARCHITECTURE.md §7.1).

De punta a punta con Postgres real: el panel guarda la conexión, el enviador procesa lo que se encoló y atiende el
retiro de la cuenta anterior, con un calendario simulado por cuenta.
"""

import asyncio
import json
import uuid
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest

from enviador_app.retiro_calendario import RetiradorCalendario
from enviador_app.tests.soporte import CorreoSimulado, GoogleSimulado
from enviador_app.tests.test_integracion import (
    GOOGLE,
    INICIO,
    BotApi,
    PoolDeUnaConexion,
    _enviador,
    negocios,  # noqa: F401 - fixture
)

pytestmark = pytest.mark.integracion


class CuentasDeGoogle:
    """Un calendario por cuenta: el refresh token dice cuál es y el token de acceso la lleva en cada pedido."""

    def __init__(self):
        self.anterior, self.nueva = GoogleSimulado(), GoogleSimulado()
        self.cliente = httpx.AsyncClient(transport=httpx.MockTransport(self._responder))

    async def _responder(self, req):
        if req.url.path == "/revoke":
            return httpx.Response(200)
        if req.url.host == "oauth2.googleapis.com":
            cuenta = parse_qs(req.content.decode())["refresh_token"][0]
            return httpx.Response(200, json={"access_token": cuenta, "expires_in": 3600})
        cuenta = req.headers["authorization"].removeprefix("Bearer ")
        return await getattr(self, cuenta)._responder_async(req)


async def _conectar(conectar_como, d, cuenta):
    dashboard = await conectar_como("dashboard_service")
    async with dashboard.transaction():
        await dashboard.execute("select set_config('app.current_tenant_id', $1, true)", str(d["tenant"]))
        await dashboard.fetchval(
            "select public.store_professional_integration('google_calendar', $1, $2::jsonb, $3)",
            d["prof"],
            json.dumps({"calendar_id": "primary", "cuenta_google": cuenta}),
            json.dumps({"refresh_token": cuenta}),
        )


async def _otro_turno(db, d, dias):
    turno = uuid.uuid4()
    await db.execute(
        "insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) "
        "values ($1, $2, $3, $4, $5, tstzrange($6::timestamptz, $6::timestamptz + interval '30 minutes'), 'confirmed')",
        turno,
        d["tenant"],
        d["cliente"],
        d["servicio"],
        d["prof"],
        INICIO + timedelta(days=dias),
    )
    return turno


async def _encolar(db, d, turno):
    await db.execute(
        "insert into public.notification_outbox (tenant_id, destino, template, params) "
        "values ($1, 'negocio', 'sincronizacion_calendar', jsonb_build_object('booking_id', $2::text))",
        d["tenant"],
        str(turno),
    )


async def _pedidos_pendientes(db, d):
    return await db.fetchval(
        "select count(*) from public.notification_outbox where tenant_id = $1 and status = 'pending' "
        "and template = 'sincronizacion_calendar'",
        d["tenant"],
    )


async def _sincronizar(conn, cuentas):
    env = _enviador(conn, BotApi(), CorreoSimulado(), http=cuentas.cliente, google=GOOGLE)
    await env.ciclo(asyncio.Event())


@pytest.fixture
async def conectado(negocios, conectar_como, db_superuser):  # noqa: F811
    """Un negocio con la cuenta anterior conectada y tres turnos futuros confirmados, ya en su calendario."""
    # el reclamo de retiros es de todos los negocios: que solo queden los de acá
    await db_superuser.execute("delete from public.calendar_retiros")
    d = await negocios(bot=False)
    d["movido"] = await _otro_turno(db_superuser, d, 1)
    d["cancelado"] = await _otro_turno(db_superuser, d, 2)
    await _conectar(conectar_como, d, "anterior")
    cuentas = CuentasDeGoogle()
    for turno in (d["booking"], d["movido"], d["cancelado"]):
        await _encolar(db_superuser, d, turno)
    enviador = await conectar_como("enviador")
    await _sincronizar(enviador, cuentas)
    assert len(cuentas.anterior.eventos) == 3 and not cuentas.nueva.eventos
    try:
        yield d, cuentas, enviador
    finally:
        await db_superuser.execute(
            "delete from vault.secrets where id in "
            "(select secret_id from public.calendar_retiros where tenant_id = $1)",
            d["tenant"],
        )
        await db_superuser.execute("delete from public.calendar_retiros where tenant_id = $1", d["tenant"])


async def _retirar(db, enviador, cuentas, d):
    """Atiende todos los retiros pendientes del negocio."""
    await db.execute(
        "update public.calendar_retiros set proximo_intento_at = now() where tenant_id = $1 and estado = 'pendiente'",
        d["tenant"],
    )
    retirador = RetiradorCalendario(PoolDeUnaConexion(enviador), google=GOOGLE, cliente_http=cuentas.cliente)
    atendidos = 0
    while await retirador.atender_uno():
        atendidos += 1
    assert atendidos


async def _ids_de_evento(db, d, *turnos):
    """El id de evento guardado en cada turno (los tres del negocio si no se dicen cuáles)."""
    filas = await db.fetch("select id, google_calendar_event_id from public.bookings where tenant_id = $1", d["tenant"])
    guardados = {f["id"]: f["google_calendar_event_id"] for f in filas}
    return [guardados[t] for t in turnos or (d["booking"], d["movido"], d["cancelado"])]


def _una_vez_cada_uno(calendario, ids):
    assert None not in ids and len(set(ids)) == len(ids)
    assert sorted(calendario.eventos) == sorted(ids)


async def test_los_turnos_pasan_a_la_cuenta_nueva_una_vez_y_el_retiro_no_los_borra(
    conectado, conectar_como, db_superuser
):
    d, cuentas, enviador = conectado
    await _conectar(conectar_como, d, "nueva")
    await _sincronizar(enviador, cuentas)
    ids = await _ids_de_evento(db_superuser, d)
    _una_vez_cada_uno(cuentas.nueva, ids)

    await _retirar(db_superuser, enviador, cuentas, d)
    assert cuentas.anterior.eventos == {}
    await _sincronizar(enviador, cuentas)  # lo que el retiro vuelve a pedir
    _una_vez_cada_uno(cuentas.nueva, ids)
    assert cuentas.nueva.creados == 3 and await _ids_de_evento(db_superuser, d) == ids
    assert await _pedidos_pendientes(db_superuser, d) == 0


async def test_volver_a_una_cuenta_ya_retirada_la_deja_con_cada_turno_una_vez(conectado, conectar_como, db_superuser):
    d, cuentas, enviador = conectado
    for cuenta, otra in (("nueva", "anterior"), ("anterior", "nueva"), ("nueva", "anterior")):  # B, A, B
        await _conectar(conectar_como, d, cuenta)
        await _sincronizar(enviador, cuentas)
        await _retirar(db_superuser, enviador, cuentas, d)
        await _sincronizar(enviador, cuentas)
        ids = await _ids_de_evento(db_superuser, d)
        _una_vez_cada_uno(getattr(cuentas, cuenta), ids)
        assert getattr(cuentas, otra).eventos == {}
        assert await _pedidos_pendientes(db_superuser, d) == 0


async def test_volver_a_la_cuenta_anterior_con_su_retiro_pendiente_no_borra_los_nuevos(
    conectado, conectar_como, db_superuser
):
    d, cuentas, enviador = conectado
    await _conectar(conectar_como, d, "nueva")
    await _sincronizar(enviador, cuentas)
    await _conectar(conectar_como, d, "anterior")
    await _sincronizar(enviador, cuentas)
    ids = await _ids_de_evento(db_superuser, d)
    await _retirar(db_superuser, enviador, cuentas, d)  # los dos: el de la anterior y el de la nueva
    await _sincronizar(enviador, cuentas)
    _una_vez_cada_uno(cuentas.anterior, ids)
    assert cuentas.nueva.eventos == {}


async def test_mover_y_cancelar_despues_de_volver_a_una_cuenta_toca_el_evento_nuevo(
    conectado, conectar_como, db_superuser
):
    d, cuentas, enviador = conectado
    await _conectar(conectar_como, d, "nueva")
    await _sincronizar(enviador, cuentas)
    await _retirar(db_superuser, enviador, cuentas, d)
    await _conectar(conectar_como, d, "anterior")
    await _sincronizar(enviador, cuentas)
    ids = await _ids_de_evento(db_superuser, d)
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["cancelado"])
    await db_superuser.execute(
        "update public.bookings set time_range = tstzrange($2::timestamptz, $2::timestamptz + interval '30 minutes') "
        "where id = $1",
        d["movido"],
        INICIO + timedelta(days=10),
    )
    for turno in (d["movido"], d["cancelado"]):
        await _encolar(db_superuser, d, turno)
    await _sincronizar(enviador, cuentas)
    _una_vez_cada_uno(cuentas.anterior, ids[:2])
    assert cuentas.anterior.eventos[ids[1]]["start"]["dateTime"].startswith("2031-03-11")


async def test_reconectar_la_cuenta_nueva_y_repetir_un_pedido_no_duplica(conectado, conectar_como, db_superuser):
    d, cuentas, enviador = conectado
    await _conectar(conectar_como, d, "nueva")
    await _sincronizar(enviador, cuentas)
    ids = await _ids_de_evento(db_superuser, d)
    # el proceso murió antes de guardar el id y el pedido se repite
    await db_superuser.execute("update public.bookings set google_calendar_event_id = null where id = $1", d["booking"])
    await _encolar(db_superuser, d, d["booking"])
    await _sincronizar(enviador, cuentas)
    _una_vez_cada_uno(cuentas.nueva, ids)
    assert cuentas.nueva.creados == 3 and await _ids_de_evento(db_superuser, d) == ids
    await _conectar(conectar_como, d, "nueva")
    assert await _pedidos_pendientes(db_superuser, d) == 0


async def test_un_turno_cancelado_o_movido_antes_de_procesarse_queda_como_esta_hoy(
    conectado, conectar_como, db_superuser
):
    d, cuentas, enviador = conectado
    await _conectar(conectar_como, d, "nueva")
    await db_superuser.execute("update public.bookings set status = 'cancelled' where id = $1", d["cancelado"])
    await db_superuser.execute(
        "update public.bookings set time_range = tstzrange($2::timestamptz, $2::timestamptz + interval '30 minutes') "
        "where id = $1",
        d["movido"],
        INICIO + timedelta(days=10),
    )
    await _sincronizar(enviador, cuentas)
    ids = await _ids_de_evento(db_superuser, d, d["booking"], d["movido"])
    _una_vez_cada_uno(cuentas.nueva, ids)
    assert cuentas.nueva.eventos[ids[1]]["start"]["dateTime"].startswith("2031-03-11")
    assert await _pedidos_pendientes(db_superuser, d) == 0


async def test_un_turno_pasado_a_otra_persona_sin_calendario_no_aparece_en_la_cuenta_nueva(
    conectado, conectar_como, db_superuser
):
    d, cuentas, enviador = conectado
    await _conectar(conectar_como, d, "nueva")
    otra = uuid.uuid4()
    await db_superuser.execute(
        "insert into public.professionals (id, tenant_id, name) values ($1, $2, 'Q')", otra, d["tenant"]
    )
    await db_superuser.execute("update public.bookings set professional_id = $2 where id = $1", d["movido"], otra)
    await _sincronizar(enviador, cuentas)
    _una_vez_cada_uno(cuentas.nueva, await _ids_de_evento(db_superuser, d, d["booking"], d["cancelado"]))
    assert await _pedidos_pendientes(db_superuser, d) == 0
