"""La anticipación máxima de cada negocio rige la reserva, los horarios y el mover turno de la web.

El reloj de prueba es el lunes 2 de noviembre de 2026 y la agenda de los profesionales solo atiende los lunes: con un
límite de 28 días el último día reservable es el lunes 30 de noviembre, y el martes 1 de diciembre ya queda fuera.
"""

import uuid
from datetime import timedelta

import pytest
from turnos_dominio import Ventana
from turnos_dominio.limites import AnticipacionMaximaNoDisponible

from web_backend import huecos
from web_backend.tests.soporte import (
    AHORA,
    PROFESIONAL_1,
    PROFESIONAL_2,
    SERVICIO_1,
    SERVICIO_2,
    TENANT_A,
    TENANT_B,
    app_de_prueba,
    http,
)
from web_backend.tests.test_cambios_unitario import LUNES_10, _cancelar, _con_turno, _huecos, _mover
from web_backend.tests.test_reservas_unitario import _entrar, _escenario, _no_escribio_nada, _reservar

ULTIMO_LUNES = "2026-11-30T10:00:00-03:00"  # hoy + 28 días
MARTES_SIGUIENTE = "2026-12-01T10:00:00-03:00"  # hoy + 29 días
LUNES_DE_DICIEMBRE = "2026-12-07T10:00:00-03:00"  # hoy + 35 días: dentro de 90, fuera de 28


def _limite(pool, dias, tenant=TENANT_A):
    pool.conn.reservas.settings.setdefault(tenant, {})["booking_max_advance_days"] = str(dias)


# --- Reserva -----------------------------------------------------------------------------------------------------


async def test_el_borde_exacto_se_reserva_y_el_dia_siguiente_se_rechaza_con_el_numero_del_negocio():
    app, pool = _escenario()
    _limite(pool, 28)
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, inicio=MARTES_SIGUIENTE)
    assert r.status_code == 422
    assert r.json()["detail"]["codigo"] == "fecha_fuera_de_rango"
    assert "28 días" in r.json()["detail"]["mensaje"]
    _no_escribio_nada(pool)
    assert (await _reservar(app, cookie, inicio=ULTIMO_LUNES)).status_code == 201


async def test_sin_la_clave_rige_el_default_de_noventa_dias():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, inicio=LUNES_DE_DICIEMBRE)).status_code == 201


@pytest.mark.parametrize("valor", ["0", "366", "-1", "abc", "1.5", ""])
async def test_un_valor_basura_en_settings_cae_al_default_y_no_rompe(valor):
    app, pool = _escenario()
    _limite(pool, valor)
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, inicio=LUNES_DE_DICIEMBRE)).status_code == 201


async def test_un_cambio_del_owner_rige_desde_la_siguiente_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    _limite(pool, 28)
    assert (await _reservar(app, cookie, inicio=LUNES_DE_DICIEMBRE)).status_code == 422
    _limite(pool, 60)
    assert (await _reservar(app, cookie, inicio=LUNES_DE_DICIEMBRE)).status_code == 201


async def test_dos_negocios_con_limites_distintos_no_se_cruzan():
    app, pool = _escenario()
    _limite(pool, 28, TENANT_A)
    _limite(pool, 90, TENANT_B)
    cookie_a = await _entrar(app)
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B)
    en_b = {"servicio_id": str(SERVICIO_2), "profesional_id": str(PROFESIONAL_2)}
    r_a = await _reservar(app, cookie_a, inicio=LUNES_DE_DICIEMBRE)
    r_b = await _reservar(app, cookie_b, slug="luna", inicio=LUNES_DE_DICIEMBRE, **en_b)
    assert r_a.status_code == 422 and r_a.json()["detail"]["codigo"] == "fecha_fuera_de_rango"
    assert r_b.status_code == 201
    _limite(pool, 28, TENANT_B)
    _limite(pool, 90, TENANT_A)
    assert (await _reservar(app, cookie_a, inicio=LUNES_DE_DICIEMBRE)).status_code == 201


async def test_si_la_base_falla_al_leer_la_anticipacion_la_reserva_da_503_con_su_codigo_y_no_escribe():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.falla_anticipacion = ConnectionError("se cortó")
    r = await _reservar(app, cookie)
    assert r.status_code == 503
    assert r.json()["detail"]["codigo"] == "anticipacion_maxima_no_disponible"
    assert r.headers["retry-after"] == "1"
    assert "se cortó" not in r.text
    _no_escribio_nada(pool)


async def test_si_el_negocio_no_existe_al_leer_la_anticipacion_la_reserva_da_404():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.negocios_inexistentes.add(TENANT_A)
    r = await _reservar(app, cookie)
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "negocio_inexistente"
    _no_escribio_nada(pool)


# --- Horarios libres de la web pública ---------------------------------------------------------------------------


def _consulta(desde, hasta, **otros):
    return {
        "servicio_id": str(SERVICIO_1),
        "profesional_id": str(PROFESIONAL_1),
        "desde": desde,
        "hasta": hasta,
        **otros,
    }


@pytest.fixture
def calculo(monkeypatch):
    llamadas = []

    async def falso(conn, profesional_id, servicio_id, rango, **kw):
        llamadas.append(rango)
        return []

    monkeypatch.setattr(huecos, "calcular_huecos", falso)
    return llamadas


async def test_los_huecos_cortan_en_el_limite_del_negocio_y_avisan_que_es_el_final(calculo):
    app, pool = app_de_prueba()
    _limite(pool, 28)
    r = await http(app).get("/negocios/sol/huecos", params=_consulta("2026-11-30", "2026-11-30"))
    assert r.status_code == 200
    assert r.json()["limite_alcanzado"] is True and r.json()["ultima_fecha"] == "2026-11-30"
    r = await http(app).get("/negocios/sol/huecos", params=_consulta("2026-11-29", "2026-11-29"))
    assert r.json()["limite_alcanzado"] is False
    assert len(calculo) == 2
    r = await http(app).get("/negocios/sol/huecos", params=_consulta("2026-12-01", "2026-12-01"))
    assert r.status_code == 200 and r.json()["huecos"] == []
    assert r.json()["limite_alcanzado"] is True and r.json()["ultima_fecha"] == "2026-11-30"
    assert len(calculo) == 2  # más allá del límite no se calcula nada


async def test_una_ventana_parcial_se_recorta_al_limite_del_negocio(calculo):
    app, pool = app_de_prueba()
    _limite(pool, 28)
    await http(app).get("/negocios/sol/huecos", params=_consulta("2026-11-29", "2026-12-20"))
    assert calculo[0].fin.date().isoformat() == "2026-12-01"  # el 30 entra entero: termina a la medianoche del 1


async def test_los_huecos_de_dos_negocios_con_limites_distintos_no_se_cruzan(calculo):
    app, pool = app_de_prueba()
    _limite(pool, 28, TENANT_A)
    _limite(pool, 60, TENANT_B)
    a = await http(app).get("/negocios/sol/huecos", params=_consulta("2026-12-20", "2026-12-20"))
    b = await http(app).get("/negocios/luna/huecos", params=_consulta("2026-12-20", "2026-12-20"))
    assert a.json()["ultima_fecha"] == "2026-11-30" and a.json()["limite_alcanzado"] is True
    assert b.json()["ultima_fecha"] == "2027-01-01" and b.json()["limite_alcanzado"] is False


async def test_un_cambio_del_limite_rige_desde_la_siguiente_consulta(calculo):
    app, pool = app_de_prueba()
    params = _consulta("2026-12-20", "2026-12-20")
    assert (await http(app).get("/negocios/sol/huecos", params=params)).json()["limite_alcanzado"] is False
    _limite(pool, 28)
    assert (await http(app).get("/negocios/sol/huecos", params=params)).json()["limite_alcanzado"] is True


async def test_si_falla_la_lectura_de_la_anticipacion_los_huecos_dan_503_con_su_codigo(calculo):
    app, pool = app_de_prueba()
    pool.conn.falla_anticipacion = TimeoutError("sin respuesta")
    r = await http(app).get("/negocios/sol/huecos", params=_consulta("2026-11-02", "2026-11-03"))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "anticipacion_maxima_no_disponible"
    assert r.headers["retry-after"] == "1" and "sin respuesta" not in r.text
    assert calculo == []


async def test_si_el_negocio_no_existe_al_leer_la_anticipacion_los_huecos_dan_404(calculo):
    app, pool = app_de_prueba()
    pool.conn.negocios_inexistentes.add(TENANT_A)
    r = await http(app).get("/negocios/sol/huecos", params=_consulta("2026-11-02", "2026-11-03"))
    assert r.status_code == 404 and r.json()["detail"]["codigo"] == "negocio_inexistente"


async def test_pedidos_en_paralelo_con_el_mismo_limite_dan_lo_mismo(calculo):
    import asyncio

    app, pool = app_de_prueba()
    _limite(pool, 28)
    respuestas = await asyncio.gather(
        *[http(app).get("/negocios/sol/huecos", params=_consulta("2026-12-01", "2026-12-01")) for _ in range(5)]
    )
    assert {r.status_code for r in respuestas} == {200}
    assert {r.json()["ultima_fecha"] for r in respuestas} == {"2026-11-30"}


def test_armar_rango_acepta_el_borde_y_recorta_lo_que_pasa():
    ahora = AHORA
    desde = huecos.parsear_fecha("2026-11-30")
    hasta = huecos.parsear_fecha("2026-12-02")
    acotado = huecos.armar_rango(desde, hasta, ahora, 28)
    assert acotado.limite_alcanzado and acotado.ultima_fecha == desde
    assert isinstance(acotado.rango, Ventana) and acotado.rango.fin.date() == huecos.parsear_fecha("2026-12-01")
    assert huecos.armar_rango(huecos.parsear_fecha("2026-12-01"), hasta, ahora, 28).rango is None
    assert huecos.armar_rango(desde, hasta, ahora, 365).limite_alcanzado is False


async def test_la_lectura_del_dominio_se_traduce_a_errores_de_huecos(monkeypatch):
    async def inexistente(conn, tenant_id):
        raise AnticipacionMaximaNoDisponible("negocio_inexistente")

    monkeypatch.setattr(huecos, "anticipacion_maxima_dias", inexistente)
    with pytest.raises(huecos.NegocioInexistente):
        await huecos.anticipacion_del_negocio(object(), uuid.uuid4())


# --- Mover un turno ----------------------------------------------------------------------------------------------


async def test_mover_respeta_el_limite_del_negocio_en_el_borde_y_un_dia_despues():
    app, pool, cookie, turno = await _con_turno()
    _limite(pool, 28)
    r = await _mover(app, cookie, turno, AHORA + timedelta(days=29))
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "fecha_fuera_de_rango"
    assert "28 días" in r.json()["detail"]["mensaje"]
    r = await _mover(app, cookie, turno, AHORA + timedelta(days=28, hours=-1))  # lunes 30, 11:00 local
    assert r.status_code == 200, r.text


async def test_mover_con_el_default_de_noventa_acepta_lo_que_el_limite_de_28_rechaza():
    app, pool, cookie, turno = await _con_turno()
    r = await _mover(app, cookie, turno, AHORA + timedelta(days=35, hours=-2))
    assert r.status_code == 200, r.text


async def test_un_turno_ya_reservado_mas_alla_del_nuevo_limite_ni_se_cancela_ni_falla_al_usarlo():
    app, pool, cookie, turno = await _con_turno(inicio=LUNES_10 + timedelta(days=28))
    _limite(pool, 7)
    assert next(b for b in pool.conn.reservas.bookings if b["id"] == turno)["status"] == "confirmed"
    assert (await _huecos(app, cookie, turno, desde="2026-11-02", hasta="2026-11-03")).status_code == 200
    r = await _cancelar(app, cookie, turno)
    assert r.status_code == 200, r.text


async def test_los_horarios_para_mover_usan_el_limite_del_negocio():
    app, pool, cookie, turno = await _con_turno()
    _limite(pool, 28)
    r = await _huecos(app, cookie, turno, desde="2026-12-01", hasta="2026-12-01")
    assert r.status_code == 200, r.text
    assert r.json()["huecos"] == [] and r.json()["limite_alcanzado"] is True
    ultima = r.json()["ultima_fecha"]
    r = await _huecos(app, cookie, turno, desde="2026-11-30", hasta="2026-12-05")
    assert r.status_code == 200, r.text
    assert r.json()["limite_alcanzado"] is True and r.json()["ultima_fecha"] == ultima
    assert all(h["inicio"][:10] <= ultima for h in r.json()["huecos"])


async def test_si_falla_la_lectura_de_la_anticipacion_mover_da_503_y_no_toca_el_turno():
    app, pool, cookie, turno = await _con_turno()
    pool.conn.falla_anticipacion = ConnectionError("caída")
    r = await _mover(app, cookie, turno)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "anticipacion_maxima_no_disponible"
    assert r.headers["retry-after"] == "1"
    r = await _huecos(app, cookie, turno)
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "anticipacion_maxima_no_disponible"
