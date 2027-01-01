"""El enlace privado de un turno: verlo, confirmar, cancelar y mover de horario, con el doble en memoria de la base."""

import logging
from datetime import timedelta

import pytest
from turnos_negocio import PLANTILLA_AVISO_NEGOCIO_CANCELACION, PLANTILLA_TURNO_CANCELADO

from web_backend.tests.soporte import PROFESIONAL_1, SERVICIO_1, TENANT_A, http
from web_backend.tests.test_cambios_unitario import LUNES_10, LUNES_11, _iso
from web_backend.tests.test_reservas_unitario import NOMBRE, TELEFONO, _encabezados, _escenario
from web_backend.tope_enlaces import MAX_FALLOS_ENLACE_IP_HORA

NO_DISPONIBLE = (404, "enlace_no_disponible")
ACCIONES = ("", "/confirmar", "/cancelar", "/horarios", "/mover")


def _con_enlace(*, modo="auto", estado="confirmed", inicio=None):
    """La app con un turno de Ana ya guardado y su enlace. No hay sesión: el enlace es lo único que se usa."""
    app, pool = _escenario()
    reservas = pool.conn.reservas
    reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = modo
    ficha = reservas.crear_ficha_ajena(TENANT_A, nombre=NOMBRE, telefono=TELEFONO, email="ana.perez@ejemplo.test")
    reservas.canales_extra[ficha] = ["email"]
    vence = reservas.ahora + timedelta(hours=24) if estado == "pending" else None
    turno = reservas.agregar_turno(
        TENANT_A, ficha, SERVICIO_1, PROFESIONAL_1, inicio or LUNES_10, status=estado, vence=vence
    )
    return app, pool, turno, reservas.agregar_enlace(turno)


def _cuerpo(accion: str, token: str) -> dict:
    extra = {"/horarios": {"desde": "2026-11-09", "hasta": "2026-11-09"}, "/mover": {"inicio": _iso(LUNES_11)}}
    return {"token": token, **extra.get(accion, {})}


async def _pedir(app, token, accion="", *, slug="sol", ip="203.0.113.10", cuerpo=None, **enc):
    return await http(app).post(
        f"/negocios/{slug}/enlace-turno{accion}",
        json=cuerpo if cuerpo is not None else _cuerpo(accion, token),
        headers={**_encabezados(ip), **enc},
    )


def _detalle(r) -> tuple[int, str]:
    return r.status_code, r.json()["detail"]["codigo"]


def _acciones(pool) -> list[str]:
    return [a["accion"] for a in pool.conn.acceso.auditoria]


def _foto(pool):
    reservas = pool.conn.reservas
    return reservas._estado(), list(pool.conn.acceso.fallos)


async def test_leer_el_enlace_devuelve_solo_ese_turno_sin_datos_personales_y_sin_escribir_nada():
    app, pool, turno, token = _con_enlace()
    pool.conn.reservas.settings[TENANT_A] = {"local_contacto": "WhatsApp +54 11 5555-0000"}
    antes = _foto(pool)
    r = await _pedir(app, token)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "negocio": "Estética Sol",
        "codigo": "K7M4",
        "servicio": "Corte",
        "profesional": "Ana",
        "inicio": "2026-11-09T10:00:00-03:00",
        "fin": "2026-11-09T10:30:00-03:00",
        "estado": "confirmed",
        "confirmado": False,
        "inicio_propuesto": None,
        "fin_propuesto": None,
        "cambio_vence_en": None,
        "en_plazo": True,
        "horas_plazo": 2,
        "contacto": None,
        "atendia_antes": None,
        "profesional_atiende": True,
    }
    assert _foto(pool) == antes
    for dato in (NOMBRE, TELEFONO, "ejemplo.test", str(turno["end_customer_id"]), str(turno["id"])):
        assert dato not in r.text


async def test_fuera_de_plazo_leer_dice_que_no_se_puede_cambiar_y_trae_el_contacto():
    app, pool, _, token = _con_enlace()
    reservas = pool.conn.reservas
    reservas.settings[TENANT_A] = {"cancelacion_plazo_horas": "240", "local_contacto": "  WhatsApp \n 5555 "}
    cuerpo = (await _pedir(app, token)).json()
    assert (cuerpo["en_plazo"], cuerpo["horas_plazo"], cuerpo["contacto"]) == (False, 240, "WhatsApp 5555")


@pytest.mark.parametrize("accion", ACCIONES)
@pytest.mark.parametrize("caso", ["inexistente", "mal_formado", "vencido", "revocado", "otro_negocio", "anonimizado"])
async def test_todo_enlace_que_no_sirve_responde_igual_en_todas_las_rutas(caso, accion):
    app, pool, turno, token = _con_enlace()
    reservas = pool.conn.reservas
    slug = "sol"
    if caso == "inexistente":
        token = "A" * 43
    elif caso == "mal_formado":
        token = "corto"
    elif caso == "vencido":
        reservas.enlaces[0]["vence_at"] = reservas.ahora - timedelta(minutes=1)
    elif caso == "revocado":
        reservas.enlaces[0]["revocado_at"] = reservas.ahora
    elif caso == "otro_negocio":
        slug = "luna"
    elif caso == "anonimizado":
        reservas.ficha(turno["end_customer_id"])["deleted_at"] = reservas.ahora
    antes = reservas._estado()
    r = await _pedir(app, token, accion, slug=slug)
    assert _detalle(r) == NO_DISPONIBLE
    assert r.json() == (await _pedir(app, "B" * 43, accion, slug=slug)).json()
    assert reservas._estado() == antes
    assert len(pool.conn.acceso.fallos) == 2  # los dos intentos cuentan para el tope


async def test_los_enlaces_que_no_sirven_tienen_tope_por_ip_en_cualquier_ruta():
    app, _, _, token = _con_enlace()
    for n in range(MAX_FALLOS_ENLACE_IP_HORA):
        assert _detalle(await _pedir(app, "A" * 43, ACCIONES[n % len(ACCIONES)])) == NO_DISPONIBLE
    for accion in ACCIONES:
        r = await _pedir(app, "A" * 43, accion)
        assert _detalle(r) == (429, "demasiados_intentos") and int(r.headers["retry-after"]) > 0
    assert (await _pedir(app, token)).status_code == 200  # el tope es de los fallos: el enlace que sirve sigue andando


async def test_confirmo_queda_registrado_una_sola_vez():
    app, pool, turno, token = _con_enlace()
    for _ in range(2):
        r = await _pedir(app, token, "/confirmar")
        assert r.status_code == 200, r.text
        assert (r.json()["confirmado"], r.json()["codigo"]) == (True, "K7M4")
    assert pool.conn.reservas.confirmaciones == {turno["id"]}
    assert _acciones(pool).count("web_turno_confirmado_por_enlace") == 1
    assert pool.conn.reservas.outbox == []
    assert (await _pedir(app, token)).json()["confirmado"] is True


async def test_confirmar_un_pedido_vencido_o_un_turno_que_la_base_rechaza_es_una_respuesta_clara():
    app, pool, turno, token = _con_enlace(estado="pending")
    turno["pending_expires_at"] = pool.conn.reservas.ahora - timedelta(minutes=1)
    assert _detalle(await _pedir(app, token, "/confirmar")) == (409, "turno_no_modificable")

    app, pool, _, token = _con_enlace()
    pool.conn.reservas.fallas["insert into public.confirmaciones_turno"] = "23514"  # la base, ante una carrera
    assert _detalle(await _pedir(app, token, "/confirmar")) == (409, "turno_no_modificable")
    assert pool.conn.reservas.confirmaciones == set() and _acciones(pool) == []


@pytest.mark.parametrize("accion", ["/confirmar", "/cancelar", "/mover"])
async def test_los_post_del_enlace_exigen_el_origen_de_la_web(accion):
    app, pool, _, token = _con_enlace()
    antes = _foto(pool)
    for origen in ({"Origin": "https://otro.ejemplo.test"}, {"Origin": ""}):
        assert (await _pedir(app, token, accion, **origen)).status_code == 403
    assert _foto(pool) == antes


async def test_cancelar_cancela_solo_ese_turno_avisa_y_el_enlace_deja_de_servir():
    app, pool, turno, token = _con_enlace()
    reservas = pool.conn.reservas
    otro = reservas.agregar_turno(TENANT_A, turno["end_customer_id"], SERVICIO_1, PROFESIONAL_1, LUNES_11)
    r = await _pedir(app, token, "/cancelar")
    assert r.status_code == 200, r.text
    assert (r.json()["estado"], r.json()["codigo"]) == ("cancelled", "K7M4")
    estados = {b["id"]: b["status"] for b in reservas.bookings}
    assert estados == {turno["id"]: "cancelled", otro["id"]: "confirmed"}
    plantillas = {f["template"] for f in reservas.outbox}
    assert {PLANTILLA_TURNO_CANCELADO, PLANTILLA_AVISO_NEGOCIO_CANCELACION} <= plantillas
    assert {f["params"]["booking_id"] for f in reservas.outbox} == {str(turno["id"])}
    evento = next(a for a in pool.conn.acceso.auditoria if a["accion"] == "booking_cancelled_by_customer")
    assert evento["metadata"]["canal"] == "enlace"
    assert _detalle(await _pedir(app, token)) == NO_DISPONIBLE


async def test_mover_cambia_el_horario_del_mismo_turno_sin_crear_otro_y_el_enlace_lo_sigue():
    app, pool, turno, token = _con_enlace()
    reservas = pool.conn.reservas
    await _pedir(app, token, "/confirmar")
    horarios = await _pedir(app, token, "/horarios")
    assert horarios.status_code == 200, horarios.text
    inicios = [h["inicio"] for h in horarios.json()["huecos"]]
    assert "2026-11-09T11:00:00-03:00" in inicios and "2026-11-09T10:00:00-03:00" not in inicios
    r = await _pedir(app, token, "/mover")
    assert r.status_code == 200, r.text
    assert (r.json()["resultado"], r.json()["codigo"], r.json()["inicio"]) == (
        "movido",
        "K7M4",
        "2026-11-09T11:00:00-03:00",
    )
    assert [b["id"] for b in reservas.bookings] == [turno["id"]]
    assert any(f["destino"] == "negocio" for f in reservas.outbox)
    evento = next(a for a in pool.conn.acceso.auditoria if a["accion"] == "booking_moved_by_customer")
    assert evento["metadata"]["canal"] == "enlace"
    leido = (await _pedir(app, token)).json()
    assert (leido["inicio"], leido["confirmado"]) == ("2026-11-09T11:00:00-03:00", False)


async def test_con_aprobacion_el_cambio_queda_esperando_al_negocio():
    app, pool, _, token = _con_enlace(modo="approval")
    r = await _pedir(app, token, "/mover")
    assert r.status_code == 200, r.text
    assert (r.json()["resultado"], r.json()["inicio"]) == ("pendiente_de_aprobacion", "2026-11-09T10:00:00-03:00")
    assert (await _pedir(app, token)).json()["inicio_propuesto"] == "2026-11-09T11:00:00-03:00"
    assert _detalle(await _pedir(app, token, "/mover")) == (409, "cambio_ya_pendiente")


@pytest.mark.parametrize("accion", ["/cancelar", "/horarios", "/mover"])
async def test_fuera_de_plazo_responde_las_horas_y_el_contacto_del_local(accion):
    app, pool, _, token = _con_enlace()
    pool.conn.reservas.settings[TENANT_A] = {"cancelacion_plazo_horas": "240", "local_contacto": "WhatsApp 5555"}
    antes = pool.conn.reservas._estado()
    r = await _pedir(app, token, accion)
    assert _detalle(r) == (409, "fuera_de_plazo")
    assert (r.json()["detail"]["horas_plazo"], r.json()["detail"]["contacto"]) == (240, "WhatsApp 5555")
    assert pool.conn.reservas._estado() == antes


async def test_mover_respeta_el_tope_de_movimientos():
    app, _, turno, token = _con_enlace()
    turno["movimientos_cliente"] = 3
    assert _detalle(await _pedir(app, token, "/mover")) == (409, "demasiados_cambios")


@pytest.mark.parametrize("campo", ["servicio_id", "profesional_id", "reserva_id"])
async def test_desde_el_enlace_solo_se_cambian_dia_y_hora(campo):
    app, pool, _, token = _con_enlace()
    antes = pool.conn.reservas._estado()
    r = await _pedir(app, token, "/mover", cuerpo={"token": token, "inicio": _iso(LUNES_11), campo: str(TENANT_A)})
    assert r.status_code == 422
    assert pool.conn.reservas._estado() == antes


async def test_el_token_no_viaja_en_la_ruta_ni_aparece_en_los_logs_ni_en_los_errores(caplog):
    app, _, _, token = _con_enlace()
    with caplog.at_level(logging.DEBUG):
        for accion in ("", "/confirmar", "/horarios", "/mover", "/cancelar", ""):
            r = await _pedir(app, token, accion)
            assert token not in r.text and token not in str(r.request.url)
        await _pedir(app, token, cuerpo={"token": token, "de_mas": 1})
    registros = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records if r.name != "httpx")
    assert token not in registros
