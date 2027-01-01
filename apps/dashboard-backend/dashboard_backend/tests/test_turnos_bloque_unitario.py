"""Cancelación en bloque de los turnos de una ficha por email, sin base real.

Cubre el permiso, la vista previa, la confirmación con motivo y cantidad, el tope, los casos límite, los avisos y
Calendar. Qué hace la base (bloqueo, aislamiento entre negocios con el rol real, carreras) se prueba contra
Postgres en `test_turnos_bloque_integracion.py`.
"""

import json
import logging
import uuid
from datetime import timedelta

import pytest

from dashboard_backend import gestion_turnos as g
from dashboard_backend.tests.soporte import ORIGEN, http, token
from dashboard_backend.tests.soporte_turnos import INICIO, app_turnos, fila_turno
from dashboard_backend.turnos import SQL_TURNO

TENANT = uuid.uuid4()
STAFF = uuid.uuid4()
EMAIL = "clienta@prueba.invalid"
RUTA = "/turnos/cancelar-por-email"


def _h(escribe=True):
    h = {"Cookie": "__Host-dash_acceso=" + token(user_id=STAFF, tenant_id=TENANT)}
    if escribe:
        h["Origin"] = ORIGEN
    return h


def _escenario(cantidad=2, **cambios):
    app, conn, calendario, bot = app_turnos()
    ficha = uuid.uuid4()
    conn.fichas_por_email[EMAIL] = ficha
    turnos = []
    for i in range(cantidad):
        base = {
            "end_customer_id": ficha,
            "status": "confirmed",
            "pending_expires_at": None,
            "start_at": INICIO + timedelta(hours=i),
            "end_at": INICIO + timedelta(hours=i, minutes=30),
        }
        base.update(cambios)
        fila = fila_turno(TENANT, **base)
        conn.turnos[fila["id"]] = fila
        turnos.append(fila)
    return app, conn, calendario, bot, turnos


def _cuerpo(**cambios):
    cuerpo = {"email": EMAIL, "confirmar": True, "cantidad_esperada": 2, "motivo": "El local cierra ese día"}
    cuerpo.update(cambios)
    return cuerpo


def _acciones(conn):
    return [a[0] for a in conn.auditoria]


def _enqueues(conn):
    return [a for s, a in conn.ejecutado if "enqueue_notification" in s]


def _sin_cambios(conn):
    assert not conn.sentencias_que_contienen("update public.bookings")
    assert not conn.auditoria
    assert not conn.sentencias_que_contienen("enqueue_notification")


async def test_sin_el_permiso_responde_403_y_no_toca_nada():
    app, conn, calendario, bot, _ = _escenario()
    conn.estado_staff["tiene"] = False
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "permiso_denegado"
    _sin_cambios(conn)
    assert not calendario.llamadas and not bot.mensajes


async def test_sin_sesion_es_401():
    app, *_ = _escenario()
    r = await http(app).post(RUTA, headers={"Origin": ORIGEN}, json=_cuerpo())
    assert r.status_code == 401


async def test_la_vista_previa_cuenta_y_no_cambia_nada():
    app, conn, calendario, bot, _ = _escenario(3)
    r = await http(app).post(RUTA, headers=_h(), json={"email": EMAIL.upper()})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "confirmada": False,
        "cantidad": 3,
        "tope": g.TOPE_CANCELACION_EN_BLOQUE,
        "canceladas": 0,
        "omitidas": 0,
        "restantes": 0,
        "turnos": [],
    }
    _sin_cambios(conn)
    assert not calendario.llamadas and not bot.mensajes


async def test_confirmar_cancela_todos_audita_avisa_y_borra_los_eventos():
    app, conn, calendario, bot, turnos = _escenario(2, google_calendar_event_id="evt-1")
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert (cuerpo["confirmada"], cuerpo["cantidad"], cuerpo["canceladas"], cuerpo["restantes"]) == (True, 2, 2, 0)
    assert {t["id"] for t in cuerpo["turnos"]} == {str(t["id"]) for t in turnos}
    assert all(t["calendario"]["estado"] == "borrado" for t in cuerpo["turnos"])
    assert sorted(t["aviso"] for t in cuerpo["turnos"]) == ["agrupado", "programado"]  # un solo aviso, no uno por turno
    assert all(conn.turnos[t["id"]]["status"] == "cancelled" for t in turnos)
    assert _acciones(conn) == ["booking_cancelled", "booking_cancelled", "bookings_cancelled_in_bulk"]
    assert conn.auditoria[0][3] == '{"de": "confirmed", "a": "cancelled", "origen": "bloque"}'
    resumen = conn.auditoria[-1]
    assert resumen[1] == "end_customers" and resumen[2] == turnos[0]["end_customer_id"]
    assert json.loads(resumen[3]) == {
        "motivo": "El local cierra ese día",
        "canceladas": 2,
        "omitidas": 0,
        "restantes": 0,
    }
    assert len(calendario.llamadas) == 2 and len(bot.mensajes) == 1
    assert "Se cancelaron tus 2 turnos" in bot.mensajes[0]["text"]
    assert len(_enqueues(conn)) == 1


async def test_un_pendiente_se_cancela_sin_llamar_a_calendar():
    app, conn, calendario, _, turnos = _escenario(1, status="pending")
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=1))
    assert r.status_code == 200 and r.json()["canceladas"] == 1
    assert conn.turnos[turnos[0]["id"]]["status"] == "cancelled"
    assert not calendario.llamadas


async def test_cancelar_cero_turnos_responde_200_sin_error_ni_rastro():
    app, conn, *_ = _escenario(0)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=0))
    assert r.status_code == 200 and r.json()["canceladas"] == 0 and r.json()["cantidad"] == 0
    _sin_cambios(conn)


async def test_un_email_sin_ficha_cuenta_cero_en_la_vista_previa():
    app, conn, *_ = _escenario(2)
    r = await http(app).post(RUTA, headers=_h(), json={"email": "otro@prueba.invalid"})
    assert r.status_code == 200 and r.json()["cantidad"] == 0
    _sin_cambios(conn)


async def test_solo_cuentan_los_turnos_futuros_y_vivos():
    app, conn, _, _, turnos = _escenario(1)
    for estado in ("cancelled", "completed"):
        fila = fila_turno(TENANT, end_customer_id=turnos[0]["end_customer_id"], status=estado, pending_expires_at=None)
        conn.turnos[fila["id"]] = fila
    pasado = fila_turno(
        TENANT,
        end_customer_id=turnos[0]["end_customer_id"],
        status="confirmed",
        pending_expires_at=None,
        start_at=INICIO.replace(year=2020),
        end_at=INICIO.replace(year=2020) + timedelta(minutes=30),
    )
    conn.turnos[pasado["id"]] = pasado
    r = await http(app).post(RUTA, headers=_h(), json={"email": EMAIL})
    assert r.json()["cantidad"] == 1


async def test_turnos_de_otro_negocio_no_se_tocan():
    app, conn, _, _, turnos = _escenario(1)
    ajeno = fila_turno(uuid.uuid4(), end_customer_id=turnos[0]["end_customer_id"], status="confirmed")
    conn.turnos[ajeno["id"]] = ajeno
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=1))
    assert r.status_code == 200 and r.json()["canceladas"] == 1
    assert conn.turnos[ajeno["id"]]["status"] == "confirmed"


@pytest.mark.parametrize("cantidad", [0, 1, 3, 999_999])
async def test_si_la_cantidad_cambio_no_se_cancela_nada(cantidad):
    app, conn, calendario, bot, turnos = _escenario(2)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=cantidad))
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cantidad_distinta"
    _sin_cambios(conn)
    assert all(conn.turnos[t["id"]]["status"] == "confirmed" for t in turnos)
    assert not calendario.llamadas and not bot.mensajes


async def test_repetir_la_confirmacion_no_cancela_ni_avisa_dos_veces():
    app, conn, _, bot, _ = _escenario(2)
    assert (await http(app).post(RUTA, headers=_h(), json=_cuerpo())).status_code == 200
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "cantidad_distinta"
    assert len(bot.mensajes) == 1 and len(_enqueues(conn)) == 1


async def test_confirmar_sin_cantidad_o_sin_motivo_es_422_de_dominio():
    app, conn, *_ = _escenario(2)
    for cambios, codigo in (
        ({"cantidad_esperada": None}, "confirmacion_requerida"),
        ({"motivo": None}, "motivo_requerido"),
        ({"motivo": "   "}, "motivo_requerido"),
        ({"motivo": "con\x00nulo"}, "motivo_invalido"),
        ({"motivo": "con\nsalto"}, "motivo_invalido"),
    ):
        r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(**cambios))
        assert r.status_code == 422 and r.json()["detail"]["codigo"] == codigo, (cambios, r.text)
    _sin_cambios(conn)


@pytest.mark.parametrize("email", ["", "   ", "no-es-email", "a@b", "ñandú@prueba.invalid", "a\x00@b.com", "x" * 400])
async def test_un_email_invalido_es_422_y_nunca_500(email):
    app, conn, *_ = _escenario(1)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(email=email))
    assert r.status_code == 422
    _sin_cambios(conn)


@pytest.mark.parametrize(
    "cuerpo",
    [
        {},
        {"email": None},
        {"email": 5},
        {"email": EMAIL, "cantidad_esperada": -1},
        {"email": EMAIL, "cantidad_esperada": "muchos"},
        {"email": EMAIL, "confirmar": "tal vez"},
        {"email": EMAIL, "motivo": "x" * 201},
    ],
)
async def test_un_cuerpo_mal_formado_es_422(cuerpo):
    app, conn, *_ = _escenario(1)
    r = await http(app).post(RUTA, headers=_h(), json=cuerpo)
    assert r.status_code == 422
    _sin_cambios(conn)


async def test_el_motivo_en_el_borde_del_largo_se_acepta():
    app, *_ = _escenario(1)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=1, motivo="m" * 200))
    assert r.status_code == 200


async def test_el_tope_acota_el_lote_y_dice_cuantos_quedan(monkeypatch):
    monkeypatch.setattr(g, "TOPE_CANCELACION_EN_BLOQUE", 3)
    app, conn, _, _, turnos = _escenario(5)
    vista = await http(app).post(RUTA, headers=_h(), json={"email": EMAIL})
    assert vista.json()["cantidad"] == 5 and vista.json()["tope"] == 3
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=5))
    assert r.status_code == 200, r.text
    assert (r.json()["canceladas"], r.json()["restantes"]) == (3, 2)
    # Se cancelan los más próximos.
    assert [conn.turnos[t["id"]]["status"] for t in turnos] == ["cancelled"] * 3 + ["confirmed"] * 2
    # Un segundo pedido con la cantidad nueva termina el trabajo.
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=2))
    assert (r.json()["canceladas"], r.json()["restantes"]) == (2, 0)


async def test_el_tope_exacto_no_deja_restantes(monkeypatch):
    monkeypatch.setattr(g, "TOPE_CANCELACION_EN_BLOQUE", 2)
    app, *_ = _escenario(2)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=2))
    assert (r.json()["canceladas"], r.json()["restantes"]) == (2, 0)


async def test_un_turno_que_otra_operacion_ya_cerro_se_omite():
    app, conn, _, bot, turnos = _escenario(2)
    original = conn.fetchrow

    async def fetchrow(sql, *args):
        fila = await original(sql, *args)
        if sql == SQL_TURNO and args[1] == turnos[0]["id"]:
            conn.turnos[turnos[0]["id"]]["status"] = "cancelled"  # lo canceló un cliente justo antes del bloqueo
            return conn.turnos[turnos[0]["id"]]
        return fila

    conn.fetchrow = fetchrow
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200, r.text
    assert (r.json()["canceladas"], r.json()["omitidas"], r.json()["restantes"]) == (1, 1, 0)
    assert _acciones(conn) == ["booking_cancelled", "bookings_cancelled_in_bulk"]
    assert len(bot.mensajes) == 1


async def test_un_fallo_de_calendar_no_frena_al_resto_ni_revierte():
    from platform_calendar import ErrorApiCalendar

    from dashboard_backend.tests.soporte_turnos import CalendarioSimulado, fabrica_de

    app, conn, _, bot = app_turnos(fabrica=fabrica_de(CalendarioSimulado(error=ErrorApiCalendar("caído"))))
    ficha = uuid.uuid4()
    conn.fichas_por_email[EMAIL] = ficha
    for i in range(2):
        fila = fila_turno(
            TENANT,
            end_customer_id=ficha,
            status="confirmed",
            pending_expires_at=None,
            google_calendar_event_id=f"evt-{i}",
            start_at=INICIO + timedelta(hours=i),
            end_at=INICIO + timedelta(hours=i, minutes=30),
        )
        conn.turnos[fila["id"]] = fila
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200, r.text
    assert r.json()["canceladas"] == 2
    assert all(t["calendario"]["estado"] == "error" for t in r.json()["turnos"])
    assert all(f["status"] == "cancelled" for f in conn.turnos.values())
    assert len(bot.mensajes) == 1


async def test_el_cuerpo_no_deja_elegir_el_negocio():
    app, conn, *_ = _escenario(1)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=1, tenant_id=str(uuid.uuid4())))
    assert r.status_code == 200 and r.json()["canceladas"] == 1


def test_el_tope_del_pedido_es_el_que_admite_el_aviso_agrupado():
    from turnos_negocio import MAX_TURNOS_AGRUPADOS

    assert g.TOPE_CANCELACION_EN_BLOQUE == MAX_TURNOS_AGRUPADOS


async def test_un_cliente_con_tres_turnos_y_otro_con_uno_reciben_un_aviso_cada_uno():
    app, conn, *_ = app_turnos()
    a, b = uuid.uuid4(), uuid.uuid4()
    filas = [
        fila_turno(TENANT, end_customer_id=a, status="confirmed", start_at=INICIO + timedelta(hours=i))
        for i in range(3)
    ] + [fila_turno(TENANT, end_customer_id=b, status="confirmed", start_at=INICIO)]
    for f in filas:
        conn.turnos[f["id"]] = f
    cambios = await g._avisar_cancelaciones(conn, filas)
    enqueues = _enqueues(conn)
    assert len(enqueues) == 2 and {e[0] for e in enqueues} == {a, b}
    por_cliente = {e[0]: json.loads(e[3]) for e in enqueues}
    assert len(por_cliente[a]["turnos"]) == 3 and "turnos" not in por_cliente[b]  # el de uno es el aviso de siempre
    assert [c.aviso.estado for c in cambios] == ["encolado", "agrupado", "agrupado", "encolado"]
    assert sum(1 for c in cambios if c.aviso.outbox_id is not None) == 2


async def test_dos_turnos_iguales_no_se_colapsan_y_el_encabezado_cuenta_los_dos():
    fin = INICIO + timedelta(minutes=30)
    app, conn, _, bot, _ = _escenario(2, start_at=INICIO, end_at=fin)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200 and r.json()["canceladas"] == 2, r.text
    ((*_, params),) = [(*e[:3], json.loads(e[3])) for e in _enqueues(conn)]
    assert params["servicios"] == ["Corte"] and len(params["turnos"]) == 2
    assert "Se cancelaron tus 2 turnos" in bot.mensajes[0]["text"]


async def test_un_turno_omitido_no_aparece_en_la_lista_del_aviso():
    app, conn, _, bot, turnos = _escenario(3)
    original = conn.fetchrow

    async def fetchrow(sql, *args):
        fila = await original(sql, *args)
        if sql == SQL_TURNO and args[1] == turnos[1]["id"]:
            conn.turnos[turnos[1]["id"]]["status"] = "cancelled"
            return conn.turnos[turnos[1]["id"]]
        return fila

    conn.fetchrow = fetchrow
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=3))
    assert r.status_code == 200 and (r.json()["canceladas"], r.json()["omitidas"]) == (2, 1), r.text
    ((*_, params),) = [(*e[:3], json.loads(e[3])) for e in _enqueues(conn)]
    assert len(params["turnos"]) == 2 and "Se cancelaron tus 2 turnos" in bot.mensajes[0]["text"]


async def test_un_solo_turno_sigue_mandando_el_aviso_individual():
    app, conn, _, bot, _ = _escenario(1)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=1))
    assert r.status_code == 200 and r.json()["turnos"][0]["aviso"] == "programado"
    ((*_, params),) = [(*e[:3], json.loads(e[3])) for e in _enqueues(conn)]
    assert "turnos" not in params and "servicios" not in params
    assert "fue cancelado" in bot.mensajes[0]["text"]


async def test_sin_canal_verificado_no_hay_aviso_y_el_pedido_no_falla():
    from dashboard_backend.tests.soporte_turnos import ficha_de_canales

    app, conn, _, bot, turnos = _escenario(2)
    conn.fichas[turnos[0]["end_customer_id"]] = ficha_de_canales([])
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200 and r.json()["canceladas"] == 2, r.text
    assert {t["aviso"] for t in r.json()["turnos"]} == {"sin_canal"}
    assert not _enqueues(conn) and not bot.mensajes


async def test_una_ficha_anonimizada_no_recibe_aviso_y_el_pedido_no_falla():
    from dashboard_backend.tests.soporte_turnos import ficha_de_canales

    app, conn, _, bot, turnos = _escenario(2)
    conn.fichas[turnos[0]["end_customer_id"]] = ficha_de_canales([], anonimizada=True)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200 and r.json()["canceladas"] == 2, r.text
    assert not _enqueues(conn) and not bot.mensajes


async def test_si_falla_el_encolado_se_revierte_todo_y_no_quedan_avisos():
    app, conn, _, bot, turnos = _escenario(2)
    conn.fallas["enqueue_notification"] = RuntimeError("base caída")
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 500 and "base caída" not in r.text
    sentencias = conn.sentencias()
    assert "ROLLBACK" in sentencias and "COMMIT" not in sentencias and not bot.mensajes


async def test_un_servicio_que_no_se_puede_listar_cae_a_un_aviso_por_turno_sin_fallar(caplog):
    app, conn, _, bot, _ = _escenario(2, service_name="\x00\u200b")  # solo caracteres invisibles
    with caplog.at_level(logging.WARNING):
        r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200 and r.json()["canceladas"] == 2, r.text
    assert len(_enqueues(conn)) == 2
    assert any(rec.message == "aviso_agrupado_no_armable" for rec in caplog.records)


async def test_el_borde_del_tope_entra_en_un_solo_aviso():
    app, conn, _, bot, _ = _escenario(g.TOPE_CANCELACION_EN_BLOQUE)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo(cantidad_esperada=g.TOPE_CANCELACION_EN_BLOQUE))
    assert r.status_code == 200 and r.json()["canceladas"] == g.TOPE_CANCELACION_EN_BLOQUE, r.text
    ((*_, params),) = [(*e[:3], json.loads(e[3])) for e in _enqueues(conn)]
    assert len(params["turnos"]) == g.TOPE_CANCELACION_EN_BLOQUE and len(bot.mensajes) == 1


def _repasos(conn):
    """Las sincronizaciones de Calendar encoladas: turno y demora."""
    return [
        (json.loads(a[1])["booking_id"], a[2])
        for s, a in conn.ejecutado
        if "encolar_aviso_negocio" in s and a[0] == "sincronizacion_calendar"
    ]


@pytest.mark.parametrize(
    ("estado", "evento", "se_repasa"),
    [("confirmed", None, True), ("confirmed", "evt-1", False), ("pending", None, False)],
)
async def test_en_bloque_el_confirmado_sin_id_de_evento_se_repasa_despues(estado, evento, se_repasa):
    app, conn, _, _, turnos = _escenario(2, status=estado, google_calendar_event_id=evento)
    r = await http(app).post(RUTA, headers=_h(), json=_cuerpo())
    assert r.status_code == 200, r.text
    esperados = sorted((str(t["id"]), 60) for t in turnos) if se_repasa else []
    assert sorted(_repasos(conn)) == esperados
