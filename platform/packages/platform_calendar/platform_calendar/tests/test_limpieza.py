import uuid

import httpx
import pytest

from platform_calendar import TextoNeutro, crear_calendario

PROF = uuid.uuid4()
TEXTO = TextoNeutro("Evento sin datos", "Datos eliminados.")


async def _conectado(config, almacen, google):
    s = crear_calendario(config, almacen, google.cliente())
    integ = await almacen.guardar_profesional(PROF, None, '{"refresh_token": "' + google.refresh_emitido + '"}')
    return s, integ


async def test_anonimizar_eventos_reescribe_con_el_texto_recibido_y_sin_invitados(config, almacen, google):
    s, integ = await _conectado(config, almacen, google)
    fallidos = await s.anonimizar_eventos([(integ, "e1"), (integ, "e2")], TEXTO)
    assert fallidos == []
    parches = [p for p in google.pedidos if p[0] == "PATCH"]
    assert len(parches) == 2 and parches[0][1].endswith("/calendars/primary/events/e1")
    for cuerpo in google.cuerpos_json("PATCH"):
        assert cuerpo["summary"] == TEXTO.titulo and cuerpo["description"] == TEXTO.descripcion
        assert cuerpo["attendees"] == []
    # un solo refresco de token para los dos eventos de la misma conexión
    assert sum(1 for p in google.pedidos if "oauth2" in p[1]) == 1


async def test_anonimizar_eventos_devuelve_fallidos_sin_lanzar(config, almacen, google):
    s, integ = await _conectado(config, almacen, google)
    eliminada = uuid.uuid4()  # conexión que ya no existe
    google.eventos_status.update({"e403": 403, "e500": 500, "e503": 503})
    pares = [(integ, "ok"), (integ, "e403"), (integ, "e500"), (integ, "e503"), (eliminada, "eX")]
    fallidos = await s.anonimizar_eventos(pares, TEXTO)
    por_evento = {f.event_id: f for f in fallidos}
    assert set(por_evento) == {"e403", "e500", "e503", "eX"}
    assert por_evento["e403"].motivo == "sin_permiso"
    assert por_evento["e500"].motivo == "error_api"
    assert por_evento["e503"].motivo == "error_api"
    assert por_evento["eX"].motivo == "conexion_eliminada"
    assert por_evento["eX"].integration_id == eliminada


@pytest.mark.parametrize("estado", [404, 410])
async def test_un_evento_que_google_dice_que_no_existe_cuenta_como_limpio(config, almacen, google, estado):
    # el evento nunca llegó a crearse o ya se borró: no hay nada que limpiar y no queda nada reintentable
    s, integ = await _conectado(config, almacen, google)
    google.eventos_status.update({"gone": estado})
    fallidos = await s.anonimizar_eventos([(integ, "gone"), (integ, "ok")], TEXTO)
    assert fallidos == []
    assert [p[1].rsplit("/", 1)[-1] for p in google.pedidos if p[0] == "PATCH"] == ["gone", "ok"]


async def test_un_404_no_oculta_el_error_de_los_demas_eventos(config, almacen, google):
    s, integ = await _conectado(config, almacen, google)
    google.eventos_status.update({"gone": 404, "e403": 403})
    fallidos = await s.anonimizar_eventos([(integ, "gone"), (integ, "e403")], TEXTO)
    assert [(f.event_id, f.motivo) for f in fallidos] == [("e403", "sin_permiso")]


async def test_si_la_conexion_se_elimina_entre_dos_eventos_el_resto_queda_registrado_sin_lanzar(config, almacen, google):
    s, integ = await _conectado(config, almacen, google)
    otro_profesional = uuid.uuid4()
    otra = await almacen.guardar_profesional(
        otro_profesional, None, '{"refresh_token": "' + google.refresh_emitido + '"}'
    )
    await almacen.eliminar_profesional(otro_profesional)  # desconectaron justo antes de que le toque a su evento
    fallidos = await s.anonimizar_eventos([(integ, "ok"), (otra, "sobrante"), (integ, "ok2")], TEXTO)
    assert [(f.event_id, f.motivo) for f in fallidos] == [("sobrante", "conexion_eliminada")]


async def test_anonimizar_eventos_token_vencido(config, almacen, google):
    s, integ = await _conectado(config, almacen, google)
    google.refresh_token_valido = "otro"  # Google rechaza el refresh_token guardado
    fallidos = await s.anonimizar_eventos([(integ, "e1"), (integ, "e2")], TEXTO)
    assert [f.motivo for f in fallidos] == ["token_vencido", "token_vencido"]
    assert not any(p[0] == "PATCH" for p in google.pedidos)


async def test_fallidos_solo_llevan_ids_y_motivo(config, almacen, google):
    s, integ = await _conectado(config, almacen, google)
    google.eventos_status["e1"] = 403
    fallidos = await s.anonimizar_eventos([(integ, "e1")], TEXTO)
    texto = repr(fallidos)
    for v in (google.access_emitido, google.refresh_emitido, config.client_secret):
        assert v not in texto
    assert set(fallidos[0]._fields) == {"integration_id", "event_id", "motivo"}


async def test_anonimizar_eventos_error_de_red_no_lanza(config, almacen):
    def roto(request):
        raise httpx.ConnectError("sin red")

    s = crear_calendario(config, almacen, httpx.AsyncClient(transport=httpx.MockTransport(roto)))
    integ = await almacen.guardar_profesional(PROF, None, '{"refresh_token": "x"}')
    fallidos = await s.anonimizar_eventos([(integ, "e1")], TEXTO)
    assert [f.motivo for f in fallidos] == ["error_red"]


async def test_anonimizar_eventos_sin_pares(config, almacen, google):
    s = crear_calendario(config, almacen, google.cliente())
    assert await s.anonimizar_eventos([], TEXTO) == []
