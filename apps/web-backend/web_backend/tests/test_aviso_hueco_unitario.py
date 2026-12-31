"""Leer el enlace de un aviso de hueco y tomarlo, con el doble en memoria de la base."""

import logging
from datetime import date, datetime, timedelta

import pytest

from web_backend.tests.soporte import (
    PROFESIONAL_1,
    PROFESIONAL_2,
    SERVICIO_1,
    TENANT_A,
    http,
)
from web_backend.tests.test_contrato_unitario import _rutas
from web_backend.tests.test_reservas_unitario import (
    NOMBRE,
    OTRO_EMAIL,
    TELEFONO,
    _encabezados,
    _entrar,
    _escenario,
    _ficha,
)
from web_backend.tope_enlaces import MAX_FALLOS_ENLACE_IP_HORA

LUNES = date(2026, 11, 9)
INICIO = datetime.fromisoformat("2026-11-09T10:00:00-03:00")


async def _con_aviso(*, profesional_pedido=None, profesional_aviso=PROFESIONAL_1):
    app, pool = _escenario()
    cookie = await _entrar(app)
    reservas = pool.conn.reservas
    ficha_id = pool.conn.acceso.fichas[(TENANT_A, "ana.perez@ejemplo.test")]
    ficha = _ficha(pool)
    ficha.update(name=NOMBRE, phone=TELEFONO, politica_version=_version())
    pedido = reservas.agregar_pedido(TENANT_A, ficha_id, SERVICIO_1, profesional=profesional_pedido, dia=LUNES)
    aviso, token = reservas.agregar_aviso(pedido, profesional_aviso, INICIO)
    return app, pool, cookie, pedido, aviso, token


def _version() -> str:
    from web_backend.politica import VERSION_POLITICA

    return VERSION_POLITICA


async def _leer(app, token, slug="sol", ip="203.0.113.10"):
    return await http(app).post(f"/negocios/{slug}/aviso-hueco", json={"token": token}, headers=_encabezados(ip))


async def _confirmar(app, cookie, token, slug="sol", **mas):
    return await http(app).post(
        f"/negocios/{slug}/aviso-hueco/confirmar", json={"token": token, **mas}, headers={**_encabezados(), **cookie}
    )


def _detalle(r) -> tuple[int, str]:
    return r.status_code, r.json()["detail"]["codigo"]


NO_DISPONIBLE = (404, "hueco_no_disponible")


async def test_leer_el_enlace_muestra_solo_negocio_servicio_profesional_y_horario_sin_cambiar_nada():
    app, pool, _, _, _, token = await _con_aviso()
    reservas = pool.conn.reservas
    antes = (reservas._estado(), list(pool.conn.acceso.fallos), list(pool.conn.acceso.pedidos_globales))
    r = await _leer(app, token)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "negocio": "Estética Sol",
        "servicio": "Corte",
        "profesional": "Ana",
        "inicio": "2026-11-09T10:00:00-03:00",
        "fin": "2026-11-09T10:30:00-03:00",
    }
    assert (reservas._estado(), pool.conn.acceso.fallos, pool.conn.acceso.pedidos_globales) == antes


@pytest.mark.parametrize(
    "caso", ["inexistente", "mal_formado", "vencido", "revocado", "usado", "cancelado", "otro_negocio", "otro_pro"]
)
async def test_todo_enlace_que_no_sirve_responde_igual(caso):
    extra = {"profesional_pedido": PROFESIONAL_2} if caso == "otro_pro" else {}
    app, pool, cookie, pedido, aviso, token = await _con_aviso(**extra)
    slug = "sol"
    if caso == "inexistente":
        token = "A" * 43
    elif caso == "mal_formado":
        token = "corto"
    elif caso == "vencido":
        aviso["vence_at"] = pool.conn.reservas.ahora - timedelta(minutes=1)
    elif caso == "revocado":
        aviso["revocado_at"] = pool.conn.reservas.ahora
    elif caso == "usado":
        aviso["usado_at"] = pool.conn.reservas.ahora
    elif caso == "cancelado":
        pedido["estado"] = "cancelado"
    elif caso == "otro_negocio":
        slug = "luna"
    leido = await _leer(app, token, slug=slug)
    assert _detalle(leido) == NO_DISPONIBLE
    otro = await _leer(app, "B" * 43, slug=slug)
    assert leido.json() == otro.json()
    if caso not in ("usado", "otro_negocio"):
        assert _detalle(await _confirmar(app, cookie, token, slug=slug)) == NO_DISPONIBLE
    assert pool.conn.reservas.bookings == []


async def test_los_intentos_con_enlaces_que_no_sirven_tienen_tope_por_ip():
    app, pool, _, _, _, token = await _con_aviso()
    for _ in range(MAX_FALLOS_ENLACE_IP_HORA):
        assert _detalle(await _leer(app, "A" * 43)) == NO_DISPONIBLE
    r = await _leer(app, "A" * 43)
    assert _detalle(r) == (429, "demasiados_intentos") and int(r.headers["retry-after"]) > 0
    assert (await _leer(app, token)).status_code == 200  # el tope es de los fallos


async def test_el_token_no_viaja_en_la_ruta_ni_queda_en_los_logs(caplog):
    app, _, cookie, _, _, token = await _con_aviso()
    with caplog.at_level(logging.DEBUG):
        await _leer(app, token)
        await _confirmar(app, cookie, token)
        await _leer(app, token)
    registros = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert "aviso-hueco" in registros and token not in registros
    rutas = [r.path for r in _rutas(app) if "aviso-hueco" in r.path]
    assert rutas and all("token" not in ruta for ruta in rutas)


async def test_con_el_enlace_solo_no_se_confirma_nada():
    app, pool, _, pedido, aviso, token = await _con_aviso()
    r = await _confirmar(app, {}, token)
    assert _detalle(r) == (401, "sesion_invalida")
    assert pool.conn.reservas.bookings == [] and aviso["usado_at"] is None and pedido["estado"] == "activo"


async def test_con_la_sesion_de_otro_email_no_se_toma_el_hueco():
    app, pool, _, pedido, aviso, token = await _con_aviso()
    otra = await _entrar(app, email=OTRO_EMAIL, ip="203.0.113.11")
    r = await _confirmar(
        app, otra, token, nombre="Beto", telefono="11 5555-9999", acepta_politica=True, version_politica=_version()
    )
    assert _detalle(r) == (403, "hueco_de_otro_email")
    assert pool.conn.reservas.bookings == [] and pedido["estado"] == "activo"


async def test_confirmar_crea_el_turno_usa_el_aviso_y_cumple_el_pedido():
    app, pool, cookie, _, _, token = await _con_aviso()
    r = await _confirmar(app, cookie, token)
    assert r.status_code == 201, r.text
    assert (r.json()["servicio"], r.json()["profesional"], r.json()["estado"]) == ("Corte", "Ana", "confirmed")
    reservas = pool.conn.reservas
    assert [b["inicio"] for b in reservas.bookings] == [INICIO]
    assert reservas.avisos[0]["usado_at"] is not None and reservas.pedidos[0]["estado"] == "cumplido"
    acciones = [a["accion"] for a in pool.conn.acceso.auditoria]
    assert "web_hueco_tomado" in acciones and "booking_created" in acciones
    assert reservas.outbox, "los avisos de la reserva común"
    assert _detalle(await _leer(app, token)) == NO_DISPONIBLE
    assert _detalle(await _confirmar(app, cookie, token)) == (409, "horario_ocupado")
    assert len(reservas.bookings) == 1


async def test_si_el_horario_ya_se_ocupo_es_409_con_alternativas_y_el_aviso_queda_sin_usar():
    app, pool, cookie, _, _, token = await _con_aviso()
    reservas = pool.conn.reservas
    ajena = reservas.crear_ficha_ajena(TENANT_A, nombre="Otra", telefono="+5491100000000")
    reservas.agregar_turno(TENANT_A, ajena, SERVICIO_1, PROFESIONAL_1, INICIO)
    r = await _confirmar(app, cookie, token)
    assert _detalle(r) == (409, "horario_ocupado")
    assert r.json()["detail"]["alternativas"]
    assert reservas.avisos[0]["usado_at"] is None and reservas.pedidos[0]["estado"] == "activo"


async def test_confirmar_aplica_los_limites_de_reserva_actuales():
    app, pool, cookie, _, _, token = await _con_aviso()
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_advance_days": "1"}
    r = await _confirmar(app, cookie, token)
    assert _detalle(r) == (422, "fecha_fuera_de_rango")
    assert pool.conn.reservas.avisos[0]["usado_at"] is None and pool.conn.reservas.bookings == []


async def test_un_negocio_sin_ese_slug_es_404_como_en_toda_ruta():
    app, *_ = await _con_aviso()
    assert _detalle(await _leer(app, "A" * 43, slug="no-existe")) == (404, "no_disponible")
