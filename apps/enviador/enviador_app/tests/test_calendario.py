"""Sincronización de Google Calendar desde el outbox: un test por camino, con la base y Google simulados.

La base falsa responde lo mismo que `leer_turno_calendar`, `guardar_evento_calendar` y `registrar_fallo_calendar`, y
Google lo mismo que su API (409 al crear un id que existe, 404 o 410 al tocar uno que no, invalid_grant al refrescar un
token revocado). Lo que depende de SQL está en los tests de integración.
"""

import asyncio
import json
import logging
import uuid
from datetime import timedelta

import asyncpg
import httpx
import pytest
from platform_calendar import ConfigGoogle
from turnos_negocio.calendario import id_evento_de_turno

from enviador_app.procesador import CredencialesDelLote, ProcesadorOutbox
from enviador_app.tests.soporte import (
    CORTE_SI_SE_CUELGA_SEG,
    CorreoSimulado,
    GoogleSimulado,
    Mundo,
    Reportes,
    RondasDelCorte,
    fila,
    hasta,
    sin_espera,
)

MAX_INTENTOS = 5
REINTENTO = 300
TENANT = uuid.uuid4()
GOOGLE = ConfigGoogle(
    client_id="id-de-prueba.apps.example.test",
    client_secret="valor-de-prueba-del-cliente",
    redirect_uri="https://app.example.test/calendar/callback",
)


def _fila(intentos=1, tenant=TENANT):
    return fila(tenant, "sincronizacion_calendar", intentos, negocio=True)


def _escenario(*, conectado=True, intentos=1, google=GOOGLE, **turno):
    f = _fila(intentos)
    m = Mundo()
    t = m.con_turno(f, **turno)
    if conectado:
        m.con_calendario(t)
    g = GoogleSimulado(m)
    return f, m, t, g, _procesador(m, g, google=google)


def _procesador(m, g, *, google=GOOGLE, **opciones):
    return ProcesadorOutbox(
        m,
        cliente_http=g.cliente,
        cliente_email=CorreoSimulado(mundo=m),
        base_url_telegram="https://api.telegram.org",
        backoff=(),
        esperar=sin_espera,
        max_intentos=MAX_INTENTOS,
        reintento_seg=REINTENTO,
        reportar=Reportes(),
        google=google,
        **opciones,
    )


async def _procesar(proc, f):
    return await proc.procesar(f, CredencialesDelLote())


def _cierre(m, f):
    (c,) = [c for c in m.cierres if c[0] == f["id"]]
    return c[1], c[2], c[3], c[4]  # status, error, reintento, tenant del contexto


# --- Lo que se le hace al calendario según el estado del turno ----------------------------------------------------


async def test_un_turno_confirmado_sin_evento_lo_crea_con_su_id_lo_guarda_y_cierra_la_fila():
    f, m, t, g, proc = _escenario()
    salida = await _procesar(proc, f)
    esperado = id_evento_de_turno(t["booking_id"])
    assert (salida.tipo, salida.motivo) == ("enviada", None)
    assert g.metodos() == ["POST"] and list(g.eventos) == [esperado]
    cuerpo = g.eventos[esperado]
    assert cuerpo["summary"] == "Corte de pelo — Ana Perez" and cuerpo["id"] == esperado
    assert t["evento_id"] == esperado and m.guardados == [(str(TENANT), f["id"], esperado, None)]
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))
    assert m.entregas == {(f["id"], "calendar"): ("sent", None)}


async def test_no_se_trata_como_un_aviso_de_turno():
    f, m, t, g, proc = _escenario()
    correo = CorreoSimulado(mundo=m)
    proc._cliente_email = correo
    await _procesar(proc, f)
    assert correo.enviados == [] and m.registros == [] and m.lecturas_de_secret == []


async def test_un_turno_confirmado_con_evento_lo_reescribe_en_el_horario_nuevo_sin_crear_otro():
    f, m, t, g, proc = _escenario(evento_id="evento-viejo")
    g.eventos["evento-viejo"] = {}
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada"
    assert g.metodos() == ["PUT"] and g.creados == 0
    assert g.eventos["evento-viejo"]["start"]["dateTime"] == t["inicio"].isoformat()
    assert m.guardados == [] and t["evento_id"] == "evento-viejo"  # el id no cambió: no hay nada que guardar


async def test_un_turno_cancelado_con_evento_lo_borra_y_deja_el_turno_sin_id():
    f, m, t, g, proc = _escenario(estado="cancelled", evento_id="evento-viejo")
    g.eventos["evento-viejo"] = {}
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and g.metodos() == ["DELETE"] and g.eventos == {}
    assert t["evento_id"] is None and m.guardados == [(str(TENANT), f["id"], None, "evento-viejo")]
    assert _cierre(m, f)[0] == "sent"


async def test_un_turno_cancelado_sin_evento_previo_no_deja_un_evento_huerfano_ni_falla():
    f, m, t, g, proc = _escenario(estado="cancelled")
    salida = await _procesar(proc, f)
    # intenta borrar el id determinístico (por si una creación murió antes de guardar el suyo): no existe
    assert salida.tipo == "enviada" and g.pedidos == [("DELETE", id_evento_de_turno(t["booking_id"]), {})]
    assert m.guardados == [] and _cierre(m, f)[0] == "sent"


async def test_un_evento_huerfano_de_una_creacion_que_murio_se_borra_al_cancelar():
    f, m, t, g, proc = _escenario(estado="cancelled")
    huerfano = id_evento_de_turno(t["booking_id"])
    g.eventos[huerfano] = {}
    await _procesar(proc, f)
    assert g.eventos == {} and _cierre(m, f)[0] == "sent"


async def test_si_falla_borrar_el_huerfano_la_fila_reintenta_y_al_agotarse_deja_la_limpieza_visible():
    # Google creó el evento pero se perdió la respuesta; la persona cancela con Google caído
    f, m, t, g, proc = _escenario(estado="cancelled")
    huerfano = id_evento_de_turno(t["booking_id"])
    g.eventos[huerfano] = {"summary": "Corte de pelo — Ana Perez"}
    g.errores = [500]
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "http_500") and _cierre(m, f)[0] == "pending"
    assert m.fallos_calendario == [] and huerfano in g.eventos
    ultima, m2, t2, g2, proc2 = _escenario(estado="cancelled", intentos=MAX_INTENTOS)
    g2.errores = [500]
    salida = await _procesar(proc2, ultima)
    assert (salida.tipo, salida.motivo) == ("fallo", "http_500")
    assert m2.fallos_calendario == [(str(TENANT), ultima["id"], "http_500", id_evento_de_turno(t2["booking_id"]))]


async def test_si_se_borra_el_huerfano_en_un_reintento_la_fila_termina_bien():
    f, m, t, g, proc = _escenario(estado="cancelled", intentos=2)
    huerfano = id_evento_de_turno(t["booking_id"])
    g.eventos[huerfano] = {}
    assert (await _procesar(proc, f)).tipo == "enviada" and g.eventos == {} and m.fallos_calendario == []


async def test_un_turno_cancelado_con_el_calendar_desconectado_y_un_evento_guardado_queda_visible():
    f, m, t, g, proc = _escenario(conectado=False, estado="cancelled", evento_id="evento-viejo")
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "sin_integracion")  # permanente: reintentar no lo arregla
    assert m.fallos_calendario == [(str(TENANT), f["id"], "sin_integracion", "evento-viejo")]
    assert g.pedidos == [] and t["evento_id"] == "evento-viejo"


async def test_una_cancelacion_en_el_ultimo_reclamo_cuando_falla_buscar_la_integracion_deja_el_evento_visible():
    f, m, t, g, proc = _escenario(estado="cancelled", evento_id="evento-viejo", intentos=MAX_INTENTOS)
    m.falla_find_integration = RuntimeError("base caída")
    salida = await _procesar(proc, f)
    assert salida.tipo == "fallo"
    assert m.fallos_calendario == [(str(TENANT), f["id"], "error_inesperado", "evento-viejo")]


async def test_cerrar_agotada_de_una_fila_de_calendar_la_cierra_failed_y_registra_en_una_sola_llamada():
    f, m, t, g, proc = _escenario(estado="cancelled", evento_id="evento-viejo", intentos=MAX_INTENTOS)
    assert await proc.cerrar_agotada(f) is True
    # la base infiere el evento (guardado, determinístico o ninguno) y comprueba la integración: acá no se decide
    assert m.fallos_calendario == [(str(TENANT), f["id"], "plazo_agotado", None)] and m.inferidos == [True]
    assert _cierre(m, f) == ("failed", "plazo_agotado", None, str(TENANT)) and len(m.cierres) == 1


async def test_cerrar_agotada_con_la_entrega_de_calendar_ya_enviada_cierra_sent_sin_registrar_un_fallo():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    m.entregas[(f["id"], "calendar")] = ("sent", None)
    assert await proc.cerrar_agotada(f) is True
    assert m.fallos_calendario == [] and _cierre(m, f)[0] == "sent"


async def test_cerrar_agotada_con_reclamos_disponibles_no_registra_ni_cierra_nada():
    f, m, t, g, proc = _escenario(intentos=2)
    assert await proc.cerrar_agotada(f) is False and m.fallos_calendario == [] and m.cierres == []


@pytest.mark.parametrize("falla", ["error", "plazo"])
async def test_cerrar_agotada_si_no_se_pudo_registrar_el_fallo_la_fila_no_se_cierra(falla):
    f, m, t, g, _ = _escenario(estado="cancelled", intentos=MAX_INTENTOS)
    if falla == "error":
        m.falla_registrar_fallo = RuntimeError("base caída")
    else:
        m.demora_registrar_fallo = 3600
    proc = _procesador(m, g, plazo_registro_seg=0.5)
    assert await proc.cerrar_agotada(f) is False
    assert m.cierres == [] and m.fallos_calendario == []  # sigue pending: la baja del reclamo deja el registro


@pytest.mark.parametrize("falla", ["error", "plazo", "fila_ya_cerrada"])
async def test_el_ultimo_intento_no_cierra_la_fila_si_no_se_pudo_registrar_el_fallo(falla):
    f, m, t, g, _ = _escenario(estado="cancelled", intentos=MAX_INTENTOS)
    g.errores = [500]
    if falla == "error":
        m.falla_registrar_fallo = RuntimeError("base caída")
    elif falla == "plazo":
        m.demora_registrar_fallo = 3600
    else:
        m.cierres_perdidos.add(f["id"])
    proc = _procesador(m, g, plazo_registro_seg=0.5)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada"  # no se contó como fallo registrado: no hay constancia
    if falla != "fila_ya_cerrada":
        assert m.cierres == [] and m.fallos_calendario == []
    assert t["evento_id"] is None


async def test_si_falla_leer_el_turno_la_fila_no_se_cierra_y_la_retoma_el_reclamo():
    f, m, t, g, proc = _escenario(estado="cancelled", intentos=MAX_INTENTOS)
    m.falla_resolver = True
    with pytest.raises(RuntimeError):
        await _procesar(proc, f)
    assert m.cierres == [] and m.fallos_calendario == []


async def test_los_motivos_de_calendar_entran_enteros_en_el_codigo_de_la_entrega():
    from enviador_app import calendario
    from enviador_app.procesador import MAX_CODIGO_ERROR

    motivos = [v for k, v in vars(calendario).items() if k.startswith("MOTIVO_") and isinstance(v, str)]
    assert motivos and all(len(m) <= MAX_CODIGO_ERROR for m in motivos), motivos


async def test_una_creacion_que_pudo_dejar_un_evento_y_falla_en_el_ultimo_reclamo_lo_deja_visible():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    g.error_de_red = httpx.ReadTimeout("tardó")  # la respuesta se perdió: Google pudo haberlo creado
    assert (await _procesar(proc, f)).tipo == "fallo"
    assert m.fallos_calendario == [(str(TENANT), f["id"], "error_red", id_evento_de_turno(t["booking_id"]))]


async def test_un_token_vencido_en_una_creacion_no_reporta_un_evento_porque_nunca_se_creo():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    g.token_valido = False
    await _procesar(proc, f)
    assert m.fallos_calendario == [(str(TENANT), f["id"], "token_vencido", None)]


@pytest.mark.parametrize("estado", ["pending", "completed"])
async def test_un_turno_pendiente_o_terminado_nunca_va_al_calendario(estado):
    f, m, t, g, proc = _escenario(estado=estado)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and g.pedidos == [] and g.pedidos_de_token == 0 and m.guardados == []
    assert _cierre(m, f)[0] == "sent"


async def test_un_cliente_anonimizado_no_deja_su_nombre_en_el_evento():
    f, m, t, g, proc = _escenario(cliente=None, cliente_anonimizado=True)
    await _procesar(proc, f)
    (cuerpo,) = g.eventos.values()
    assert "anonimizado" in cuerpo["summary"] and "Ana" not in str(cuerpo)


# --- Sin Calendar, turno inexistente, ya hecho ---------------------------------------------------------------------


async def test_un_negocio_sin_calendar_conectado_completa_la_fila_sin_error_y_sin_hablar_con_google():
    f, m, t, g, proc = _escenario(conectado=False)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("enviada", None)
    assert g.pedidos == [] and g.pedidos_de_token == 0 and m.guardados == [] and m.fallos_calendario == []
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))


async def test_sin_calendar_conectado_tampoco_hace_falta_la_configuracion_de_google():
    f, m, t, g, proc = _escenario(conectado=False, google=None)
    assert (await _procesar(proc, f)).tipo == "enviada"


async def test_con_calendar_conectado_pero_sin_configuracion_de_google_la_fila_reintenta_y_despues_falla_visible():
    f, m, t, g, proc = _escenario(google=None)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "sin_config_google")
    f2, m2, t2, g2, proc2 = _escenario(google=None, intentos=MAX_INTENTOS)
    assert (await _procesar(proc2, f2)).tipo == "fallo"
    assert [(c[2], c[3]) for c in m2.fallos_calendario] == [("sin_config_google", None)]


async def test_el_turno_inexistente_descarta_la_fila_sin_hablar_con_google():
    f, m, t, g, proc = _escenario()
    m.turnos.clear()
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("descartada", "turno_inexistente")
    assert g.pedidos == [] and _cierre(m, f)[0] == "failed"


async def test_si_la_entrega_ya_figura_enviada_cierra_la_fila_sin_volver_a_hablar_con_google():
    f, m, t, g, proc = _escenario()
    m.entregas[(f["id"], "calendar")] = ("sent", None)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and g.pedidos == [] and g.pedidos_de_token == 0
    assert _cierre(m, f)[0] == "sent"


async def test_un_negocio_inactivo_sincroniza_igual_para_no_dejar_eventos_con_el_nombre_de_una_persona():
    f = _fila()
    m = Mundo()
    t = m.con_turno(f, estado="cancelled", evento_id="evento-viejo")
    m.con_calendario(t)
    m.destinos[f["id"]][0]["tenant_active"] = False
    g = GoogleSimulado(m)
    g.eventos["evento-viejo"] = {}
    salida = await _procesar(_procesador(m, g), f)
    assert salida.tipo == "enviada" and g.eventos == {} and t["evento_id"] is None


# --- El evento se borró a mano en Google --------------------------------------------------------------------------


@pytest.mark.parametrize("estado_google", ["404", "410"])
async def test_si_el_evento_se_borro_a_mano_se_crea_de_nuevo_con_otro_id_estable(estado_google):
    f, m, t, g, proc = _escenario(evento_id="evento-viejo")
    if estado_google == "410":
        g.borrados.add("evento-viejo")
    salida = await _procesar(proc, f)
    nuevo = id_evento_de_turno(t["booking_id"], "evento-viejo")
    assert salida.tipo == "enviada" and g.metodos() == ["PUT", "POST"]
    assert list(g.eventos) == [nuevo] and t["evento_id"] == nuevo != "evento-viejo"
    assert m.guardados == [(str(TENANT), f["id"], nuevo, "evento-viejo")]


async def test_borrar_un_evento_que_ya_no_existe_no_es_un_error():
    f, m, t, g, proc = _escenario(estado="cancelled", evento_id="evento-viejo")
    salida = await _procesar(proc, f)  # Google responde 404 al DELETE
    assert salida.tipo == "enviada" and t["evento_id"] is None and m.fallos_calendario == []


# --- Fallas de Google: reintento con espera creciente, y visible al final -------------------------------------------


async def test_un_token_vencido_reintenta_y_en_el_ultimo_intento_falla_visible_sin_perder_el_turno():
    f, m, t, g, proc = _escenario(evento_id="evento-viejo")
    g.token_valido = False
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "token_vencido")
    assert _cierre(m, f) == ("pending", "token_vencido", 30, str(TENANT)) and m.fallos_calendario == []
    assert t["estado"] == "confirmed" and t["evento_id"] == "evento-viejo"
    ultima = _fila(MAX_INTENTOS)
    m.turno_de_fila[ultima["id"]] = t["booking_id"]
    m.poner(ultima, m.destinos[f["id"]])
    salida = await _procesar(proc, ultima)
    assert (salida.tipo, salida.motivo) == ("fallo", "token_vencido")
    assert _cierre(m, ultima)[:2] == ("failed", "token_vencido")
    assert m.fallos_calendario == [(str(TENANT), ultima["id"], "token_vencido", None)]


async def test_un_5xx_de_google_reintenta_con_espera_creciente_hasta_el_tope():
    esperas = []
    for intentos in (1, 2, 3, 4):
        f, m, t, g, proc = _escenario(intentos=intentos)
        g.errores = [503]
        salida = await _procesar(proc, f)
        assert (salida.tipo, salida.motivo) == ("reprogramada", "http_503")
        esperas.append(_cierre(m, f)[2])
        assert t["evento_id"] is None and m.guardados == []
    assert esperas == [30, 120, 300, 300]  # 30 s por 4 en cada reclamo, sin pasar de la espera de una fila reprogramada


async def test_un_error_de_red_de_google_reintenta():
    f, m, t, g, proc = _escenario()
    g.error_de_red = httpx.ConnectError("sin red")
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "error_red") and _cierre(m, f)[0] == "pending"


async def test_un_timeout_de_google_reintenta():
    f, m, t, g, proc = _escenario()
    g.error_de_red = httpx.ReadTimeout("tardó")
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "error_red")


async def test_si_google_no_contesta_dentro_del_plazo_de_la_llamada_se_corta_y_reintenta():
    f, m, t, g, _ = _escenario()
    g.demora = 3600
    proc = _procesador(m, g, plazo_calendario_seg=0.5)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "plazo_calendario")
    assert m.guardados == [] and t["evento_id"] is None


async def test_el_ultimo_intento_con_google_caido_deja_la_fila_failed_y_el_fallo_visible():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    g.errores = [502]
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "http_502")
    assert _cierre(m, f)[:2] == ("failed", "http_502")
    # Google pudo crear el evento antes de fallar: queda visible el id determinístico por si quedó con su nombre
    assert m.fallos_calendario == [(str(TENANT), f["id"], "http_502", id_evento_de_turno(t["booking_id"]))]


async def test_un_rechazo_permanente_de_google_no_reintenta():
    f, m, t, g, proc = _escenario()
    g.errores = [400]
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "http_400")
    assert _cierre(m, f)[:2] == ("failed", "http_400") and len(m.fallos_calendario) == 1


async def test_si_no_se_pudo_borrar_el_evento_al_final_queda_visible_la_limpieza_con_el_id_del_evento():
    f, m, t, g, proc = _escenario(estado="cancelled", evento_id="evento-viejo", intentos=MAX_INTENTOS)
    g.eventos["evento-viejo"] = {}
    g.errores = [500]
    salida = await _procesar(proc, f)
    assert salida.tipo == "fallo"
    assert m.fallos_calendario == [(str(TENANT), f["id"], "http_500", "evento-viejo")]
    assert t["evento_id"] == "evento-viejo"  # el id sigue guardado: el reintento de limpiezas lo encuentra


async def test_si_falla_la_lectura_del_turno_la_fila_reintenta():
    f, m, t, g, proc = _escenario()
    m.falla_leer_turno = RuntimeError("base caída")
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "error_inesperado") and g.pedidos == []


# --- Idempotencia: muerte entre crear el evento y guardar su id; dos instancias -------------------------------------


async def test_si_falla_guardar_el_id_el_reintento_no_duplica_el_evento():
    f, m, t, g, proc = _escenario()
    m.falla_guardar_evento = RuntimeError("base caída")
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "evento_sin_guardar")
    assert g.creados == 1 and t["evento_id"] is None  # el evento existe en Google y la base no sabe su id
    m.falla_guardar_evento = None
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada"
    assert g.creados == 1 and len(g.eventos) == 1  # el reintento lo reencontró (409) y lo dejó al día
    assert g.metodos() == ["POST", "POST", "PUT"] and t["evento_id"] == id_evento_de_turno(t["booking_id"])


async def test_si_el_proceso_muere_justo_despues_de_crear_el_evento_el_reintento_no_lo_duplica():
    f, m, t, g, proc = _escenario()

    async def muerte():
        await asyncio.sleep(3600)  # Google ya creó el evento; el proceso se corta antes de recibir la respuesta

    g.tras_crear = muerte
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await hasta(lambda: g.creados > 0)
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert m.cierres == [] and t["evento_id"] is None and len(g.eventos) == 1
    g.tras_crear = None
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert g.creados == 1 and len(g.eventos) == 1 and t["evento_id"] == id_evento_de_turno(t["booking_id"])


async def test_un_corte_a_mitad_de_la_llamada_no_cierra_la_fila_ni_guarda_nada():
    f, m, t, g, proc = _escenario()
    g.demora = 3600
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await hasta(lambda: g.entrados > 0)  # el pedido del evento está en Google, sin respuesta
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert m.cierres == [] and m.guardados == [] and m.fallos_calendario == [] and m.tx_abiertas == 0


async def test_un_corte_mientras_se_guarda_el_id_deja_la_escritura_terminar(monkeypatch):
    corte = RondasDelCorte(monkeypatch)
    f, m, t, g, proc = _escenario()
    escribiendo, soltar = asyncio.Event(), asyncio.Event()

    async def escritura_lenta():
        escribiendo.set()
        await soltar.wait()

    m.antes_de_guardar.append(escritura_lenta)
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await asyncio.wait_for(escribiendo.wait(), CORTE_SI_SE_CUELGA_SEG)  # ya está escribiendo el id
    tarea.cancel()
    await hasta(lambda: corte.rondas == 1)  # el corte llegó y espera a la escritura
    soltar.set()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert t["evento_id"] == id_evento_de_turno(t["booking_id"])  # la escritura terminó antes de que siguiera el corte
    assert m.tx_abiertas == 0


async def test_dos_instancias_con_la_misma_fila_dejan_un_solo_evento():
    f, m, t, g, _ = _escenario()
    g.retener = asyncio.Event()
    a, b = _procesador(m, g), _procesador(m, g)
    tarea = asyncio.gather(_procesar(a, f), _procesar(b, f))
    await hasta(lambda: g.entrados == 2)  # las dos están creando el evento a la vez
    g.retener.set()
    salidas = await asyncio.wait_for(tarea, CORTE_SI_SE_CUELGA_SEG)
    tipos = [s.tipo for s in salidas]  # la que llega tarde ya no encuentra la fila abierta
    assert "enviada" in tipos and set(tipos) <= {"enviada", "cerrada"}
    assert g.creados == 1 and list(g.eventos) == [id_evento_de_turno(t["booking_id"])]
    assert t["evento_id"] == id_evento_de_turno(t["booking_id"])


async def test_dos_cambios_seguidos_leen_el_estado_actual_y_no_duplican_ni_se_pisan():
    f1, m, t, g, proc = _escenario()
    f2 = _fila()
    m.turno_de_fila[f2["id"]] = t["booking_id"]
    m.poner(f2, m.destinos[f1["id"]])
    t["inicio"] = t["inicio"].replace(hour=18)  # el segundo cambio ya se aplicó cuando se procesa el primero
    assert (await _procesar(proc, f1)).tipo == "enviada"
    assert (await _procesar(proc, f2)).tipo == "enviada"
    assert g.creados == 1 and len(g.eventos) == 1
    (cuerpo,) = g.eventos.values()
    assert cuerpo["start"]["dateTime"] == t["inicio"].isoformat()


async def test_un_turno_cancelado_antes_de_procesar_su_creacion_no_crea_nada():
    f1, m, t, g, proc = _escenario()
    f2 = _fila()
    m.turno_de_fila[f2["id"]] = t["booking_id"]
    m.poner(f2, m.destinos[f1["id"]])
    t["estado"] = "cancelled"  # cuando se procesan las dos filas, el turno ya está cancelado
    assert (await _procesar(proc, f1)).tipo == "enviada" and (await _procesar(proc, f2)).tipo == "enviada"
    assert g.creados == 0 and g.eventos == {} and "POST" not in g.metodos()


async def test_si_el_turno_se_cancela_mientras_se_crea_el_evento_se_vuelve_a_aplicar_y_no_queda_huerfano():
    f, m, t, g, proc = _escenario()

    async def cancelan_mientras_tanto():
        t["estado"] = "cancelled"

    g.tras_crear = cancelan_mientras_tanto
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert g.creados == 1 and g.eventos == {} and t["evento_id"] is None
    assert m.guardados == [
        (str(TENANT), f["id"], id_evento_de_turno(t["booking_id"]), None),
        (str(TENANT), f["id"], None, id_evento_de_turno(t["booking_id"])),
    ]


async def test_un_turno_que_no_deja_de_cambiar_reintenta_en_la_pasada_siguiente():
    f, m, t, g, proc = _escenario()
    contador = {"n": 0}

    def mueve(mundo):
        contador["n"] += 1
        t["inicio"] = t["inicio"].replace(minute=contador["n"])

    m.cambios_al_leer = [mueve] * 10
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "turno_cambiante")
    assert g.creados == 1  # sigue sin duplicarse


# --- Dos negocios ---------------------------------------------------------------------------------------------------


async def test_dos_negocios_usan_cada_uno_su_contexto_y_su_calendario():
    otro = uuid.uuid4()
    m = Mundo()
    fa, fb = _fila(), _fila(tenant=otro)
    ta, tb = m.con_turno(fa), m.con_turno(fb)
    m.con_calendario(ta, token="refresh-a")
    m.con_calendario(tb, token="refresh-b")
    g = GoogleSimulado(m)
    proc = _procesador(m, g)
    await asyncio.gather(_procesar(proc, fa), _procesar(proc, fb))
    assert {c[0] for c in m.guardados} == {str(TENANT), str(otro)}
    assert {c[1]: c[0] for c in m.guardados} == {fa["id"]: str(TENANT), fb["id"]: str(otro)}
    assert ta["evento_id"] == id_evento_de_turno(ta["booking_id"])
    assert tb["evento_id"] == id_evento_de_turno(tb["booking_id"])
    assert _cierre(m, fa)[3] == str(TENANT) and _cierre(m, fb)[3] == str(otro)
    assert g.pedidos_de_token == 2  # un token por integración: no se comparte entre negocios


# --- Llamadas externas fuera de transacción y sin datos de la persona ----------------------------------------------


async def test_ninguna_llamada_a_google_ocurre_dentro_de_una_transaccion():
    f, m, t, g, proc = _escenario(evento_id="evento-viejo")
    g.eventos["evento-viejo"] = {}
    await _procesar(proc, f)
    assert g.pedidos and m.http_con_tx and set(m.http_con_tx) == {0}


async def test_los_logs_no_llevan_el_nombre_ni_el_texto_del_evento(caplog):
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    g.errores = [500]
    f2, _, _, _, proc2 = _escenario()
    with caplog.at_level(logging.DEBUG):
        await _procesar(proc, f)
        await _procesar(proc2, f2)
    texto = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "Ana" not in texto and "Perez" not in texto and "Corte de pelo" not in texto
    assert "valor-de-prueba-del-cliente" not in texto and "acceso-de-prueba" not in texto


async def test_una_fila_de_calendar_no_necesita_el_bot_de_telegram():
    f, m, t, g, proc = _escenario()
    m.integraciones.clear()
    assert (await _procesar(proc, f)).tipo == "enviada"


# --- Carrera con otro proceso que guarda un evento propio (bot o dashboard) -----------------------------------------


async def test_si_otro_proceso_guarda_un_evento_mientras_se_crea_el_propio_se_retira_el_sobrante_y_se_converge():
    f, m, t, g, proc = _escenario()
    propio = id_evento_de_turno(t["booking_id"])

    async def el_bot_mueve_el_turno_y_crea_su_evento():
        g.eventos["evento-del-bot"] = {}
        t["evento_id"] = "evento-del-bot"

    g.tras_crear = el_bot_mueve_el_turno_y_crea_su_evento
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada"
    assert list(g.eventos) == ["evento-del-bot"]  # el creado acá se retiró: un solo evento
    assert propio not in g.eventos and t["evento_id"] == "evento-del-bot"
    assert g.metodos() == ["POST", "DELETE", "PUT"]  # crea, retira el sobrante y deja al día el que quedó guardado
    assert m.guardados == [(str(TENANT), f["id"], propio, None)]  # el intento de guardar no pisó al otro
    assert m.fallos_calendario == []


async def test_si_no_se_puede_retirar_el_sobrante_queda_visible_con_su_id():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    propio = id_evento_de_turno(t["booking_id"])

    async def el_bot_guarda_el_suyo():
        t["evento_id"] = "evento-del-bot"
        g.errores = [503]  # el DELETE del sobrante falla

    g.tras_crear = el_bot_guarda_el_suyo
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "http_503")
    assert m.fallos_calendario == [(str(TENANT), f["id"], "http_503", propio)]


OTRA_PERSONA = uuid.UUID(int=4242)


async def test_si_el_turno_cambia_de_persona_mientras_se_crea_no_queda_el_evento_en_el_calendario_anterior():
    f, m, t, g, proc = _escenario()
    propio = id_evento_de_turno(t["booking_id"])

    async def lo_pasan_a_otra_persona():
        t["profesional_id"] = OTRA_PERSONA  # sin id guardado: el traspaso lo dejó vacío

    g.tras_crear = lo_pasan_a_otra_persona
    await _procesar(proc, f)
    assert propio not in g.eventos and g.eventos == {}
    assert t["evento_id"] is None and "DELETE" in g.metodos()
    assert m.sobrantes == []


async def test_si_no_se_puede_borrar_del_calendario_anterior_queda_anotado_a_nombre_de_esa_persona():
    f, m, t, g, proc = _escenario()
    anterior = t["profesional_id"]
    propio = id_evento_de_turno(t["booking_id"])

    async def lo_pasan_y_google_falla():
        t["profesional_id"] = OTRA_PERSONA
        g.errores = [503]

    g.tras_crear = lo_pasan_y_google_falla
    await _procesar(proc, f)
    assert [s[2] for s in m.sobrantes] == [propio]
    assert m.calendarios_de_sobrantes == [anterior]
    assert t["evento_id"] is None


async def test_con_el_reclamo_perdido_y_otra_persona_el_evento_se_borra_del_calendario_donde_se_creo():
    f, m, t, g, proc = _escenario(intentos=1)
    propio = id_evento_de_turno(t["booking_id"])

    async def lo_pasan_y_otra_instancia_reclama():
        t["profesional_id"] = OTRA_PERSONA
        m.reclamo_de_fila[f["id"]] = 2

    m.antes_de_guardar.append(lo_pasan_y_otra_instancia_reclama)
    await _procesar(proc, f)
    assert propio not in g.eventos and m.sobrantes == []


async def test_si_otra_instancia_guarda_el_mismo_id_determinístico_no_se_retira_nada():
    f, m, t, g, proc = _escenario()
    propio = id_evento_de_turno(t["booking_id"])

    async def la_otra_instancia_guarda_el_mismo():
        t["evento_id"] = propio

    g.tras_crear = la_otra_instancia_guarda_el_mismo
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert "DELETE" not in g.metodos() and list(g.eventos) == [propio]


async def test_si_el_turno_se_relee_vacio_despues_de_aplicar_no_se_toca_mas_google():
    f, m, t, g, proc = _escenario(evento_id="evento-guardado")
    g.eventos["evento-guardado"] = {}
    m.cambios_al_estado.append(lambda mundo: mundo.filas_cerradas.add(f["id"]))  # tras comprobar el reclamo
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("cerrada", "turno_inexistente")
    assert list(g.eventos) == ["evento-guardado"] and "DELETE" not in g.metodos()
    assert m.cierres == [] and m.sobrantes == []


# --- Datos de la persona: anonimización con la creación en curso o con la fila pendiente ----------------------------


def _guardar_y_cerrar_entre_las_dos_consultas(m, f, t, evento):
    """Otra pasada guarda `evento` antes de que esta guarde el suyo, y cierra la fila justo después de que esta comprobó
    su reclamo: la relectura del turno ya no devuelve nada."""

    async def otra_pasada_guarda():
        t["evento_id"] = evento
        m.cambios_al_estado.append(lambda mundo: mundo.filas_cerradas.add(f["id"]))

    m.antes_de_guardar.append(otra_pasada_guarda)


async def test_si_la_fila_se_cierra_antes_de_releer_el_turno_no_se_retira_el_evento_valido():
    f, m, t, g, proc = _escenario()
    propio = id_evento_de_turno(t["booking_id"])
    _guardar_y_cerrar_entre_las_dos_consultas(m, f, t, propio)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada"
    assert list(g.eventos) == [propio] and t["evento_id"] == propio
    assert "DELETE" not in g.metodos() and m.sobrantes == []


async def test_si_la_fila_se_cierra_antes_de_releer_el_turno_con_otro_id_guardado_se_retira_el_sobrante():
    f, m, t, g, proc = _escenario()
    g.eventos["evento-del-bot"] = {}
    _guardar_y_cerrar_entre_las_dos_consultas(m, f, t, "evento-del-bot")
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada"
    assert list(g.eventos) == ["evento-del-bot"] and t["evento_id"] == "evento-del-bot"
    assert m.sobrantes == []


async def test_si_la_persona_borra_sus_datos_mientras_se_crea_el_evento_se_reescribe_anonimizado():
    f, m, t, g, proc = _escenario()

    async def borra_sus_datos():
        t.update(cliente=None, cliente_anonimizado=True)

    g.tras_crear = borra_sus_datos
    assert (await _procesar(proc, f)).tipo == "enviada"
    (cuerpo,) = g.eventos.values()
    assert "Ana" not in str(cuerpo) and "anonimizado" in cuerpo["summary"]
    assert g.metodos() == ["POST", "PUT"]  # la segunda pasada reescribe el evento ya creado


async def test_si_se_perdio_el_id_y_la_persona_borra_sus_datos_el_reintento_reescribe_el_evento_anonimizado():
    f, m, t, g, proc = _escenario()
    m.falla_guardar_evento = RuntimeError("base caída")
    assert (await _procesar(proc, f)).tipo == "reprogramada"
    (antes,) = g.eventos.values()
    assert "Ana" in antes["summary"]  # el evento existe en Google con su nombre y la base no sabe su id
    m.falla_guardar_evento = None
    t.update(cliente=None, cliente_anonimizado=True)
    assert (await _procesar(proc, f)).tipo == "enviada"
    (despues,) = g.eventos.values()
    assert "Ana" not in str(despues) and "anonimizado" in despues["summary"]


async def test_si_la_persona_borra_sus_datos_con_la_fila_pendiente_el_evento_nace_anonimizado():
    f, m, t, g, proc = _escenario(cliente=None, cliente_anonimizado=True)
    await _procesar(proc, f)
    (cuerpo,) = g.eventos.values()
    assert "Ana" not in str(cuerpo)


async def test_si_el_turno_desaparece_la_fila_se_descarta_sin_cerrarse_como_sincronizada():
    f, m, t, g, proc = _escenario()
    m.turnos.clear()
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("descartada", "turno_inexistente") and g.pedidos == []


async def test_un_turno_terminado_con_evento_de_una_persona_que_borro_sus_datos_reescribe_el_evento_anonimizado():
    f, m, t, g, proc = _escenario(estado="completed", evento_id="evento-viejo", cliente=None, cliente_anonimizado=True)
    g.eventos["evento-viejo"] = {"summary": "Corte de pelo — Ana Perez"}
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert g.metodos() == ["PUT"] and "Ana" not in str(g.eventos["evento-viejo"])
    assert "anonimizado" in g.eventos["evento-viejo"]["summary"]


async def test_un_turno_terminado_de_una_persona_que_no_borro_sus_datos_no_se_toca():
    f, m, t, g, proc = _escenario(estado="completed", evento_id="evento-viejo")
    assert (await _procesar(proc, f)).tipo == "enviada" and g.pedidos == []


async def test_un_turno_terminado_anonimizado_cuyo_evento_ya_no_existe_no_crea_uno_nuevo():
    f, m, t, g, proc = _escenario(estado="completed", evento_id="evento-viejo", cliente=None, cliente_anonimizado=True)
    assert (await _procesar(proc, f)).tipo == "enviada"  # Google responde 404 al PUT
    assert g.metodos() == ["PUT"] and g.eventos == {} and t["evento_id"] is None


# --- Un evento con un nombre que ya no debe estar: turno cancelado O ficha anonimizada, en cualquier estado ----------
# La regla la decide la base (`a_limpiar`); acá se prueba que el enviador la usa igual en cada salida de una fila.

CASOS_A_LIMPIAR = [
    pytest.param({"estado": "cancelled"}, id="cancelado"),
    pytest.param({"estado": "confirmed", "cliente": None, "cliente_anonimizado": True}, id="confirmado-anonimizado"),
    pytest.param({"estado": "completed", "cliente": None, "cliente_anonimizado": True}, id="terminado-anonimizado"),
]


def _escenario_a_limpiar(turno, **opciones):
    f, m, t, g, proc = _escenario(evento_id="evento-viejo", **turno, **opciones)
    g.eventos["evento-viejo"] = {"summary": "Corte de pelo — Ana Perez"}
    return f, m, t, g, proc


@pytest.mark.parametrize("turno", CASOS_A_LIMPIAR)
@pytest.mark.parametrize(
    ("falla", "motivo"),
    [("token", "token_vencido"), ("cinco_xx", "http_503"), ("permanente", "http_400"), ("red", "error_red")],
)
async def test_si_google_falla_en_el_ultimo_reclamo_queda_visible_el_evento_con_el_nombre(turno, falla, motivo):
    f, m, t, g, proc = _escenario_a_limpiar(turno, intentos=MAX_INTENTOS)
    if falla == "token":
        g.token_valido = False
    elif falla == "red":
        g.error_de_red = httpx.ReadTimeout("tardó")
    else:
        g.errores = [503 if falla == "cinco_xx" else 400]
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", motivo)
    assert m.fallos_calendario == [(str(TENANT), f["id"], motivo, "evento-viejo")]
    assert _cierre(m, f)[:2] == ("failed", motivo)


@pytest.mark.parametrize("turno", CASOS_A_LIMPIAR)
async def test_si_google_falla_en_un_reclamo_intermedio_solo_se_reintenta(turno):
    f, m, t, g, proc = _escenario_a_limpiar(turno, intentos=2)
    g.errores = [503]
    salida = await _procesar(proc, f)
    assert salida.tipo == "reprogramada" and m.fallos_calendario == [] and _cierre(m, f)[0] == "pending"


@pytest.mark.parametrize("turno", CASOS_A_LIMPIAR)
async def test_con_el_calendar_desconectado_el_evento_con_el_nombre_queda_visible_y_la_fila_no_se_cierra_sent(turno):
    f, m, t, g, proc = _escenario_a_limpiar(turno, conectado=False)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "sin_integracion")
    assert m.fallos_calendario == [(str(TENANT), f["id"], "sin_integracion", "evento-viejo")]
    assert g.pedidos == []


@pytest.mark.parametrize("turno", CASOS_A_LIMPIAR)
async def test_si_falla_buscar_la_integracion_en_el_ultimo_reclamo_queda_visible_el_evento_con_el_nombre(turno):
    f, m, t, g, proc = _escenario_a_limpiar(turno, intentos=MAX_INTENTOS)
    m.falla_find_integration = RuntimeError("base caída")
    assert (await _procesar(proc, f)).tipo == "fallo"
    assert m.fallos_calendario == [(str(TENANT), f["id"], "error_inesperado", "evento-viejo")]


@pytest.mark.parametrize("turno", CASOS_A_LIMPIAR)
async def test_si_la_fila_se_corta_por_plazo_en_el_ultimo_reclamo_la_base_infiere_el_evento_con_el_nombre(turno):
    f, m, t, g, proc = _escenario_a_limpiar(turno, intentos=MAX_INTENTOS)
    assert await proc.cerrar_agotada(f) is True
    assert m.fallos_calendario == [(str(TENANT), f["id"], "plazo_agotado", None)] and m.inferidos == [True]


@pytest.mark.parametrize("turno", CASOS_A_LIMPIAR)
async def test_si_se_pudo_hablar_con_google_el_evento_queda_limpio_y_sin_registro(turno):
    f, m, t, g, proc = _escenario_a_limpiar(turno)
    assert (await _procesar(proc, f)).tipo == "enviada" and m.fallos_calendario == []
    if turno["estado"] == "cancelled":
        assert g.eventos == {}
    else:
        assert "Ana" not in str(g.eventos["evento-viejo"]) and "anonimizado" in g.eventos["evento-viejo"]["summary"]


async def test_una_ficha_anonimizada_sin_evento_guardado_que_pudo_crearse_deja_el_id_determinístico():
    turno = {"estado": "confirmed", "cliente": None, "cliente_anonimizado": True}
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS, **turno)
    g.error_de_red = httpx.ReadTimeout("tardó")
    await _procesar(proc, f)
    assert m.fallos_calendario == [(str(TENANT), f["id"], "error_red", id_evento_de_turno(t["booking_id"]))]


async def test_un_turno_vigente_de_una_ficha_vigente_no_deja_limpieza_ni_con_el_calendar_desconectado():
    f, m, t, g, proc = _escenario(conectado=False, evento_id="evento-viejo", intentos=MAX_INTENTOS)
    assert (await _procesar(proc, f)).tipo == "enviada" and m.fallos_calendario == []
    f2, m2, t2, g2, proc2 = _escenario(evento_id="evento-viejo", intentos=MAX_INTENTOS)
    g2.token_valido = False
    await _procesar(proc2, f2)
    assert m2.fallos_calendario == [(str(TENANT), f2["id"], "token_vencido", None)]  # el evento está al día y guardado


async def test_si_la_ficha_se_anonimiza_mientras_la_fila_espera_su_reintento_el_evento_se_reescribe_anonimizado():
    f, m, t, g, proc = _escenario(evento_id="evento-viejo", intentos=1)
    g.eventos["evento-viejo"] = {"summary": "Corte de pelo — Ana Perez"}
    g.errores = [503]
    assert (await _procesar(proc, f)).tipo == "reprogramada"
    t.update(cliente=None, cliente_anonimizado=True)  # la persona borra sus datos mientras la fila espera
    f["attempts"] = 2
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert "Ana" not in str(g.eventos["evento-viejo"])


# --- Leer el token de Google: error transitorio de la base vs integración inexistente -----------------------------


def _sin_lectura_de_token(m, error):
    """La base falla (o niega) al leer el secret de la integración, aunque `buscar` la encontró."""
    m.refresh_tokens.clear()
    m.falla_lectura_token = error


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.ConnectionDoesNotExistError("conexión cortada"),
        asyncpg.CannotConnectNowError("la base arranca"),
        asyncpg.QueryCanceledError("tiempo agotado"),
        asyncpg.DeadlockDetectedError("deadlock"),
    ],
)
async def test_un_error_transitorio_de_la_base_al_leer_el_token_reprograma_la_fila_y_no_la_cierra_como_enviada(error):
    f, m, t, g, proc = _escenario()
    _sin_lectura_de_token(m, error)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "error_base")
    assert _cierre(m, f) == ("pending", "error_base", 30, str(TENANT))
    assert m.fallos_calendario == [] and g.pedidos == [] and g.pedidos_de_token == 0


async def test_agotados_los_reintentos_un_error_transitorio_de_la_base_deja_la_fila_failed_y_visible():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    _sin_lectura_de_token(m, asyncpg.ConnectionDoesNotExistError("conexión cortada"))
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "error_base")
    assert _cierre(m, f)[:2] == ("failed", "error_base")
    assert m.fallos_calendario == [(str(TENANT), f["id"], "error_base", None)]


async def test_un_error_transitorio_de_la_base_en_un_turno_cancelado_con_evento_deja_el_evento_visible_al_agotarse():
    f, m, t, g, proc = _escenario(estado="cancelled", evento_id="evento-viejo", intentos=MAX_INTENTOS)
    _sin_lectura_de_token(m, asyncpg.ConnectionDoesNotExistError("conexión cortada"))
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "error_base")
    assert m.fallos_calendario == [(str(TENANT), f["id"], "error_base", "evento-viejo")]


async def test_si_la_base_se_recupera_en_el_reintento_la_fila_termina_bien():
    f, m, t, g, proc = _escenario()
    _sin_lectura_de_token(m, asyncpg.ConnectionDoesNotExistError("conexión cortada"))
    assert (await _procesar(proc, f)).tipo == "reprogramada"
    m.falla_lectura_token = None
    m.con_calendario(t)
    reintento = _fila(2)
    m.turno_de_fila[reintento["id"]] = t["booking_id"]
    m.poner(reintento, m.destinos[f["id"]])
    assert (await _procesar(proc, reintento)).tipo == "enviada"
    assert t["evento_id"] == id_evento_de_turno(t["booking_id"])


async def test_una_integracion_inexistente_al_leer_el_token_cierra_la_fila_sin_error_ni_alerta(caplog):
    f, m, t, g, proc = _escenario()
    _sin_lectura_de_token(m, asyncpg.InsufficientPrivilegeError("integración inexistente o de otro tenant"))
    with caplog.at_level(logging.WARNING):
        salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("enviada", None)
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))
    assert m.fallos_calendario == [] and g.pedidos == [] and "calendario_fallido" not in caplog.text


async def test_el_motivo_del_error_de_la_base_queda_en_el_log_sin_datos_de_la_persona(caplog):
    f, m, t, g, proc = _escenario()
    _sin_lectura_de_token(m, asyncpg.ConnectionDoesNotExistError("conexión cortada"))
    with caplog.at_level(logging.WARNING):
        await _procesar(proc, f)
    (registro,) = [r for r in caplog.records if r.getMessage() == "calendario_fallido"]
    assert registro.motivo == "error_base" and "Perez" not in caplog.text


# --- El profesional desconecta justo mientras se sincroniza el turno -----------------------------------------------


def _desconectado_en_el_medio(m, t):
    """La integración existía al buscarla y ya no tiene credenciales cuando hay que pedirle el token a Google."""
    m.integraciones[str(TENANT)] = None
    m.refresh_tokens.pop(next(iter(m.refresh_tokens), None), None)


async def test_si_desconectan_justo_despues_de_crear_el_evento_y_otro_cambio_el_id_el_sobrante_queda_registrado():
    f, m, t, g, proc = _escenario(intentos=MAX_INTENTOS)
    propio = id_evento_de_turno(t["booking_id"])

    async def el_bot_guarda_el_suyo_y_el_profesional_desconecta():
        t["evento_id"] = "evento-del-bot"
        m.calendario_conectado.clear()  # el retiro del sobrante ya no encuentra la conexión

    g.tras_crear = el_bot_guarda_el_suyo_y_el_profesional_desconecta
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "sin_integracion")
    assert m.fallos_calendario == [(str(TENANT), f["id"], "sin_integracion", propio)]
    assert g.metodos() == ["POST"] and propio in g.eventos  # no se pudo borrar: queda a la vista, no se pierde


async def test_si_desconectan_mientras_se_borra_el_evento_de_un_turno_cancelado_sin_id_el_sobrante_queda_registrado():
    f, m, t, g, proc = _escenario(estado="cancelled")
    _desconectado_en_el_medio(m, t)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "sin_integracion")
    assert m.fallos_calendario == [(str(TENANT), f["id"], "sin_integracion", id_evento_de_turno(t["booking_id"]))]


async def test_si_el_profesional_nunca_conecto_calendar_no_queda_nada_registrado():
    f, m, t, g, proc = _escenario(conectado=False)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and m.fallos_calendario == [] and g.pedidos == []


async def test_un_turno_confirmado_con_evento_guardado_y_la_conexion_eliminada_no_registra_sobrante():
    f, m, t, g, proc = _escenario(evento_id="evento-viejo")
    _desconectado_en_el_medio(m, t)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and m.fallos_calendario == []


@pytest.mark.parametrize("estado", [404, 410])
async def test_al_cancelar_un_turno_sin_id_un_404_o_410_del_id_determinístico_es_limpio(estado):
    f, m, t, g, proc = _escenario(estado="cancelled")
    g.errores = [estado]
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and m.fallos_calendario == []


async def test_al_cancelar_un_turno_sin_id_un_403_queda_reintentable_sin_cerrarse():
    f, m, t, g, proc = _escenario(estado="cancelled")
    g.errores = [403]
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "http_403")
    assert m.fallos_calendario == [] and _cierre(m, f)[0] == "pending"


async def test_al_cancelar_un_turno_sin_id_un_5xx_queda_reintentable_sin_cerrarse():
    f, m, t, g, proc = _escenario(estado="cancelled")
    g.errores = [503]
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("reprogramada", "http_503")
    assert m.fallos_calendario == [] and _cierre(m, f)[0] == "pending"


# --- El token del reclamo: solo escribe quien todavía tiene la fila -----------------------------------------------


async def test_guardar_el_evento_y_registrar_el_fallo_pasan_el_reclamo_de_la_fila():
    f, m, t, g, proc = _escenario(intentos=3)
    await _procesar(proc, f)
    assert m.reclamos_calendario == [3] and t["evento_id"] is not None
    ultima, m2, _, g2, proc2 = _escenario(estado="cancelled", intentos=MAX_INTENTOS)
    g2.errores = [500]
    await _procesar(proc2, ultima)
    assert m2.reclamos_calendario == [MAX_INTENTOS] and len(m2.fallos_calendario) == 1


async def test_una_instancia_con_el_arriendo_vencido_no_guarda_el_id_del_evento():
    f, m, t, g, proc = _escenario(intentos=1)
    m.reclamo_de_fila[f["id"]] = 2  # otra instancia reclamó la fila mientras esta hablaba con Google
    salida = await _procesar(proc, f)
    assert m.guardados == [] and t["evento_id"] is None  # la base no escribió: el turno no cambió por esta instancia
    assert salida.tipo == "cerrada" and m.cierres == []  # la fila no se da por sincronizada ni se cierra: es de otra
    # el evento es el del id determinístico (puede ser el de la nueva dueña): no se borra; se lo deja como está el turno
    assert "DELETE" not in g.metodos()
    assert list(g.eventos) == [id_evento_de_turno(t["booking_id"])]
    assert m.fallos_calendario == [] and m.entregas == {}


async def test_la_nueva_duena_de_la_fila_sincroniza_despues_y_queda_con_su_evento():
    f, m, t, g, proc = _escenario(intentos=1)
    m.reclamo_de_fila[f["id"]] = 2
    await _procesar(proc, f)  # la instancia vencida crea el evento y no puede guardarlo
    nueva = {**dict(f), "attempts": 2}
    salida = await _procesar(proc, nueva)
    assert salida.tipo == "enviada"
    assert t["evento_id"] == id_evento_de_turno(t["booking_id"])
    assert list(g.eventos) == [t["evento_id"]] and "DELETE" not in g.metodos()


async def test_si_la_nueva_duena_ya_cerro_la_fila_la_vencida_no_borra_su_evento():
    f, m, t, g, proc = _escenario(intentos=1)
    m.reclamo_de_fila[f["id"]] = 2
    nueva = {**dict(f), "attempts": 2}

    async def la_nueva_duena_sincroniza_y_cierra():
        assert (await _procesar(proc, nueva)).tipo == "enviada"

    m.antes_de_guardar.append(la_nueva_duena_sincroniza_y_cierra)  # entre el POST de la vencida y su guardado
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada"
    assert f["id"] in m.filas_cerradas
    assert "DELETE" not in g.metodos()
    esperado = id_evento_de_turno(t["booking_id"])
    assert list(g.eventos) == [esperado] and t["evento_id"] == esperado


async def test_si_no_se_puede_comprobar_el_reclamo_la_instancia_no_toca_google():
    f, m, t, g, proc = _escenario(intentos=1)
    m.reclamo_de_fila[f["id"]] = 2
    m.falla_reclamo_vigente = RuntimeError("base caída")
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and "DELETE" not in g.metodos() and m.cierres == []


async def test_con_el_reclamo_perdido_y_el_turno_ya_cancelado_se_retira_el_evento_que_creo_esta_pasada():
    f, m, t, g, proc = _escenario(intentos=1)

    async def cancelan_y_otra_instancia_reclama():
        t["estado"] = "cancelled"  # la nueva dueña ya lo borró; el POST atrasado de esta pasada lo volvió a crear
        m.reclamo_de_fila[f["id"]] = 2

    m.antes_de_guardar.append(cancelan_y_otra_instancia_reclama)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == [] and m.fallos_calendario == []
    assert g.metodos() == ["POST", "DELETE"] and g.eventos == {}  # sin huérfano con el nombre de la persona


async def test_con_el_turno_cancelado_y_la_fila_cerrada_por_la_nueva_duena_se_retira_el_evento_que_creo_la_vencida():
    f, m, t, g, proc = _escenario(intentos=1)

    async def cancelan_y_la_nueva_duena_cierra_sin_nada_que_borrar():
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2
        m.filas_cerradas.add(f["id"])  # la nueva dueña no encontró evento y cerró la fila sent

    m.antes_de_guardar.append(cancelan_y_la_nueva_duena_cierra_sin_nada_que_borrar)  # tras leer el turno confirmado
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == [] and m.fallos_calendario == []
    assert g.metodos() == ["POST", "DELETE"] and g.eventos == {}  # sin huérfano con el nombre de la persona


async def test_con_la_ficha_anonimizada_y_la_fila_cerrada_el_post_atrasado_no_repone_el_nombre():
    f, m, t, g, proc = _escenario(intentos=1)
    det = id_evento_de_turno(t["booking_id"])

    def la_nueva_duena_ya_sincronizo_el_turno_anonimizado(mundo):
        t["cliente_anonimizado"] = True
        g.eventos[det] = {"summary": "Corte de pelo"}  # lo dejó la nueva dueña, sin el nombre
        m.reclamo_de_fila[f["id"]] = 2
        m.filas_cerradas.add(f["id"])

    m.cambios_al_leer = [la_nueva_duena_ya_sincronizo_el_turno_anonimizado]  # tras la lectura (vieja) de la vencida
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == [] and "DELETE" not in g.metodos()
    assert g.metodos()[-1] == "PUT"  # el POST da 409, el PUT repone el cuerpo viejo y luego se reescribe el vigente
    assert "Ana Perez" not in json.dumps(g.eventos[det], ensure_ascii=False)  # el texto final no lleva el nombre


async def test_con_el_turno_movido_y_la_fila_cerrada_la_vencida_deja_el_horario_vigente():
    f, m, t, g, proc = _escenario(intentos=1)
    det = id_evento_de_turno(t["booking_id"])
    nuevo_inicio = t["inicio"] + timedelta(hours=2)

    def la_nueva_duena_ya_movio_el_turno(mundo):
        t["inicio"], t["fin"] = nuevo_inicio, t["fin"] + timedelta(hours=2)
        g.eventos[det] = {"summary": "movido por la nueva dueña"}
        m.reclamo_de_fila[f["id"]] = 2
        m.filas_cerradas.add(f["id"])

    m.cambios_al_leer = [la_nueva_duena_ya_movio_el_turno]
    await _procesar(proc, f)
    referencia = _escenario(inicio=nuevo_inicio, fin=t["fin"])
    await _procesar(referencia[4], referencia[0])
    esperado = referencia[3].eventos[id_evento_de_turno(referencia[2]["booking_id"])]
    assert g.eventos[det]["start"] == esperado["start"] and g.eventos[det]["end"] == esperado["end"]


async def test_el_put_de_la_vencida_sobre_el_mismo_id_no_hace_reaparecer_un_turno_cancelado():
    f, m, t, g, proc = _escenario(intentos=1, evento_id="evento-guardado")
    g.eventos["evento-guardado"] = {"summary": "Corte de pelo — Ana Perez"}

    def cancelan_y_otra_instancia_reclama(mundo):
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2

    m.cambios_al_leer = [cancelan_y_otra_instancia_reclama]
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == []
    assert g.eventos == {} and g.metodos()[-1] == "DELETE"  # tras el PUT atrasado se lo vuelve a borrar


async def test_si_falla_el_guardado_y_el_reclamo_se_perdio_se_reconcilia_el_evento_que_se_creo():
    f, m, t, g, proc = _escenario(intentos=1)

    async def cancelan_y_otra_instancia_reclama():
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2
        m.falla_guardar_evento = RuntimeError("base caída")  # el guardado de la vencida falla

    m.antes_de_guardar.append(cancelan_y_otra_instancia_reclama)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == [] and m.fallos_calendario == []
    assert g.eventos == {}  # el evento creado no queda con el nombre de la persona


async def test_si_no_se_puede_reconciliar_el_evento_queda_registrado_para_la_limpieza_diaria():
    f, m, t, g, proc = _escenario(intentos=1)
    g.errores = [None, 503]  # el POST sale; el DELETE de la reconciliación falla

    async def cancelan_y_otra_instancia_reclama():
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2

    m.antes_de_guardar.append(cancelan_y_otra_instancia_reclama)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == []
    assert m.sobrantes == [(str(TENANT), f["id"], id_evento_de_turno(t["booking_id"]), "reclamo_perdido")]


async def test_si_se_desconecta_calendar_durante_la_reconciliacion_el_evento_queda_registrado():
    f, m, t, g, proc = _escenario(intentos=1)

    async def cancelan_otra_instancia_reclama_y_desconectan():
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2
        m.calendario_conectado.clear()  # la reconciliación ya no encuentra la conexión

    m.antes_de_guardar.append(cancelan_otra_instancia_reclama_y_desconectan)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == []
    assert m.sobrantes == [(str(TENANT), f["id"], id_evento_de_turno(t["booking_id"]), "reclamo_perdido")]


async def test_si_no_se_puede_comprobar_el_reclamo_con_la_fila_cerrada_el_evento_creado_queda_registrado():
    f, m, t, g, proc = _escenario(intentos=1)

    async def cancelan_la_nueva_duena_cierra_y_la_base_deja_de_responder():
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2
        m.filas_cerradas.add(f["id"])
        m.falla_reclamo_vigente = RuntimeError("base caída")

    m.antes_de_guardar.append(cancelan_la_nueva_duena_cierra_y_la_base_deja_de_responder)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and "DELETE" not in g.metodos()
    assert m.sobrantes == [(str(TENANT), f["id"], id_evento_de_turno(t["booking_id"]), "reclamo_perdido")]


async def test_con_el_turno_confirmado_y_otro_id_ya_guardado_se_retira_el_evento_duplicado_que_creo_la_vencida():
    f, m, t, g, proc = _escenario(intentos=1)
    g.eventos["id-de-la-nueva-duena"] = {"summary": "Corte de pelo"}

    async def la_nueva_duena_guardo_otro_id():
        t["evento_id"] = "id-de-la-nueva-duena"
        m.reclamo_de_fila[f["id"]] = 2

    m.antes_de_guardar.append(la_nueva_duena_guardo_otro_id)
    await _procesar(proc, f)
    assert id_evento_de_turno(t["booking_id"]) not in g.eventos and "id-de-la-nueva-duena" in g.eventos


async def test_si_el_turno_se_cancela_mientras_se_reconcilia_se_vuelve_a_reconciliar():
    f, m, t, g, proc = _escenario(intentos=1)

    async def otra_instancia_reclama():
        m.reclamo_de_fila[f["id"]] = 2

    def cancelan(mundo):
        t["estado"] = "cancelled"  # el bot cancela mientras la vencida reescribe el evento: no encola nada

    m.antes_de_guardar.append(otra_instancia_reclama)
    m.cambios_al_estado = [cancelan]
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and g.eventos == {} and m.sobrantes == []


async def test_si_el_turno_no_deja_de_cambiar_durante_la_reconciliacion_el_evento_queda_registrado():
    f, m, t, g, proc = _escenario(intentos=1)

    async def otra_instancia_reclama():
        m.reclamo_de_fila[f["id"]] = 2

    def mueve(mundo):
        t["inicio"] = t["inicio"] + timedelta(minutes=1)

    m.antes_de_guardar.append(otra_instancia_reclama)
    m.cambios_al_estado = [mueve] * 10
    await _procesar(proc, f)
    assert len(m.sobrantes) == 1


async def test_si_falla_el_guardado_y_tampoco_se_puede_comprobar_el_reclamo_con_la_fila_cerrada_se_registra_el_evento():
    f, m, t, g, proc = _escenario(intentos=1)

    async def la_nueva_duena_cierra_y_la_base_deja_de_responder():
        m.reclamo_de_fila[f["id"]] = 2
        m.filas_cerradas.add(f["id"])
        m.falla_guardar_evento = RuntimeError("base caída")
        m.falla_reclamo_vigente = RuntimeError("base caída")

    m.antes_de_guardar.append(la_nueva_duena_cierra_y_la_base_deja_de_responder)
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == [] and m.fallos_calendario == []
    assert m.sobrantes == [(str(TENANT), f["id"], id_evento_de_turno(t["booking_id"]), "reclamo_perdido")]


async def test_si_la_base_rechaza_el_registro_del_sobrante_queda_un_error_en_el_log(caplog):
    f, m, t, g, proc = _escenario(intentos=1)
    m.sobrante_rechazado = True

    async def cancelan_otra_instancia_reclama_y_desconectan():
        t["estado"] = "cancelled"
        m.reclamo_de_fila[f["id"]] = 2
        m.calendario_conectado.clear()

    m.antes_de_guardar.append(cancelan_otra_instancia_reclama_y_desconectan)
    with caplog.at_level(logging.ERROR, logger="enviador_app.calendario"):
        await _procesar(proc, f)
    assert m.sobrantes == []
    assert [r.getMessage() for r in caplog.records] == ["sobrante_sin_registrar"]


async def test_si_el_evento_guardado_ya_no_existe_en_google_el_evento_nuevo_sin_guardar_queda_registrado():
    f, m, t, g, proc = _escenario(intentos=1, evento_id="evento-borrado-a-mano")

    async def otra_instancia_reclama():
        m.reclamo_de_fila[f["id"]] = 2

    m.antes_de_guardar.append(otra_instancia_reclama)
    await _procesar(proc, f)
    creados = [i for i in g.eventos if i != "evento-borrado-a-mano"]
    registrados = [s[2] for s in m.sobrantes]
    assert creados and set(creados) <= set(registrados)  # los eventos nuevos que nadie guarda quedan para la limpieza


async def test_una_instancia_vencida_con_un_fallo_transitorio_no_reprograma_la_fila_de_otra():
    f, m, t, g, proc = _escenario(intentos=1)
    g.errores = [503]
    m.reclamo_de_fila[f["id"]] = 2
    salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and m.cierres == [] and m.fallos_calendario == []


@pytest.mark.parametrize("se_corta", [False, True])
async def test_si_al_reescribir_el_evento_el_turno_pasa_a_otra_persona_no_queda_en_la_anterior(se_corta):
    f, m, t, g, proc = _escenario(evento_id="evento-viejo")
    g.eventos["evento-viejo"] = {}

    async def lo_pasan_a_otra_persona():
        g.tras_reescribir = None
        t["profesional_id"], t["evento_id"] = OTRA_PERSONA, None
        if se_corta:  # Google lo escribió y la respuesta se perdió
            raise httpx.ReadTimeout("tardó")

    g.tras_reescribir = lo_pasan_a_otra_persona
    await _procesar(proc, f)
    assert "evento-viejo" not in g.eventos and "DELETE" in g.metodos()
    assert m.sobrantes == []


async def test_si_la_persona_nueva_ya_guardo_el_mismo_id_se_retira_el_de_la_anterior():
    f, m, t, g, proc = _escenario()
    propio = id_evento_de_turno(t["booking_id"])

    async def lo_pasan_y_sincronizan():
        t["profesional_id"], t["evento_id"] = OTRA_PERSONA, propio

    g.tras_crear = lo_pasan_y_sincronizan
    await _procesar(proc, f)
    assert "DELETE" in g.metodos()


def _de_traspaso(f, profesional, evento):
    datos = json.loads(f["params"])
    f["params"] = json.dumps({**datos, "profesional_id": str(profesional), "evento_id": evento})


async def test_la_fila_de_un_traspaso_crea_con_el_id_que_guardo_el_turno():
    f, m, t, g, proc = _escenario(id_traspaso="a" * 32)
    _de_traspaso(f, t["profesional_id"], "a" * 32)
    await _procesar(proc, f)
    assert list(g.eventos) == ["a" * 32]


async def test_la_fila_de_un_traspaso_superado_retira_lo_que_pudo_crear_en_su_destino():
    f, m, t, g, proc = _escenario(id_traspaso="a" * 32)
    m.calendario_conectado.add(OTRA_PERSONA)
    m.refresh_tokens[OTRA_PERSONA] = json.dumps({"refresh_token": "refresh-de-prueba"})
    g.eventos["b" * 32] = {"summary": "Corte de pelo — Ana Perez"}  # creado con la respuesta perdida
    _de_traspaso(f, OTRA_PERSONA, "b" * 32)
    await _procesar(proc, f)
    assert g.eventos == {} and _cierre(m, f)[0] == "sent"
    assert m.sobrantes == []


async def test_la_fila_superada_que_no_puede_retirar_lo_deja_anotado_en_su_destino():
    f, m, t, g, proc = _escenario(id_traspaso="a" * 32)
    _de_traspaso(f, OTRA_PERSONA, "b" * 32)
    g.error_de_red = httpx.ReadTimeout("tardó")
    m.calendario_conectado.add(OTRA_PERSONA)
    m.refresh_tokens[OTRA_PERSONA] = json.dumps({"refresh_token": "refresh-de-prueba"})
    await _procesar(proc, f)
    assert [(s[2], s[3]) for s in m.sobrantes] == [("b" * 32, "traspaso")]
    assert m.calendarios_de_sobrantes == [OTRA_PERSONA]


@pytest.mark.parametrize(("lo_desconecto", "anotados"), [(False, []), (True, [("b" * 32, "traspaso")])])
async def test_la_fila_superada_solo_deja_limpieza_de_quien_pudo_crear_el_evento(lo_desconecto, anotados):
    f, m, t, g, proc = _escenario(id_traspaso="a" * 32)
    _de_traspaso(f, OTRA_PERSONA, "b" * 32)
    if lo_desconecto:
        m.calendario_desconectado.add(OTRA_PERSONA)
    await _procesar(proc, f)
    assert [(s[2], s[3]) for s in m.sobrantes] == anotados
    assert _cierre(m, f)[0] == "sent"


@pytest.mark.parametrize(
    "datos",
    [
        {"profesional_id": "no-es-un-uuid", "evento_id": "a" * 32},
        {"profesional_id": str(OTRA_PERSONA), "evento_id": "Con Espacios"},
        {"profesional_id": str(OTRA_PERSONA), "evento_id": "a" * 1025},
        {"profesional_id": str(OTRA_PERSONA), "evento_id": 12345},
        {"profesional_id": str(OTRA_PERSONA)},
        {"evento_id": "a" * 32},
    ],
)
async def test_una_fila_con_datos_de_traspaso_invalidos_se_descarta_sin_reintentos(datos):
    f, m, t, g, proc = _escenario()
    f["params"] = json.dumps({**json.loads(f["params"]), **datos})
    await _procesar(proc, f)
    assert _cierre(m, f)[:2] == ("failed", "payload_invalido")
    assert g.pedidos == [] and m.sobrantes == [] and m.fallos_calendario == []


async def test_un_id_ya_borrado_en_ese_calendario_no_se_puede_reusar_y_con_uno_nuevo_el_turno_aparece():
    """Por qué al cambiar de cuenta de Google la base les da a los turnos un id nuevo: volver a una cuenta de la que ya
    se retiraron sus eventos con el id anterior termina en un rechazo permanente."""
    f, m, t, g, proc = _escenario()
    g.borrados.add(id_evento_de_turno(t["booking_id"]))
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("fallo", "http_410") and g.eventos == {}

    nuevo = uuid.uuid4().hex
    f, m, t, g, proc = _escenario(id_traspaso=nuevo)
    g.borrados.add(id_evento_de_turno(t["booking_id"]))
    assert (await _procesar(proc, f)).tipo == "enviada" and list(g.eventos) == [nuevo] and t["evento_id"] == nuevo
