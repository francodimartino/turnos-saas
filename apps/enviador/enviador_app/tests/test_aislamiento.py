"""Aislamiento del enviador entre negocios y entre profesionales, con la base y Google simulados.

Lo que depende de SQL (el JOIN por `tenant_id`, RLS, los roles reales) está en `test_integracion.py`; acá se fija lo
que decide el código del enviador: con qué negocio lee, qué hace cuando la base no devuelve el turno de la fila y qué
token de Google usa.
"""

import json
import logging
import uuid

import pytest

from enviador_app.procesador import CredencialesDelLote, ProcesadorOutbox
from enviador_app.tests.soporte import (
    CorreoSimulado,
    GoogleSimulado,
    Mundo,
    Reportes,
    Telegram,
    destino,
    fila,
    sin_espera,
    telegram,
    turno_de_calendario,
)
from enviador_app.tests.test_calendario import TENANT, _cierre, _fila, _procesador, _procesar

OTRO = uuid.uuid4()


def _procesador_de_avisos(m, tg, correo):
    return ProcesadorOutbox(
        m,
        cliente_http=tg.cliente,
        cliente_email=correo,
        base_url_telegram="https://api.telegram.org",
        backoff=(),
        esperar=sin_espera,
        max_intentos=5,
        reintento_seg=300,
        reportar=Reportes(),
    )


# --- Un aviso cuyo turno no es del negocio de la fila ----------------------------------------------------------------


async def test_un_aviso_cuyo_turno_la_base_no_devuelve_no_se_envia_y_queda_cerrado_con_su_motivo():
    """La base no devuelve el turno si su `tenant_id` no es el de la fila: el aviso no sale por ningún canal."""
    f = fila(TENANT)
    m = Mundo()
    m.poner(f, [])  # resolve_outbox_delivery no encontró un turno del negocio de la fila
    m.con_bot(TENANT)
    tg, correo = Telegram(mundo=m), CorreoSimulado(mundo=m)
    salida = await _procesador_de_avisos(m, tg, correo).procesar(f, CredencialesDelLote())
    assert (salida.tipo, salida.motivo) == ("descartada", "turno_inexistente")
    assert tg.pedidos == [] and correo.enviados == []
    assert _cierre(m, f) == ("failed", "turno_inexistente", None, str(TENANT))


async def test_una_fila_de_calendar_cuyo_turno_la_base_no_devuelve_no_toca_google_y_queda_cerrada_con_su_motivo():
    f = _fila()
    m = Mundo()
    m.poner(f, [])
    g = GoogleSimulado(m)
    salida = await _procesar(_procesador(m, g), f)
    assert (salida.tipo, salida.motivo) == ("descartada", "turno_inexistente")
    assert g.pedidos == [] and g.pedidos_de_token == 0
    assert _cierre(m, f) == ("failed", "turno_inexistente", None, str(TENANT))


# --- El negocio de la sesión es el de la fila, antes de leer ---------------------------------------------------------


async def test_cada_lectura_de_la_base_lleva_el_negocio_de_la_fila_y_no_otro():
    fa, fb = fila(TENANT), fila(OTRO)
    m = Mundo()
    m.poner(fa, telegram())
    m.poner(fb, telegram())
    m.con_bot(TENANT)
    m.con_bot(OTRO)
    tg, correo = Telegram(mundo=m), CorreoSimulado(mundo=m)
    proc = _procesador_de_avisos(m, tg, correo)
    credenciales = CredencialesDelLote()
    await proc.procesar(fa, credenciales)
    await proc.procesar(fb, credenciales)
    assert m.lecturas == [(str(TENANT), fa["id"]), (str(OTRO), fb["id"])]
    assert m.lecturas_de_secret == [str(TENANT), str(OTRO)]


async def test_cada_lectura_de_una_fila_de_calendar_lleva_el_negocio_de_la_fila():
    f = _fila(tenant=OTRO)
    m = Mundo()
    t = m.con_turno(f)
    m.con_calendario(t)
    await _procesar(_procesador(m, GoogleSimulado(m)), f)
    assert m.lecturas and {c for c, _ in m.lecturas} == {str(OTRO)}
    assert {c[0] for c in m.guardados} == {str(OTRO)}


# --- El token de Google es el del profesional del turno --------------------------------------------------------------


async def test_el_token_de_google_es_el_del_profesional_del_turno_y_no_el_de_otro_del_mismo_negocio():
    f = _fila()
    m = Mundo()
    otro_profesional = m.con_turno(_fila())  # un turno de otro profesional del mismo negocio, también conectado
    m.con_calendario(otro_profesional, token="refresh-del-otro-profesional")
    t = m.con_turno(f)
    m.con_calendario(t, token="refresh-del-profesional-del-turno")
    g = GoogleSimulado(m)
    await _procesar(_procesador(m, g), f)
    assert g.refresh_usados == ["refresh-del-profesional-del-turno"]
    assert g.metodos() == ["POST"]


async def test_un_profesional_sin_calendar_no_usa_el_token_de_otro_profesional_conectado():
    f = _fila()
    m = Mundo()
    conectado = m.con_turno(_fila())
    m.con_calendario(conectado, token="refresh-del-otro-profesional")
    m.con_turno(f)  # el profesional del turno no conectó Calendar
    g = GoogleSimulado(m)
    salida = await _procesar(_procesador(m, g), f)
    assert salida.tipo == "enviada" and g.pedidos_de_token == 0 and g.pedidos == []
    assert g.refresh_usados == []


async def test_dos_negocios_con_el_mismo_calendario_conectado_usan_cada_uno_su_token():
    fa, fb = _fila(), _fila(tenant=OTRO)
    m = Mundo()
    ta, tb = m.con_turno(fa), m.con_turno(fb)
    m.con_calendario(ta, token="refresh-de-a")
    m.con_calendario(tb, token="refresh-de-b")
    g = GoogleSimulado(m)
    proc = _procesador(m, g)
    await _procesar(proc, fa)
    await _procesar(proc, fb)
    assert sorted(g.refresh_usados) == ["refresh-de-a", "refresh-de-b"]
    assert [c[0] for c in m.guardados] == [str(TENANT), str(OTRO)]


# --- Casos límite ----------------------------------------------------------------------------------------------------


async def test_una_fila_sin_ningun_destino_no_falla_ni_envia():
    f = fila(TENANT)
    m = Mundo()
    m.poner(f, None)
    tg, correo = Telegram(mundo=m), CorreoSimulado(mundo=m)
    salida = await _procesador_de_avisos(m, tg, correo).procesar(f, CredencialesDelLote())
    assert salida.tipo == "descartada" and tg.pedidos == [] and correo.enviados == []


async def test_el_mismo_aviso_dos_veces_envia_una_sola_vez_por_canal():
    f = fila(TENANT)
    m = Mundo()
    m.poner(f, telegram())
    m.con_bot(TENANT)
    tg, correo = Telegram(mundo=m), CorreoSimulado(mundo=m)
    proc = _procesador_de_avisos(m, tg, correo)
    await proc.procesar(f, CredencialesDelLote())
    await proc.procesar(f, CredencialesDelLote())
    assert len(tg.pedidos) == 1


@pytest.mark.parametrize("secreto", ["", "{}", '{"refresh_token": ""}', '{"refresh_token": null}', "no es json"])
async def test_un_secreto_de_calendar_vacio_o_ilegible_no_termina_en_una_excepcion(secreto):
    f = _fila()
    m = Mundo()
    t = m.con_turno(f)
    m.calendario_conectado.add(t["profesional_id"])
    m.refresh_tokens[t["profesional_id"]] = secreto
    g = GoogleSimulado(m)
    salida = await _procesar(_procesador(m, g), f)  # no lanza: siempre un resultado de dominio
    assert salida.tipo in {"reprogramada", "fallo", "enviada", "descartada"}
    assert g.pedidos == []


async def test_un_turno_en_el_borde_del_inicio_sin_nombre_de_cliente_se_sincroniza():
    f = _fila()
    m = Mundo()
    t = m.con_turno(f, turno=turno_de_calendario(cliente=None))
    m.con_calendario(t)
    g = GoogleSimulado(m)
    salida = await _procesar(_procesador(m, g), f)
    assert salida.tipo == "enviada" and g.metodos() == ["POST"]
    assert json.dumps(g.eventos)  # el cuerpo es serializable y no lleva un nombre inexistente


async def test_los_logs_de_un_aviso_descartado_no_llevan_datos_de_la_persona(caplog):
    f = fila(TENANT)
    m = Mundo()
    m.poner(f, [destino("telegram", "5491100000000", anonimizada=True)])
    tg, correo = Telegram(mundo=m), CorreoSimulado(mundo=m)
    with caplog.at_level(logging.DEBUG):
        await _procesador_de_avisos(m, tg, correo).procesar(f, CredencialesDelLote())
    assert "5491100000000" not in caplog.text
