"""`GET /hoy`: titular, onda, hueco y tareas del día, sobre la conexión falsa."""

from datetime import datetime, timedelta, timezone

from turnos_dominio.visitas import SQL_TURNOS_DE_CLIENTES

from dashboard_backend import hoy as h
from dashboard_backend import rutas_hoy
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_agenda import LUNES, armar, hora
from dashboard_backend.tests.soporte_hoy import ConnHoy

AHORA = hora(9, 10)
UTC = timezone.utc  # noqa: UP017 (también corre con Python 3.10)


async def _ver(conn, ahora=AHORA, *, resuelve_turnos=False):
    return await h.ver_hoy(conn, conn.tenant, ahora, resuelve_turnos=resuelve_turnos)


def _hace(dias, h_=10):
    return hora(h_, 0, LUNES - timedelta(days=dias))


def _tipos(cuerpo):
    return [t["tipo"] for t in cuerpo["tareas"]]


def _tarea(cuerpo, tipo):
    return next(t for t in cuerpo["tareas"] if t["tipo"] == tipo)


# --- el día, la onda y el titular ------------------------------------------------------------------------------------


async def test_dia_vacio():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 10))
    conn.profesional("Beto", (9, 10))

    cuerpo = await _ver(conn)

    assert (cuerpo["dia"], cuerpo["cerrado"], cuerpo["apertura"], cuerpo["cierre"]) == (
        LUNES,
        False,
        hora(9),
        hora(10),
    )
    assert cuerpo["titular"] == {
        "situacion": "sin_turnos",
        "linea1": "Agenda en blanco.",
        "linea2": "Todavía no entró nadie.",
        "hora": None,
        "turnos": 0,
    }
    assert cuerpo["onda"] == []  # sin turnos no hay barras
    assert (cuerpo["hueco"], cuerpo["tareas"]) == (None, [])


async def test_dia_sin_horarios_o_todo_bloqueado_esta_cerrado_y_sin_onda():
    sin_horarios = ConnHoy()
    sin_horarios.profesional("Ana", (9, 18), dia_semana=2)
    feriado = ConnHoy()
    feriado.profesional("Ana", (9, 18))
    feriado.bloqueo(None, hora(0), hora(23, 59))

    for conn in (sin_horarios, feriado):
        cuerpo = await _ver(conn)
        assert (cuerpo["cerrado"], cuerpo["apertura"], cuerpo["cierre"], cuerpo["onda"]) == (True, None, None, [])
        titular = cuerpo["titular"]
        assert (titular["situacion"], titular["linea1"], titular["linea2"]) == (
            "cerrado",
            "Hoy no abrís.",
            "A descansar.",
        )


async def test_cerrado_con_un_turno_forzado_lo_muestra_en_la_onda():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18), dia_semana=2)
    conn.turno(ana, hora(10), hora(11))

    cuerpo = await _ver(conn)

    assert (cuerpo["cerrado"], cuerpo["apertura"], cuerpo["cierre"]) == (True, hora(10), hora(11))
    assert [m["ocupados"] for m in cuerpo["onda"]] == [1, 1]
    assert cuerpo["titular"]["linea1"] == "Hoy tenés 1 turno."


async def test_horario_partido_con_titular_hora_y_onda():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 12), (14, 18))
    conn.turno(ana, hora(14), hora(18))

    cuerpo = await _ver(conn)

    titular = cuerpo["titular"]
    assert (titular["linea1"], titular["linea2"], titular["hora"]) == (
        "Tranqui hasta las 2.",
        "Después, a full.",
        hora(14),
    )
    niveles = {m["start_at"]: m["nivel"] for m in cuerpo["onda"]}
    assert (niveles[hora(11)], niveles[hora(12)], niveles[hora(14)]) == ("baja", None, "alta")
    assert len(cuerpo["onda"]) == 18


async def test_el_dia_es_el_de_la_zona_del_negocio_cerca_de_medianoche():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 23))
    conn.turno(ana, hora(22), hora(23))
    # Las 23:30 del lunes en Argentina ya son el martes en UTC.
    ahora = hora(23, 30).astimezone(UTC)

    cuerpo = await _ver(conn, ahora)

    assert cuerpo["dia"] == LUNES
    assert cuerpo["ahora"] == hora(23, 30)
    assert cuerpo["ahora"].utcoffset() == timedelta(hours=-3)
    (_, args) = next(e for e in conn.ejecutado if e[0] == h.SQL_TURNOS_DE_HOY)
    assert args[1:3] == (hora(0), hora(0, 0, LUNES + timedelta(days=1)))


async def test_un_turno_que_empezo_ayer_cuenta_en_la_onda_y_los_de_otro_dia_por_un_cambio_no():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (0, 2))
    conn.turno(ana, hora(23, 30, LUNES - timedelta(days=1)), hora(0, 30))
    otro = conn.turno(ana, hora(1, 0, LUNES + timedelta(days=1)), hora(2, 0, LUNES + timedelta(days=1)))
    otro["propuesto_inicio"], otro["propuesto_fin"] = hora(1), hora(2)

    cuerpo = await _ver(conn)

    assert cuerpo["titular"]["turnos"] == 1
    assert [m["ocupados"] for m in cuerpo["onda"]] == [1, 0, 0, 0]
    assert [m["activos"] for m in cuerpo["onda"]] == [1, 1, 1, 1]


# --- el hueco ----------------------------------------------------------------------------------------------------


async def test_se_destaca_el_hueco_ofrecible_mas_proximo_desde_ahora():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    beto = conn.profesional("Beto", (9, 18))
    conn.turno(ana, hora(9), hora(15))
    conn.turno(beto, hora(9), hora(12))
    conn.turno(beto, hora(13), hora(18))
    conn.en_espera()

    cuerpo = await _ver(conn)

    assert cuerpo["hueco"] == {
        "professional_id": beto,
        "professional_name": "Beto",
        "start_at": hora(12),
        "end_at": hora(13),
        "personas_en_espera": 1,
    }
    assert [m["start_at"] for m in cuerpo["onda"] if m["hueco"]] == [hora(12), hora(12, 30)]


async def test_de_un_hueco_que_ya_empezo_solo_se_marca_lo_que_queda():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 12))
    beto = conn.profesional("Beto", (9, 12))
    conn.turno(beto, hora(9), hora(9, 30))  # sin turnos no hay barras que marcar
    conn.en_espera()

    cuerpo = await _ver(conn, hora(10, 40))

    assert cuerpo["hueco"]["start_at"] == hora(9)
    assert [m["start_at"] for m in cuerpo["onda"] if m["hueco"]] == [hora(10, 30), hora(11), hora(11, 30)]


async def test_sin_gente_en_espera_no_hay_hueco():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 18))
    cuerpo = await _ver(conn)
    assert cuerpo["hueco"] is None and "hueco" not in _tipos(cuerpo)


async def test_la_tarea_del_hueco_trae_solo_a_quienes_les_sirve_y_marca_a_los_avisados():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (10, 11))
    avisada = conn.en_espera("Avisada")
    pendiente = conn.en_espera("Sin avisar")
    conn.en_espera("Pidió un servicio largo", duracion=120)
    conn.en_espera("Pidió a quien no está", profesionales=[])
    conn.ajustes["anticipacion"] = "0"
    conn.avisados[avisada] = hora(9).astimezone(UTC)

    tarea = _tarea(await _ver(conn), "hueco")

    assert tarea["cantidad"] == 2
    assert tarea["destinatarios"] == [
        {"end_customer_id": avisada, "customer_name": "Avisada", "enviado": True, "enviado_at": hora(9)},
        {"end_customer_id": pendiente, "customer_name": "Sin avisar", "enviado": False, "enviado_at": None},
    ]
    (_, args) = next(e for e in conn.ejecutado if e[0] == h.SQL_PERSONAS_DEL_HUECO)
    assert args[2:] == (ana, hora(10), hora(11))


async def test_la_anticipacion_minima_tambien_deja_afuera_de_los_destinatarios():
    conn = ConnHoy()
    conn.profesional("Ana", (10, 13))
    temprano = (hora(10).time(), hora(11).time())
    conn.en_espera("Solo temprano", franja=temprano)
    conn.en_espera("Cualquier hora")
    conn.ajustes["anticipacion"] = "120"

    tarea = _tarea(await _ver(conn), "hueco")

    assert [d["customer_name"] for d in tarea["destinatarios"]] == ["Cualquier hora"]


# --- por aprobar, confirmar y recuperar ------------------------------------------------------------------------------


async def test_por_aprobar_va_primero_con_cantidad_y_vencimiento_mas_proximo():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 18))
    conn.en_espera()
    conn.por_aprobar = {"turnos_nuevos": 2, "cambios": 1, "vence_at": hora(20).astimezone(UTC)}

    cuerpo = await _ver(conn)

    assert _tipos(cuerpo) == ["aprobar", "hueco"]
    assert cuerpo["tareas"][0] == {
        "tipo": "aprobar",
        "cantidad": 3,
        "turnos_nuevos": 2,
        "cambios": 1,
        "vence_at": hora(20),
    }


async def test_un_turno_por_aprobar_ocupa_en_la_onda_y_no_se_le_recuerda():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 10))
    conn.turno(ana, hora(9), hora(10), estado="pending", recordatorios=1)

    cuerpo = await _ver(conn)

    assert [m["ocupados"] for m in cuerpo["onda"]] == [1, 1]
    assert "confirmar" not in _tipos(cuerpo)


async def test_sin_confirmar_son_los_de_hoy_con_recordatorio_y_sin_respuesta():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    ayer = hora(18, 0, LUNES - timedelta(days=1)).astimezone(UTC)
    falta = conn.turno(ana, hora(16), hora(17), nombre="Falta", recordatorios=1, ultimo_recordatorio=ayer)
    conn.turno(ana, hora(10), hora(11), nombre="Ya insistida", recordatorios=2, ultimo_recordatorio=hora(9))
    conn.turno(ana, hora(11), hora(12), nombre="Confirmó", recordatorios=1, confirmo=True)
    conn.turno(ana, hora(12), hora(13), nombre="Sin recordatorio")
    conn.turno(
        ana,
        hora(23, 30, LUNES - timedelta(days=1)),
        hora(0, 30),
        nombre="De ayer",
        recordatorios=1,
        ultimo_recordatorio=ayer,
    )

    tarea = _tarea(await _ver(conn), "confirmar")

    assert tarea["cantidad"] == 2
    assert [(d["customer_name"], d["enviado"]) for d in tarea["destinatarios"]] == [
        ("Ya insistida", True),
        ("Falta", False),
    ]
    assert tarea["destinatarios"][1] == {
        "booking_id": falta["id"],
        "end_customer_id": falta["end_customer_id"],
        "customer_name": "Falta",
        "service_name": "Corte",
        "professional_name": "Profesional de prueba",
        "start_at": hora(16),
        "enviado": False,
        "enviado_at": hora(18, 0, LUNES - timedelta(days=1)),
    }


async def test_sin_confirmar_son_solo_los_que_todavia_no_empezaron():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(9), hora(10), nombre="Pasado", recordatorios=1)
    conn.turno(ana, hora(10, 30), hora(11, 30), nombre="En curso", recordatorios=1)
    conn.turno(ana, hora(11), hora(12), nombre="Empieza ahora", recordatorios=1)
    conn.turno(ana, hora(16), hora(17), nombre="Futuro", recordatorios=1)

    tarea = _tarea(await _ver(conn, hora(11).astimezone(UTC)), "confirmar")

    assert tarea["cantidad"] == 1
    assert [d["customer_name"] for d in tarea["destinatarios"]] == ["Futuro"]


async def test_sin_confirmar_no_lista_a_quien_pidio_cambiar_el_horario():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    pidio = conn.turno(ana, hora(15), hora(16), nombre="Pidió cambio", recordatorios=1)
    pidio["propuesto_inicio"], pidio["propuesto_fin"] = hora(17), hora(18)
    conn.turno(ana, hora(16), hora(17), nombre="Falta", recordatorios=1)

    tarea = _tarea(await _ver(conn), "confirmar")

    assert (tarea["cantidad"], [d["customer_name"] for d in tarea["destinatarios"]]) == (1, ["Falta"])


async def test_sin_nadie_por_confirmar_no_hay_tarea_y_la_de_recuperar_ocupa_el_lugar():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(9), hora(10), recordatorios=1)
    conn.en_espera()
    conn.por_aprobar = {"turnos_nuevos": 1, "cambios": 0, "vence_at": hora(20)}
    _atrasada(conn, "Julia", cada=10, hace=40)

    cuerpo = await _ver(conn, hora(11))

    assert _tipos(cuerpo) == ["aprobar", "hueco", "recuperar"]
    assert cuerpo["titular"]["turnos"] == 1


def _atrasada(conn, nombre, cada, hace, **datos):
    """Tres visitas separadas `cada` días, la última hace `hace` días."""
    return conn.cliente(nombre, _hace(hace + 2 * cada), _hace(hace + cada), _hace(hace), **datos)


async def test_se_recupera_a_la_persona_mas_atrasada():
    conn = ConnHoy()
    conn.profesional("Ana", (9, 18))
    _atrasada(conn, "Un poco", cada=10, hace=20)
    julia = _atrasada(conn, "Julia", cada=35, hace=140)
    _atrasada(conn, "Al día", cada=10, hace=15)

    tarea = _tarea(await _ver(conn), "recuperar")

    assert tarea == {
        "tipo": "recuperar",
        "cantidad": 1,
        "destinatarios": [
            {
                "end_customer_id": julia,
                "customer_name": "Julia",
                "ultima_visita": LUNES - timedelta(days=140),
                "dias_desde_ultima": 140,
                "intervalo_dias": 35,
                "enviado": False,
                "enviado_at": None,
            }
        ],
    }


async def test_los_bordes_de_para_recuperar():
    justo, pasada, dos_visitas, con_turno = ConnHoy(), ConnHoy(), ConnHoy(), ConnHoy()
    _atrasada(justo, "Justo", cada=10, hace=15)  # exactamente 1,5 veces: todavía no
    _atrasada(pasada, "Pasada", cada=10, hace=16)
    dos_visitas.cliente("Dos visitas", _hace(100), _hace(90))
    ficha = _atrasada(con_turno, "Con turno", cada=10, hace=40)
    futuro = hora(10, 0, LUNES + timedelta(days=3))
    con_turno.historial.append(
        {"end_customer_id": ficha, "inicio": futuro, "fin": futuro, "status": "confirmed", "pending_expires_at": None}
    )

    resultados = [_tipos(await _ver(c)) for c in (justo, pasada, dos_visitas, con_turno)]

    assert resultados == [[], ["recuperar"], [], []]


async def test_dos_turnos_el_mismo_dia_son_una_sola_visita():
    conn = ConnHoy()
    conn.cliente("Dos el mismo día", _hace(60, 10), _hace(60, 23), _hace(40))
    assert _tipos(await _ver(conn)) == []


async def test_a_quien_ya_se_le_escribio_hoy_queda_marcada():
    conn = ConnHoy()
    _atrasada(conn, "Otra mucho más atrasada", cada=10, hace=200)
    _atrasada(conn, "Escrita hoy", cada=10, hace=20, enviado_at=hora(9).astimezone(UTC))

    (destinatario,) = _tarea(await _ver(conn), "recuperar")["destinatarios"]

    assert (destinatario["customer_name"], destinatario["enviado"], destinatario["enviado_at"]) == (
        "Escrita hoy",
        True,
        hora(9),
    )


async def test_a_quien_se_le_escribio_antes_y_no_volvio_no_se_repite():
    conn = ConnHoy()
    _atrasada(conn, "Escrita hace una semana", cada=10, hace=200, enviado_at=_hace(7))
    # Le escribieron antes de su última visita: aquel mensaje ya no cuenta.
    _atrasada(conn, "Volvió y se atrasó de nuevo", cada=10, hace=20, enviado_at=_hace(100))

    (destinatario,) = _tarea(await _ver(conn), "recuperar")["destinatarios"]

    assert (destinatario["customer_name"], destinatario["enviado"]) == ("Volvió y se atrasó de nuevo", False)


async def test_se_devuelven_como_mucho_tres_en_orden_y_no_se_busca_a_quien_recuperar():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(16), hora(17), recordatorios=1)
    conn.en_espera()
    conn.por_aprobar = {"turnos_nuevos": 1, "cambios": 0, "vence_at": hora(20)}
    _atrasada(conn, "Julia", cada=10, hace=40)

    cuerpo = await _ver(conn)

    assert _tipos(cuerpo) == ["aprobar", "hueco", "confirmar"]
    assert h.SQL_CANDIDATOS_A_RECUPERAR not in conn.sentencias()


async def test_las_tareas_vacias_se_omiten_y_la_de_recuperar_ocupa_el_lugar():
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(16), hora(17), recordatorios=1)
    _atrasada(conn, "Julia", cada=10, hace=40)

    assert _tipos(await _ver(conn)) == ["confirmar", "recuperar"]


# --- consultas -----------------------------------------------------------------------------------------------------


def _cargado(cantidad):
    conn = ConnHoy()
    for i in range(cantidad):
        profesional = conn.profesional(f"Profesional {i}", (9, 18))
        conn.turno(profesional, hora(10), hora(11), recordatorios=1)
        conn.en_espera(f"Espera {i}")
        _atrasada(conn, f"Cliente {i}", cada=10, hace=40)
    return conn


async def test_las_consultas_no_crecen_con_el_volumen():
    uno, muchos = _cargado(1), _cargado(12)
    sin_tareas_previas = [ConnHoy(), ConnHoy()]
    for conn, cantidad in zip(sin_tareas_previas, (1, 30), strict=True):
        for i in range(cantidad):
            _atrasada(conn, f"Cliente {i}", cada=10, hace=40)

    for conn in (uno, muchos, *sin_tareas_previas):
        await _ver(conn)

    assert len(uno.ejecutado) == len(muchos.ejecutado)
    pocos, varios = sin_tareas_previas
    assert len(pocos.ejecutado) == len(varios.ejecutado)
    assert SQL_TURNOS_DE_CLIENTES in varios.sentencias()


# --- HTTP ---------------------------------------------------------------------------------------------------------


class _Reloj(datetime):
    @classmethod
    def now(cls, tz=None):
        return AHORA.astimezone(tz)


async def test_el_endpoint_responde_en_la_zona_del_negocio_sin_telefonos(monkeypatch):
    monkeypatch.setattr(rutas_hoy, "datetime", _Reloj)
    conn = ConnHoy()
    ana = conn.profesional("Ana", (9, 18))
    conn.turno(ana, hora(16), hora(17), recordatorios=1, ultimo_recordatorio=hora(8).astimezone(UTC))
    conn.por_aprobar = {"turnos_nuevos": 1, "cambios": 0, "vence_at": hora(20).astimezone(UTC)}
    app, headers = armar(conn, permisos=("view_bookings",))

    r = await http(app).get("/hoy", headers=headers)

    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["dia"] == "2030-03-04"
    assert cuerpo["zona_horaria"] == "America/Argentina/Buenos_Aires"
    assert cuerpo["apertura"] == "2030-03-04T09:00:00-03:00"
    assert [t["tipo"] for t in cuerpo["tareas"]] == ["aprobar", "confirmar"]
    assert cuerpo["tareas"][0]["vence_at"] == "2030-03-04T20:00:00-03:00"
    assert cuerpo["tareas"][1]["destinatarios"][0]["start_at"] == "2030-03-04T16:00:00-03:00"
    assert "phone" not in r.text and "telefono" not in r.text


async def test_sin_view_bookings_es_403_y_no_se_consulta_nada():
    conn = ConnHoy()
    app, headers = armar(conn, permisos=("approve_bookings",))
    r = await http(app).get("/hoy", headers=headers)
    assert r.status_code == 403
    assert h.SQL_TURNOS_DE_HOY not in conn.sentencias() and h.SQL_POR_APROBAR not in conn.sentencias()


async def test_sin_sesion_es_401():
    app, _ = armar(ConnHoy())
    assert (await http(app).get("/hoy")).status_code == 401
