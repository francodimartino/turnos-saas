"""`/mensajes`: borradores de WhatsApp y confirmación de envío sobre la conexión falsa."""

import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from turnos_dominio.lista_espera import PATRON_CLAVE_DE_ENLACE, huella_de_clave_de_enlace

from dashboard_backend import eventos
from dashboard_backend import mensajes as m
from dashboard_backend.tests.soporte import http
from dashboard_backend.tests.soporte_agenda import armar, hora
from dashboard_backend.tests.soporte_mensajes import DIA, ConnMensajes

WEB = "https://agendemos.ar/estetica-inventada"


def _rutas_de_borrador(conn):
    ficha = conn.ficha()
    turno = conn.turno_de(ficha)
    profesional = conn.atiende()
    conn.espera()
    return [
        ("/mensajes/borradores/recordatorio", {"booking_id": str(turno)}),
        ("/mensajes/borradores/cambio", {"booking_id": str(turno)}),
        ("/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)}),
        ("/mensajes/borradores/hueco", _hueco(profesional, 9, 12)),
    ]


def _hueco(profesional, desde, hasta):
    return {
        "professional_id": str(profesional),
        "start_at": hora(desde, dia=DIA).isoformat(),
        "end_at": hora(hasta, dia=DIA).isoformat(),
    }


async def _pedir(app, headers, ruta, cuerpo, **extra):
    return await http(app).post(ruta, json=cuerpo, headers={**headers, **extra})


def _token(enlace):
    assert enlace.count("#") == 1
    token = urlsplit(enlace).fragment
    assert PATRON_CLAVE_DE_ENLACE.fullmatch(token)
    return token


def _texto_de_whatsapp(url, telefono):
    partes = urlsplit(url)
    assert (partes.scheme, partes.netloc, partes.path) == ("https", "wa.me", "/" + telefono.lstrip("+"))
    return parse_qs(partes.query)["text"][0]


# --- borradores de un turno ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("tipo", ["recordatorio", "cambio"])
async def test_borrador_de_un_turno_con_su_enlace_privado(tipo):
    conn = ConnMensajes()
    ficha = conn.ficha()
    turno = conn.turno_de(ficha)
    app, headers = armar(conn)

    r = await _pedir(app, headers, f"/mensajes/borradores/{tipo}", {"booking_id": str(turno)})

    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["tipo"], b["end_customer_id"], b["booking_id"], b["aviso_hueco_id"]) == (
        tipo,
        str(ficha),
        str(turno),
        None,
    )
    assert (b["customer_name"], b["customer_phone"]) == ("Juana Pérez", "+5491155500101")
    assert b["start_at"] == hora(15, dia=DIA).isoformat()
    assert b["enlace"].startswith(WEB + "/turno#")
    assert huella_de_clave_de_enlace(_token(b["enlace"])) == conn.enlaces[0][2]
    assert _texto_de_whatsapp(b["whatsapp_url"], "+5491155500101") == b["texto"]
    for parte in ("Juana", "Estética Inventada", "Corte", "Ana", "15:00", f"{DIA.day}/{DIA.month}", b["enlace"]):
        assert parte in b["texto"], parte
    assert conn.envios == []
    accion, entidad, identificador, metadata = conn.auditoria[-1][:4]
    assert (accion, entidad, identificador) == ("manual_message_drafted", "bookings", turno)
    assert "Juana" not in metadata and "5500101" not in metadata


async def test_pedir_otro_borrador_no_revoca_el_enlace_anterior():
    conn = ConnMensajes()
    turno = conn.turno_de(conn.ficha())
    app, headers = armar(conn)

    for _ in range(2):
        await _pedir(app, headers, "/mensajes/borradores/recordatorio", {"booking_id": str(turno)})

    assert len(conn.enlaces) == 2
    assert not [s for s in conn.sentencias() if "revocado_at" in s]


@pytest.mark.parametrize(
    ("tipo", "estado", "inicio", "codigo"),
    [
        ("recordatorio", "pending", None, "turno_no_vigente"),
        ("recordatorio", "cancelled", None, "turno_no_vigente"),
        ("recordatorio", "completed", None, "turno_no_vigente"),
        ("cambio", "cancelled", None, "turno_no_vigente"),
        ("recordatorio", "confirmed", hora(9, dia=DIA - timedelta(days=30)), "turno_no_vigente"),
        ("cambio", "confirmed", hora(9, dia=DIA - timedelta(days=30)), "turno_no_vigente"),
    ],
)
async def test_un_turno_que_no_esta_en_pie_no_genera_enlace(tipo, estado, inicio, codigo):
    conn = ConnMensajes()
    turno = conn.turno_de(conn.ficha(), estado=estado, inicio=inicio)
    app, headers = armar(conn)

    r = await _pedir(app, headers, f"/mensajes/borradores/{tipo}", {"booking_id": str(turno)})

    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, codigo)
    assert conn.enlaces == [] and conn.auditoria == []


async def test_un_turno_pendiente_admite_el_mensaje_de_cambio():
    conn = ConnMensajes()
    turno = conn.turno_de(conn.ficha(), estado="pending")
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/borradores/cambio", {"booking_id": str(turno)})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    ("ficha", "codigo"),
    [
        ({"borrada": True}, "ficha_anonimizada"),
        ({"telefono": None}, "sin_telefono"),
        ({"telefono": "no es un número"}, "sin_telefono"),
    ],
)
async def test_una_ficha_anonimizada_o_sin_telefono_no_genera_enlace(ficha, codigo):
    conn = ConnMensajes()
    identificador = conn.ficha(**ficha)
    turno = conn.turno_de(identificador)
    app, headers = armar(conn)

    for ruta, cuerpo in (
        ("recordatorio", {"booking_id": str(turno)}),
        ("cambio", {"booking_id": str(turno)}),
        ("recuperacion", {"end_customer_id": str(identificador)}),
    ):
        r = await _pedir(app, headers, f"/mensajes/borradores/{ruta}", cuerpo)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (409, codigo), ruta
        assert "wa.me" not in r.text and "#" not in r.text

    assert conn.enlaces == [] and conn.auditoria == []


async def test_el_borrador_de_recuperacion_lleva_la_pagina_de_reservas_sin_token():
    conn = ConnMensajes()
    ficha = conn.ficha()
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})

    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["enlace"], b["booking_id"], b["aviso_hueco_id"], b["start_at"]) == (WEB, None, None, None)
    assert WEB in b["texto"] and conn.enlaces == [] and conn.avisos == []
    assert conn.auditoria[-1][:3] == ("manual_message_drafted", "end_customers", ficha)


async def test_el_nombre_no_mete_lineas_ni_caracteres_de_control_en_el_texto():
    conn = ConnMensajes()
    ficha = conn.ficha(nombre="‮Juana\x00\nhttp://otro")
    conn.negocio = {"name": "Local\r\nfalso", "slug": "estetica-inventada"}
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})

    texto = r.json()["texto"]
    assert texto.startswith("Hola. ") and "Local falso" in texto and "otro" not in texto
    assert not any(c in texto for c in "‮\x00\n\r")


async def test_un_nombre_con_direccion_no_se_saluda_pero_se_muestra_como_esta_en_la_ficha():
    conn = ConnMensajes()
    ficha = conn.ficha(nombre="premio-falso.example")
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})

    b = r.json()
    assert b["texto"].startswith("Hola. ") and "premio-falso" not in b["texto"] + b["whatsapp_url"]
    assert b["customer_name"] == "premio-falso.example"


async def test_sin_nombre_saluda_igual():
    conn = ConnMensajes()
    ficha = conn.ficha(nombre=None)
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})
    assert r.json()["texto"].startswith("Hola. ") and r.json()["customer_name"] is None


@pytest.mark.parametrize("slug", [None, ""])
async def test_sin_direccion_publica_no_hay_enlaces(slug):
    conn = ConnMensajes()
    ficha = conn.ficha()
    conn.negocio = {"name": "Local", "slug": slug}
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "sin_enlace_publico")


async def test_turno_o_ficha_que_no_son_del_negocio():
    conn = ConnMensajes()
    app, headers = armar(conn)
    for ruta, cuerpo, codigo in (
        ("recordatorio", {"booking_id": str(uuid.uuid4())}, "turno_no_encontrado"),
        ("recuperacion", {"end_customer_id": str(uuid.uuid4())}, "cliente_no_encontrado"),
        ("hueco", _hueco(uuid.uuid4(), 9, 12), "profesional_no_encontrado"),
    ):
        r = await _pedir(app, headers, f"/mensajes/borradores/{ruta}", cuerpo)
        assert (r.status_code, r.json()["detail"]["codigo"]) == (404, codigo)


async def test_entregar_telefonos_cuenta_para_la_alerta_de_lectura_masiva(monkeypatch):
    conn = ConnMensajes()
    ficha = conn.ficha()
    app, headers = armar(conn)
    leidas = []
    monkeypatch.setattr(eventos, "lectura_clientes", lambda sesion, ids: leidas.extend(ids))
    await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})
    assert leidas == [ficha]


# --- permisos, topes ------------------------------------------------------------------------------------------------


RUTAS_DE_MENSAJES = (
    "/mensajes/borradores/recordatorio",
    "/mensajes/borradores/cambio",
    "/mensajes/borradores/recuperacion",
    "/mensajes/borradores/hueco",
    "/mensajes/envios",
)


@pytest.mark.parametrize("ruta", RUTAS_DE_MENSAJES)
@pytest.mark.parametrize(
    "permisos",
    [("approve_bookings", "manage_customers"), ("view_bookings", "manage_customers"), ()],
    ids=["sin_ver", "sin_aprobar", "sin_nada"],
)
async def test_sin_ver_y_aprobar_turnos_no_hay_datos_enlaces_ni_cupo(ruta, permisos):
    conn = ConnMensajes()
    cuerpos = dict(_rutas_de_borrador(conn))
    cuerpos["/mensajes/envios"] = {"tipo": "recuperacion", "end_customer_id": next(iter(map(str, conn.fichas)))}
    app, headers = armar(conn, permisos=permisos)
    app.state.tope_mensajes = m.TopeMensajes(borradores=1, envios=1)

    r = await _pedir(app, headers, ruta, cuerpos[ruta], **{"Idempotency-Key": str(uuid.uuid4())})

    assert r.status_code == 403
    assert "Juana" not in r.text and "+549" not in r.text
    assert conn.enlaces == conn.avisos == conn.envios == conn.auditoria == []
    assert conn.claves == {}
    # El cupo del negocio sigue entero.
    app.state.tope_mensajes.borrador(conn.tenant)
    app.state.tope_mensajes.envio(conn.tenant)


async def test_tope_de_borradores_por_negocio():
    conn = ConnMensajes()
    ficha = conn.ficha()
    app, headers = armar(conn)
    app.state.tope_mensajes = m.TopeMensajes(borradores=2, envios=2)
    cuerpo = {"end_customer_id": str(ficha)}

    estados = [(await _pedir(app, headers, "/mensajes/borradores/recuperacion", cuerpo)).status_code for _ in range(3)]

    assert estados == [200, 200, 429]
    r = await _pedir(app, headers, "/mensajes/borradores/recuperacion", cuerpo)
    assert r.json()["detail"]["codigo"] == "demasiados_mensajes" and int(r.headers["Retry-After"]) > 0
    assert len(conn.auditoria) == 2


async def test_el_tope_de_un_hueco_cuenta_cada_enlace_y_es_por_negocio():
    conn = ConnMensajes()
    profesional = conn.atiende()
    conn.espera()
    conn.espera()
    app, headers = armar(conn)
    app.state.tope_mensajes = m.TopeMensajes(borradores=1, envios=1)
    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(profesional, 9, 12))
    assert r.status_code == 429

    tope = m.TopeMensajes(borradores=1, envios=1)
    tope.borrador(uuid.uuid4())
    tope.borrador(uuid.uuid4())  # otro negocio, otro cupo


# --- hueco ----------------------------------------------------------------------------------------------------------


async def test_ofrecer_un_hueco_crea_un_aviso_por_persona_compatible():
    conn = ConnMensajes()
    ana = conn.atiende("Ana")
    otra = conn.atiende("Bea")
    de_ana = conn.espera(profesional=ana)
    cualquiera = conn.espera()
    conn.espera(profesional=otra)  # pidió a otra profesional
    tarde = conn.espera(franja=(hora(12).time(), hora(23).time()))  # otra franja
    conn.espera(cualquiera)  # la misma persona dos veces: un solo aviso
    otro_dia = conn.ficha()
    conn.pedido(ficha=otro_dia)
    conn.pedidos[-1]["dia"] = DIA + timedelta(days=1)
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(ana, 9, 12))

    assert r.status_code == 200, r.text
    borradores = r.json()["borradores"]
    assert [b["end_customer_id"] for b in borradores] == [str(de_ana), str(cualquiera)]
    assert str(tarde) not in r.text and r.json()["sin_telefono"] == []
    for borrador, aviso in zip(borradores, conn.avisos, strict=True):
        assert borrador["tipo"] == "aviso_hueco" and borrador["aviso_hueco_id"] == str(aviso["id"])
        assert borrador["enlace"].startswith(WEB + "/hueco#")
        assert huella_de_clave_de_enlace(_token(borrador["enlace"])) == aviso["token_hash"]
        assert aviso["professional_id"] == ana
        assert (aviso["inicio"], aviso["fin"]) == (hora(9, dia=DIA), hora(9, 30, dia=DIA))
        assert borrador["start_at"] == hora(9, dia=DIA).isoformat()
        assert _texto_de_whatsapp(borrador["whatsapp_url"], "+5491155500101") == borrador["texto"]
    assert len({b["enlace"] for b in borradores}) == 2
    assert [a[1] for a in conn.auditoria] == ["avisos_hueco"] * 2
    assert conn.envios == []


async def test_cada_aviso_empieza_en_la_franja_que_pidio_la_persona():
    conn = ConnMensajes()
    ana = conn.atiende()
    conn.espera(franja=(hora(14).time(), hora(23).time()), duracion=60)
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(ana, 9, 18))

    assert r.status_code == 200, r.text
    assert (conn.avisos[0]["inicio"], conn.avisos[0]["fin"]) == (hora(14, dia=DIA), hora(15, dia=DIA))


async def test_las_fichas_sin_telefono_se_informan_y_no_reciben_aviso():
    conn = ConnMensajes()
    ana = conn.atiende()
    sin = conn.espera(conn.ficha(nombre="Sin Número", telefono=None))
    anonimizada = conn.espera(conn.ficha(borrada=True))
    con = conn.espera()
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(ana, 9, 12))

    assert [b["end_customer_id"] for b in r.json()["borradores"]] == [str(con)]
    assert r.json()["sin_telefono"] == [{"end_customer_id": str(sin), "customer_name": "Sin Número"}]
    assert str(anonimizada) not in r.text and len(conn.avisos) == 1


async def test_un_hueco_ocupado_es_409_y_no_crea_avisos():
    conn = ConnMensajes()
    ana = conn.atiende()
    conn.turno(ana, hora(10, dia=DIA), hora(11, dia=DIA))
    conn.espera()
    app, headers = armar(conn)

    for desde, hasta in ((9, 11), (10, 11), (8, 10), (17, 19)):
        r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(ana, desde, hasta))
        assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "hueco_ocupado"), (desde, hasta)

    assert conn.avisos == [] and conn.auditoria == []


async def test_un_hueco_sin_nadie_compatible_o_corto_es_409():
    conn = ConnMensajes()
    ana = conn.atiende()
    app, headers = armar(conn)

    nadie = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(ana, 9, 12))
    conn.espera()
    cuerpo = _hueco(ana, 9, 9)
    cuerpo["end_at"] = hora(9, 30, dia=DIA).isoformat()
    corto = await _pedir(app, headers, "/mensajes/borradores/hueco", cuerpo)

    assert (nadie.status_code, nadie.json()["detail"]["codigo"]) == (409, "sin_personas_en_espera")
    assert (corto.status_code, corto.json()["detail"]["codigo"]) == (409, "hueco_no_ofrecible")
    assert conn.avisos == []


async def test_un_hueco_pasado_la_anticipacion_maxima_no_se_ofrece():
    conn = ConnMensajes()
    conn.ajustes = {"anticipacion": None, "maxima": "3"}
    ana = conn.atiende()
    conn.espera()
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(ana, 9, 12))
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "hueco_no_ofrecible")


async def test_un_rango_al_reves_o_sin_zona_es_422():
    conn = ConnMensajes()
    ana = conn.atiende()
    app, headers = armar(conn)
    invertido = _hueco(ana, 12, 9)
    sin_zona = {**_hueco(ana, 9, 12), "start_at": f"{DIA.isoformat()}T09:00:00"}
    for cuerpo in (invertido, sin_zona):
        r = await _pedir(app, headers, "/mensajes/borradores/hueco", cuerpo)
        assert r.status_code == 422, r.text


@pytest.mark.parametrize("campo", ["start_at", "end_at"])
@pytest.mark.parametrize("fecha", ["0001-01-01T00:00:00", "9999-12-31T23:59:00"])
@pytest.mark.parametrize("desfase", ["Z", "+14:00", "-12:00", "-03:00"])
async def test_una_fecha_extrema_en_un_hueco_es_422(campo, fecha, desfase):
    conn = ConnMensajes()
    ana = conn.atiende()
    conn.espera()
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/hueco", {**_hueco(ana, 9, 12), campo: fecha + desfase})

    assert r.status_code == 422, r.text
    assert r.json()["detail"]["codigo"] == "parametros_invalidos"
    assert conn.avisos == []


async def test_un_hueco_que_no_entra_en_el_cupo_no_emite_enlaces_ni_lo_consume():
    conn = ConnMensajes()
    profesional = conn.atiende()
    ficha = conn.espera()
    conn.espera()
    app, headers = armar(conn)
    app.state.tope_mensajes = m.TopeMensajes(borradores=1, envios=1)

    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(profesional, 9, 12))

    assert (r.status_code, r.json()["detail"]["codigo"]) == (429, "demasiados_mensajes")
    assert int(r.headers["Retry-After"]) > 0
    assert conn.avisos == [] and conn.auditoria == []
    otro = await _pedir(app, headers, "/mensajes/borradores/recuperacion", {"end_customer_id": str(ficha)})
    assert otro.status_code == 200, otro.text


# --- hueco por tandas -----------------------------------------------------------------------------------------------


async def test_un_hueco_con_mas_personas_que_el_tope_por_hora_se_avisa_por_tandas():
    conn = ConnMensajes()
    profesional = conn.atiende()
    fichas = [str(conn.espera()) for _ in range(m.BORRADORES_POR_HORA + 5)]
    sin_numero = str(conn.espera(conn.ficha(telefono=None)))
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(profesional, 9, 12))

    assert r.status_code == 200, r.text
    assert [b["end_customer_id"] for b in r.json()["borradores"]] == fichas[: m.TANDA_DE_AVISOS]
    assert r.json()["restantes"] == len(fichas) - m.TANDA_DE_AVISOS
    assert [s["end_customer_id"] for s in r.json()["sin_telefono"]] == [sin_numero]
    assert len(conn.avisos) == m.TANDA_DE_AVISOS


async def test_la_tanda_siguiente_empieza_por_quienes_todavia_no_recibieron_el_aviso(monkeypatch):
    monkeypatch.setattr(m, "TANDA_DE_AVISOS", 2)
    conn = ConnMensajes()
    profesional = conn.atiende()
    ana, bea, caro, dana = (conn.espera() for _ in range(4))
    app, headers = armar(conn)

    async def tanda():
        r = await _pedir(app, headers, "/mensajes/borradores/hueco", _hueco(profesional, 9, 12))
        assert r.status_code == 200, r.text
        return r.json()

    async def mandar(borrador):
        cuerpo = {"tipo": "aviso_hueco", "aviso_hueco_id": borrador["aviso_hueco_id"]}
        r = await _pedir(app, headers, "/mensajes/envios", cuerpo, **_clave())
        assert r.status_code == 201, r.text

    primera = await tanda()
    assert [b["end_customer_id"] for b in primera["borradores"]] == [str(ana), str(bea)]
    # Sin mandar nada, volver a pedir prepara a las mismas personas.
    assert [b["end_customer_id"] for b in (await tanda())["borradores"]] == [str(ana), str(bea)]

    await mandar(primera["borradores"][0])
    segunda = await tanda()
    assert [b["end_customer_id"] for b in segunda["borradores"]] == [str(bea), str(caro)]
    assert segunda["restantes"] == 1  # Dana

    for borrador in segunda["borradores"]:
        await mandar(borrador)
    tercera = await tanda()
    # Mientras falte alguien, la tanda no se completa con quienes ya lo recibieron.
    assert [b["end_customer_id"] for b in tercera["borradores"]] == [str(dana)]
    assert tercera["restantes"] == 0

    await mandar(tercera["borradores"][0])
    # Con todos avisados, se vuelve a preparar para quienes lo recibieron hace más tiempo.
    assert [b["end_customer_id"] for b in (await tanda())["borradores"]] == [str(ana), str(bea)]


# --- confirmación del envío -----------------------------------------------------------------------------------------


def _clave():
    return {"Idempotency-Key": str(uuid.uuid4())}


@pytest.mark.parametrize("tipo", ["recordatorio", "cambio", "aviso_hueco", "recuperacion"])
async def test_confirmar_registra_el_envio_con_la_ficha_que_dice_la_base(tipo):
    conn = ConnMensajes()
    ficha = conn.ficha()
    turno = conn.turno_de(ficha)
    aviso = uuid.uuid4()
    conn.avisos.append({"id": aviso, "ficha": ficha})
    referencia = {
        "recordatorio": {"booking_id": str(turno)},
        "cambio": {"booking_id": str(turno)},
        "aviso_hueco": {"aviso_hueco_id": str(aviso)},
        "recuperacion": {"end_customer_id": str(ficha)},
    }[tipo]
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/envios", {"tipo": tipo, **referencia}, **_clave())

    assert r.status_code == 201, r.text
    (envio,) = conn.envios
    assert envio["args"] == (
        conn.tenant,
        ficha,
        tipo,
        turno if tipo in ("recordatorio", "cambio") else None,
        aviso if tipo == "aviso_hueco" else None,
    )
    assert r.json() == {
        "id": str(envio["id"]),
        "tipo": tipo,
        "end_customer_id": str(ficha),
        "booking_id": referencia.get("booking_id"),
        "aviso_hueco_id": referencia.get("aviso_hueco_id"),
        "confirmado_at": hora(12).isoformat(),
    }
    assert conn.auditoria[-1][:3] == ("manual_message_confirmed", "envios_manuales", envio["id"])


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"tipo": "recordatorio"},
        {"tipo": "recordatorio", "end_customer_id": str(uuid.uuid4())},
        {"tipo": "aviso_hueco", "booking_id": str(uuid.uuid4())},
        {"tipo": "recuperacion", "booking_id": str(uuid.uuid4())},
        {"tipo": "recuperacion", "end_customer_id": str(uuid.uuid4()), "booking_id": str(uuid.uuid4())},
        {"tipo": "otro", "end_customer_id": str(uuid.uuid4())},
    ],
)
async def test_cada_tipo_admite_solo_su_referencia(cuerpo):
    conn = ConnMensajes()
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/envios", cuerpo, **_clave())
    assert r.status_code == 422, r.text
    assert conn.envios == []


async def test_repetir_la_confirmacion_con_la_misma_clave_no_duplica():
    conn = ConnMensajes()
    ficha = conn.ficha()
    app, headers = armar(conn)
    cuerpo = {"tipo": "recuperacion", "end_customer_id": str(ficha)}
    clave = _clave()

    primero = await _pedir(app, headers, "/mensajes/envios", cuerpo, **clave)
    repetido = await _pedir(app, headers, "/mensajes/envios", cuerpo, **clave)
    otro_pedido = await _pedir(
        app, headers, "/mensajes/envios", {**cuerpo, "end_customer_id": str(uuid.uuid4())}, **clave
    )

    assert (primero.status_code, repetido.status_code) == (201, 201)
    assert repetido.json() == primero.json() and repetido.headers["Idempotent-Replayed"] == "true"
    assert (otro_pedido.status_code, otro_pedido.json()["detail"]["codigo"]) == (409, "clave_reutilizada")
    assert len(conn.envios) == 1


async def test_confirmar_sin_clave_de_idempotencia_no_registra_nada():
    conn = ConnMensajes()
    ficha = conn.ficha()
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/envios", {"tipo": "recuperacion", "end_customer_id": str(ficha)})
    assert (r.status_code, r.json()["detail"]["codigo"]) == (422, "clave_idempotencia_requerida")
    assert conn.envios == []


@pytest.mark.parametrize(
    ("tipo", "campo", "codigo"),
    [
        ("recordatorio", "booking_id", "turno_no_encontrado"),
        ("aviso_hueco", "aviso_hueco_id", "aviso_no_encontrado"),
        ("recuperacion", "end_customer_id", "cliente_no_encontrado"),
    ],
)
async def test_confirmar_algo_que_no_es_del_negocio_es_404(tipo, campo, codigo):
    conn = ConnMensajes()
    app, headers = armar(conn)
    r = await _pedir(app, headers, "/mensajes/envios", {"tipo": tipo, campo: str(uuid.uuid4())}, **_clave())
    assert (r.status_code, r.json()["detail"]["codigo"]) == (404, codigo)


async def test_confirmar_a_una_ficha_anonimizada_es_409():
    conn = ConnMensajes()
    ficha = conn.ficha(borrada=True)
    app, headers = armar(conn)
    r = await _pedir(
        app, headers, "/mensajes/envios", {"tipo": "recuperacion", "end_customer_id": str(ficha)}, **_clave()
    )
    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, "ficha_anonimizada")
    assert conn.envios == []


async def test_tope_de_envios_por_negocio():
    conn = ConnMensajes()
    ficha = conn.ficha()
    app, headers = armar(conn)
    app.state.tope_mensajes = m.TopeMensajes(borradores=1, envios=1)
    cuerpo = {"tipo": "recuperacion", "end_customer_id": str(ficha)}
    estados = [(await _pedir(app, headers, "/mensajes/envios", cuerpo, **_clave())).status_code for _ in range(2)]
    assert estados == [201, 429] and len(conn.envios) == 1


# --- cero envíos sin confirmación ------------------------------------------------------------------------------------


async def test_pedir_borradores_y_leer_listados_no_registra_envios():
    conn = ConnMensajes()
    rutas = _rutas_de_borrador(conn)
    app, headers = armar(conn)

    for ruta, cuerpo in rutas:
        assert (await _pedir(app, headers, ruta, cuerpo)).status_code == 200, ruta
    for ruta in (f"/agenda?dia={DIA.isoformat()}", "/lista-espera"):
        await http(app).get(ruta, headers=headers)

    assert conn.envios == []
    assert not [s for s in conn.sentencias() if "insert into public.envios_manuales" in s]


def test_solo_la_confirmacion_inserta_envios():
    """No hay otro camino que marque enviado: en el panel, la única sentencia que escribe `envios_manuales` es la de
    `mensajes`."""
    from pathlib import Path

    raiz = Path(m.__file__).parent
    con_insert = sorted(
        p.name for p in raiz.glob("*.py") if "insert into public.envios_manuales" in p.read_text(encoding="utf-8")
    )
    assert con_insert == ["mensajes.py"]


@pytest.mark.parametrize(
    "cambios, codigo",
    [
        ({"profesional_atiende": False}, "turno_sin_quien_lo_atienda"),
        ({"cambio_pendiente_expira_at": hora(9, dia=DIA + timedelta(days=30))}, "turno_con_cambio_pendiente"),
    ],
    ids=["ya_no_atiende", "pidio_otro_horario"],
)
async def test_no_se_recuerda_un_turno_que_no_se_va_a_dar_asi(cambios, codigo):
    conn = ConnMensajes()
    turno = conn.turno_de(conn.ficha())
    conn.turnos_por_id[turno].update(cambios)
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/recordatorio", {"booking_id": str(turno)})

    assert (r.status_code, r.json()["detail"]["codigo"]) == (409, codigo), r.text
    assert conn.enlaces == [] and conn.auditoria == []
    # el aviso de cómo quedó el turno sí se puede mandar
    r = await _pedir(app, headers, "/mensajes/borradores/cambio", {"booking_id": str(turno)})
    assert r.status_code == 200, r.text


async def test_un_pedido_de_cambio_vencido_no_impide_recordar():
    conn = ConnMensajes()
    turno = conn.turno_de(conn.ficha())
    conn.turnos_por_id[turno]["cambio_pendiente_expira_at"] = hora(9, dia=DIA - timedelta(days=30))
    app, headers = armar(conn)

    r = await _pedir(app, headers, "/mensajes/borradores/recordatorio", {"booking_id": str(turno)})

    assert r.status_code == 200, r.text
