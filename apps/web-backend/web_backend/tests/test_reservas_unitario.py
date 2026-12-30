"""Reservar y ver los turnos propios, con el doble en memoria de la base (el SQL real está en la integración)."""

import asyncio
import uuid
from datetime import timedelta

import pytest

from web_backend import cookie_sesion
from web_backend.politica import VERSION_POLITICA
from web_backend.reservas import NombreInvalido, hash_ip_reserva, limpiar_nombre
from web_backend.tests.soporte import (
    AHORA,
    CAMPOS_DE_TURNO_PROPIO,
    CLAVE_HMAC,
    ORIGEN,
    PROFESIONAL_1,
    PROFESIONAL_2,
    SERVICIO_1,
    SERVICIO_2,
    TENANT_A,
    TENANT_B,
    PoolFalso,
    app_de_prueba,
    config_prueba,
    http,
)

IP = "203.0.113.10"
EMAIL = "ana.perez@ejemplo.test"
OTRO_EMAIL = "beto.gomez@ejemplo.test"
NOMBRE = "Ana Pérez"
TELEFONO = "11 5555-0123"
TELEFONO_E164 = "+5491155550123"
LUNES_10 = "2026-11-09T10:00:00-03:00"  # una semana después del reloj de prueba (lunes 12:00 en Buenos Aires)
LUNES_11 = "2026-11-09T11:00:00-03:00"
LUNES_12 = "2026-11-09T12:00:00-03:00"


def _encabezados(ip: str = IP, **mas) -> dict:
    return {"Origin": ORIGEN, "CF-Connecting-IP": ip, **mas}


def _escenario(**config):
    """La app con un catálogo en cada negocio: el servicio 1 con el profesional 1 en A; el 2 con el 2 en B."""
    pool = PoolFalso()
    reservas = pool.conn.reservas
    reservas.agregar_pareja(TENANT_A, PROFESIONAL_1, SERVICIO_1, nombre_s="Corte", nombre_p="Ana")
    reservas.agregar_pareja(TENANT_B, PROFESIONAL_2, SERVICIO_2, nombre_s="Barba", nombre_p="Beto")
    app, _ = app_de_prueba(pool=pool, config=config_prueba(**config) if config else None)
    return app, pool


async def _entrar(app, slug="sol", email=EMAIL, tenant=TENANT_A, ip=IP) -> dict:
    """Abre una sesión por el acceso por código y devuelve el encabezado `Cookie`."""
    cliente = http(app)
    assert (
        await cliente.post(
            f"/negocios/{slug}/codigos", json={"email": email, "turnstile_token": "captcha"}, headers=_encabezados(ip)
        )
    ).status_code == 202
    codigo = app.state.cliente_email.ultimo_codigo()
    r = await cliente.post(
        f"/negocios/{slug}/sesion", json={"email": email, "codigo": codigo}, headers=_encabezados(ip)
    )
    assert r.status_code == 200
    token = r.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    return {"Cookie": f"{cookie_sesion.nombre(tenant)}={token}"}


def _cuerpo(**cambios) -> dict:
    base = {
        "servicio_id": str(SERVICIO_1),
        "profesional_id": str(PROFESIONAL_1),
        "inicio": LUNES_10,
        "nombre": NOMBRE,
        "telefono": TELEFONO,
        "acepta_politica": True,
        "version_politica": VERSION_POLITICA,
    }
    base.update(cambios)
    return {k: v for k, v in base.items() if v is not ...}


async def _reservar(app, cookie, slug="sol", ip=IP, **cambios):
    return await http(app).post(
        f"/negocios/{slug}/reservas", json=_cuerpo(**cambios), headers={**_encabezados(ip), **cookie}
    )


def _ficha(pool, email=EMAIL, tenant=TENANT_A):
    return pool.conn.reservas.ficha(pool.conn.acceso.fichas[(tenant, email)])


def _no_escribio_nada(pool, ficha_email=EMAIL):
    reservas = pool.conn.reservas
    ficha = _ficha(pool, ficha_email)
    assert reservas.bookings == [] and reservas.outbox == [] and reservas.reservas_ip == []
    assert ficha["politica_version"] is None and ficha["name"] is None and ficha["phone"] is None
    acciones = {a["accion"] for a in pool.conn.acceso.auditoria}
    assert not acciones & {"booking_created", "web_politica_aceptada", "web_ficha_completada"}


# --- Sesión -------------------------------------------------------------------------------------------------------


async def test_sin_sesion_no_se_reserva_y_se_borra_la_cookie():
    app, pool = _escenario()
    r = await _reservar(app, {})
    assert r.status_code == 401
    assert r.json()["detail"]["codigo"] == "sesion_invalida"
    assert "web_sesion_" in r.headers["set-cookie"] and "Max-Age=0" in r.headers["set-cookie"]
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.outbox == []


@pytest.mark.parametrize("cuerpo", [{}, {"servicio_id": "no es un id"}, {"inicio": 5, "otro": 1}, None])
async def test_sin_sesion_un_cuerpo_invalido_es_401_y_no_422(cuerpo):
    app, pool = _escenario()
    cliente = http(app)
    if cuerpo is None:
        r = await cliente.post("/negocios/sol/reservas", content=b"{no es json", headers=_encabezados())
    else:
        r = await cliente.post("/negocios/sol/reservas", json=cuerpo, headers=_encabezados())
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.outbox == []


async def test_con_sesion_un_cuerpo_invalido_es_422_parametros_invalidos():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await http(app).post("/negocios/sol/reservas", json={"inicio": 5}, headers={**_encabezados(), **cookie})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    _no_escribio_nada(pool)


async def test_una_sesion_revocada_no_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (
        await http(app).post("/negocios/sol/sesion/cerrar", headers={**_encabezados(), **cookie})
    ).status_code == 200
    r = await _reservar(app, cookie)
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    _no_escribio_nada(pool)


async def test_la_sesion_de_otro_negocio_no_vale_y_un_token_ajeno_tampoco():
    app, pool = _escenario()
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email=OTRO_EMAIL)
    token_b = cookie_b["Cookie"].split("=", 1)[1]
    # La cookie de B no es la de A: el negocio A no la ve. Y el token de B puesto en la cookie de A no existe en A.
    assert (await _reservar(app, cookie_b)).status_code == 401
    ajena = {"Cookie": f"{cookie_sesion.nombre(TENANT_A)}={token_b}"}
    assert (await _reservar(app, ajena)).status_code == 401
    assert (await http(app).get("/negocios/sol/mis-turnos", headers=ajena)).status_code == 401
    assert pool.conn.reservas.bookings == []


async def test_reservar_exige_el_origen_propio():
    app, _ = _escenario()
    cookie = await _entrar(app)
    r = await http(app).post("/negocios/sol/reservas", json=_cuerpo(), headers=cookie)
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "origen_no_permitido"


# --- Consentimiento ------------------------------------------------------------------------------------------------


async def test_sin_aceptar_la_politica_no_se_reserva_ni_se_escribe_nada():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, acepta_politica=False)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "consentimiento_requerido"
    _no_escribio_nada(pool)
    # Tampoco alcanza con mandar la versión sin aceptar.
    r = await _reservar(app, cookie, acepta_politica=...)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "consentimiento_requerido"
    _no_escribio_nada(pool)


@pytest.mark.parametrize("version", ["v-vieja", None])
async def test_con_una_version_vieja_de_la_politica_no_se_reserva_ni_se_escribe_nada(version):
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, version_politica=version if version else ...)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "politica_desactualizada"
    _no_escribio_nada(pool)


async def test_al_reservar_se_guarda_la_version_y_la_fecha_de_la_politica_en_la_ficha():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    ficha = _ficha(pool)
    assert ficha["politica_version"] == VERSION_POLITICA and ficha["politica_aceptada_at"] == AHORA


async def test_quien_ya_acepto_la_version_vigente_no_la_acepta_de_nuevo_ni_vuelve_a_dar_sus_datos():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    r = await _reservar(
        app, cookie, inicio=LUNES_11, acepta_politica=False, version_politica=..., nombre=..., telefono=...
    )
    assert r.status_code == 201
    acciones = [a["accion"] for a in pool.conn.acceso.auditoria]
    assert acciones.count("web_politica_aceptada") == 1


async def test_cuando_cambia_la_politica_se_vuelve_a_pedir_la_aceptacion():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    _ficha(pool)["politica_version"] = "una-version-anterior"
    r = await _reservar(app, cookie, inicio=LUNES_11, acepta_politica=False)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "consentimiento_requerido"
    assert (await _reservar(app, cookie, inicio=LUNES_11)).status_code == 201
    assert _ficha(pool)["politica_version"] == VERSION_POLITICA


async def test_quien_acepto_la_politica_provisoria_vuelve_a_ver_el_consentimiento():
    app, pool = _escenario()
    cookie = await _entrar(app)
    _ficha(pool)["politica_version"] = "provisoria-1"
    r = await _reservar(app, cookie, acepta_politica=False)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "consentimiento_requerido"
    assert (await _reservar(app, cookie)).status_code == 201
    assert _ficha(pool)["politica_version"] == VERSION_POLITICA


# --- La ficha y el teléfono ----------------------------------------------------------------------------------------


async def test_se_completan_nombre_y_telefono_en_e164_en_la_ficha_de_la_sesion():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie)
    assert r.status_code == 201
    ficha = _ficha(pool)
    assert (ficha["name"], ficha["phone"], ficha["email"]) == (NOMBRE, TELEFONO_E164, EMAIL)
    assert len(pool.conn.acceso.fichas) == 1  # no se creó otra ficha


async def test_el_telefono_de_otro_cliente_no_da_acceso_a_su_ficha():
    app, pool = _escenario()
    ajena = pool.conn.reservas.crear_ficha_ajena(TENANT_A, nombre="Beto Gómez", telefono=TELEFONO_E164)
    cookie = await _entrar(app)
    # Un turno de la otra persona, para comprobar que no aparece en lo de Ana.
    await _reservar(app, cookie, inicio=LUNES_12)
    pool.conn.reservas.bookings.append(_turno(ajena, AHORA + timedelta(days=8)))
    r = await _reservar(app, cookie, inicio=LUNES_10, telefono=TELEFONO_E164)
    assert r.status_code == 201
    propios = [b for b in pool.conn.reservas.bookings if b["end_customer_id"] == _ficha_id(pool)]
    assert len(propios) == 2 and all(b["end_customer_id"] != ajena for b in propios)
    otra = pool.conn.reservas.ficha(ajena)
    assert (otra["name"], otra["phone"], otra["politica_version"]) == ("Beto Gómez", TELEFONO_E164, None)
    mis = (await http(app).get("/negocios/sol/mis-turnos", headers=cookie)).json()["turnos"]
    assert len(mis) == 2 and "Beto" not in str(mis) and TELEFONO_E164 not in str(mis)
    assert "Beto" not in r.text and TELEFONO_E164 not in r.text


def _turno(ficha, inicio, *, status="confirmed") -> dict:
    return {
        "id": uuid.uuid4(),
        "tenant_id": TENANT_A,
        "end_customer_id": ficha,
        "service_id": SERVICIO_1,
        "professional_id": PROFESIONAL_1,
        "inicio": inicio,
        "fin": inicio + timedelta(minutes=30),
        "status": status,
        "pending_expires_at": None,
        "created_at": AHORA,
    }


def _ficha_id(pool, email=EMAIL, tenant=TENANT_A):
    return pool.conn.acceso.fichas[(tenant, email)]


async def test_los_datos_que_la_ficha_ya_tiene_no_se_pisan():
    app, pool = _escenario()
    cookie = await _entrar(app)
    _ficha(pool).update(name="Nombre guardado", phone="+5491100000000")
    assert (await _reservar(app, cookie, nombre="Otro nombre", telefono="11 4444-0000")).status_code == 201
    ficha = _ficha(pool)
    assert (ficha["name"], ficha["phone"]) == ("Nombre guardado", "+5491100000000")


@pytest.mark.parametrize("faltante", ["nombre", "telefono"])
async def test_sin_nombre_o_sin_telefono_en_la_ficha_ni_en_el_pedido_no_se_reserva(faltante):
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, **{faltante: ...})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "datos_requeridos"
    _no_escribio_nada(pool)


@pytest.mark.parametrize(
    ("campo", "valor", "codigo"),
    [
        ("telefono", "no es un teléfono", "telefono_invalido"),
        ("telefono", "123", "telefono_invalido"),
        ("nombre", "   ", "nombre_invalido"),
        ("nombre", "Ana\nPérez", "nombre_invalido"),
        ("nombre", "Ana\u202eetnaS", "nombre_invalido"),  # invierte el texto que se ve (bidi)
        ("nombre", "Ana\u2066Pérez", "nombre_invalido"),  # aislamiento bidi
        ("nombre", "Ana\x85Pérez", "nombre_invalido"),  # control C1
        ("nombre", "A\u2028B", "nombre_invalido"),  # separador de línea
        ("nombre", "A\u2029B", "nombre_invalido"),  # separador de párrafo
        ("nombre", "Ana\u200bPérez", "nombre_invalido"),  # ancho cero
        ("nombre", "\u200b", "nombre_invalido"),  # solo invisibles
        ("nombre", "\ufeff", "nombre_invalido"),
        ("nombre", "\u00a0\u3000", "nombre_invalido"),  # solo espacios raros
        ("nombre", "1234 -- '", "nombre_invalido"),  # ninguna letra
        ("nombre", "A" + "\u0301" * 20, "nombre_invalido"),  # marcas combinantes apiladas
        ("nombre", "Ana\ue000", "nombre_invalido"),  # uso privado
        ("inicio", "mañana a las diez", "inicio_invalido"),
        ("inicio", "2026-11-09T10:00:00", "inicio_invalido"),  # sin zona horaria
        ("inicio", "9999-12-31T23:59:59-03:00", "inicio_invalido"),  # su hora local no existe
    ],
)
async def test_los_datos_invalidos_son_422_con_su_codigo_y_no_se_repiten_en_la_respuesta(campo, valor, codigo):
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, **{campo: valor})
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == codigo
    assert not valor.strip() or valor.strip() not in r.text
    _no_escribio_nada(pool)


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("  Ana Pérez ", "Ana Pérez"),
        ("María José Núñez", "María José Núñez"),
        ("O'Brien", "O'Brien"),
        ("Jean-Luc", "Jean-Luc"),
        ("Zoe\u0308", "Zoë"),  # descompuesto: se guarda compuesto (NFC)
        ("李小龍", "李小龍"),
        ("Ana 2", "Ana 2"),
        ("A" + "\u0301" * 4, "Á\u0301\u0301\u0301"),  # tres marcas seguidas tras componer: el borde permitido
    ],
)
def test_los_nombres_reales_se_aceptan_y_se_guardan_normalizados(entrada, esperado):
    assert limpiar_nombre(entrada) == esperado


@pytest.mark.parametrize(
    "caracter",
    ["\u115f", "\u1160", "\u3164", "\uffa0", "\u034f", "\u17b4", "\u17b5", "\u180b", "\ufe0f", "\U000e0100", "\u2800"],
)
def test_los_rellenos_y_otros_caracteres_ignorables_se_rechazan_solos_o_dentro_del_nombre(caracter):
    for nombre in (caracter, caracter * 3, f"Ana{caracter}Pérez", f"{caracter}Ana"):
        with pytest.raises(NombreInvalido):
            limpiar_nombre(nombre)


def test_sin_nombre_no_hay_nada_que_limpiar():
    assert limpiar_nombre(None) is None


@pytest.mark.parametrize(
    "entrada",
    ["", "   ", "\t", "\u200b", "\ufeff", "\u202e", "123", "...", "A" + "\u0301" * 5, "Ana\ud800", "Ana\ue000"],
)
def test_un_nombre_vacio_invisible_o_sin_letras_se_rechaza(entrada):
    with pytest.raises(NombreInvalido):
        limpiar_nombre(entrada)


async def test_el_inicio_con_z_se_acepta_en_python_3_10():
    app, _ = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, inicio="2026-11-09T13:00:00Z")).status_code == 201


# --- El turno ------------------------------------------------------------------------------------------------------


async def test_en_modo_auto_el_turno_queda_confirmado_y_la_respuesta_trae_lo_minimo():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie)
    assert r.status_code == 201
    cuerpo = r.json()
    assert set(cuerpo) == {"id", "estado", "servicio", "profesional", "inicio", "fin", "vence_en"}
    assert (cuerpo["estado"], cuerpo["servicio"], cuerpo["profesional"], cuerpo["vence_en"]) == (
        "confirmed",
        "Corte",
        "Ana",
        None,
    )
    assert cuerpo["inicio"].startswith("2026-11-09T10:00:00") and cuerpo["fin"].startswith("2026-11-09T10:30:00")
    reserva = pool.conn.reservas.bookings[0]
    assert (reserva["status"], reserva["end_customer_id"], reserva["pending_expires_at"]) == (
        "confirmed",
        _ficha_id(pool),
        None,
    )


async def test_en_modo_aprobacion_el_turno_queda_pendiente_con_su_vencimiento():
    app, pool = _escenario()
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = "approval"
    cookie = await _entrar(app)
    r = await _reservar(app, cookie)
    assert r.status_code == 201 and r.json()["estado"] == "pending"
    reserva = pool.conn.reservas.bookings[0]
    assert reserva["status"] == "pending" and reserva["pending_expires_at"] == AHORA + timedelta(hours=24)
    assert r.json()["vence_en"] is not None
    assert [(f["destino"], f["template"]) for f in pool.conn.reservas.outbox] == [
        ("cliente", "reserva_pendiente"),
        ("negocio", "aviso_negocio_aprobacion"),
    ]


async def test_el_vencimiento_de_un_pendiente_no_pasa_del_inicio_del_turno():
    app, pool = _escenario()
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = "approval"
    pool.conn.reservas.settings[TENANT_A] = {"booking_approval_timeout_hours": "168"}
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, inicio="2026-11-02T16:00:00-03:00")).status_code == 201
    reserva = pool.conn.reservas.bookings[0]
    assert reserva["pending_expires_at"] == reserva["inicio"]


async def test_encola_el_aviso_al_cliente_y_al_negocio_y_no_envia_nada():
    app, pool = _escenario()
    cookie = await _entrar(app)
    enviados_antes = len(app.state.cliente_email.enviados)
    consultas_antes = len(app.state.turnstile.consultas)
    bitacora = pool.conn.bitacora
    marca = len(bitacora)
    r = await _reservar(app, cookie)
    assert r.status_code == 201
    reserva = pool.conn.reservas.bookings[0]
    outbox = pool.conn.reservas.outbox
    assert [(f["destino"], f["template"]) for f in outbox] == [
        ("cliente", "reserva_confirmada"),
        ("negocio", "aviso_negocio_reserva"),
        ("negocio", "sincronizacion_calendar"),
    ]
    for fila in outbox:
        assert fila["params"]["booking_id"] == str(reserva["id"]) and fila["tenant_id"] == TENANT_A
        assert fila["demora"] == 0  # el enviador lo envía enseguida
    assert outbox[0]["end_customer_id"] == _ficha_id(pool) and outbox[0]["channel"] == "email"
    # Ninguna llamada externa de envío: ni email, ni captcha, ni nada más que la base.
    assert len(app.state.cliente_email.enviados) == enviados_antes
    assert len(app.state.turnstile.consultas) == consultas_antes
    assert "email" not in bitacora[marca:] and "turnstile" not in bitacora[marca:]
    # Los avisos se encolaron antes del COMMIT de la misma transacción.
    sentencias = pool.conn.sentencias()
    encolados = [i for i, s in enumerate(sentencias) if "enqueue_notification" in s or "encolar_aviso_negocio" in s]
    assert len(encolados) == 3 and sentencias.index("COMMIT", encolados[-1]) > encolados[-1]
    assert sentencias[encolados[-1] :].count("BEGIN") == 0


async def test_una_reserva_confirmada_deja_la_sincronizacion_de_calendar_con_solo_el_id_del_turno():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    reserva = pool.conn.reservas.bookings[0]
    (fila,) = [f for f in pool.conn.reservas.outbox if f["template"] == "sincronizacion_calendar"]
    assert (fila["destino"], fila["tenant_id"], fila["end_customer_id"], fila["channel"]) == (
        "negocio",
        TENANT_A,
        None,
        None,
    )
    assert fila["params"] == {"booking_id": str(reserva["id"])} and fila["demora"] == 0


async def test_un_pedido_pendiente_de_aprobacion_no_encola_la_sincronizacion_de_calendar():
    app, pool = _escenario()
    pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]["modo"] = "approval"
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    assert "sincronizacion_calendar" not in str(pool.conn.reservas.outbox)


async def test_si_falla_encolar_la_sincronizacion_no_queda_ni_la_reserva_ni_los_avisos():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.plantillas_que_fallan.add("sincronizacion_calendar")
    marca = len(pool.conn.acceso.auditoria)
    r = await _reservar(app, cookie)
    assert r.status_code == 503, r.text
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.outbox == []
    assert len(pool.conn.acceso.auditoria) == marca


async def test_un_horario_ocupado_da_409_y_no_deja_nada_de_esa_reserva():
    app, pool = _escenario()
    ana = await _entrar(app)
    beto = await _entrar(app, email=OTRO_EMAIL)
    assert (await _reservar(app, ana)).status_code == 201
    asentado = (len(pool.conn.reservas.bookings), len(pool.conn.reservas.outbox), len(pool.conn.acceso.auditoria))
    r = await _reservar(app, beto)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert (
        len(pool.conn.reservas.bookings),
        len(pool.conn.reservas.outbox),
        len(pool.conn.acceso.auditoria),
    ) == asentado
    ficha_beto = _ficha(pool, OTRO_EMAIL)
    assert (ficha_beto["politica_version"], ficha_beto["name"], ficha_beto["phone"]) == (None, None, None)


async def test_un_choque_en_el_alta_tambien_es_horario_ocupado(monkeypatch):
    """Otra reserva toma el horario entre el chequeo de huecos y el alta: la base lo rechaza (23P01)."""
    from web_backend import reservas

    async def _sin_chequeo(*_args, **_kwargs):
        return None

    monkeypatch.setattr(reservas, "_exigir_horario_libre", _sin_chequeo)
    app, pool = _escenario()
    ana = await _entrar(app)
    beto = await _entrar(app, email=OTRO_EMAIL)
    assert (await _reservar(app, ana)).status_code == 201
    r = await _reservar(app, beto)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    assert len(pool.conn.reservas.bookings) == 1


async def test_reservar_sobre_un_pendiente_vencido_lo_libera_y_avisa_al_dueno_del_turno():
    app, pool = _escenario()
    ana = await _entrar(app)
    await _entrar(app, email=OTRO_EMAIL)
    # El turno pendiente de Beto venció hace una hora y todavía ocupa el horario.
    fichas_beto = _ficha_id(pool, OTRO_EMAIL)
    vencido = _turno(fichas_beto, AHORA + timedelta(days=7, hours=-2), status="pending")
    vencido["pending_expires_at"] = AHORA - timedelta(hours=1)
    pool.conn.reservas.bookings.append(vencido)
    assert (await _reservar(app, ana, inicio="2026-11-09T10:00:00-03:00")).status_code == 201
    assert vencido["status"] == "cancelled"
    plantillas = [(f["destino"], f["template"], f["end_customer_id"]) for f in pool.conn.reservas.outbox]
    # Beto tiene el email verificado del acceso: se le avisa que su solicitud venció, y a Ana que reservó.
    assert ("cliente", "turno_vencido", fichas_beto) in plantillas
    (aviso_vencido,) = [f for f in pool.conn.reservas.outbox if f["template"] == "turno_vencido"]
    assert aviso_vencido["origen"] == "web"
    assert ("cliente", "reserva_confirmada", _ficha_id(pool)) in plantillas


async def test_un_horario_fuera_de_la_agenda_no_se_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    domingo = "2026-11-08T10:00:00-03:00"
    r = await _reservar(app, cookie, inicio=domingo)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "horario_ocupado"
    _no_escribio_nada(pool)


async def test_un_servicio_o_un_profesional_de_otro_negocio_da_404():
    app, pool = _escenario()
    cookie = await _entrar(app)
    # B tiene otro servicio y otro profesional: en A no existen.
    for cambios in (
        {"servicio_id": str(SERVICIO_2)},
        {"profesional_id": str(PROFESIONAL_2)},
        {"servicio_id": str(SERVICIO_2), "profesional_id": str(PROFESIONAL_2)},
    ):
        r = await _reservar(app, cookie, **cambios)
        assert r.status_code == 404 and r.json()["detail"]["codigo"] == "no_encontrado"
    _no_escribio_nada(pool)
    # Y a la inversa: el catálogo de A no se reserva con la sesión de B.
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email=OTRO_EMAIL)
    assert (await _reservar(app, cookie_b, slug="luna")).status_code == 404


async def test_un_servicio_inactivo_o_solo_con_sena_no_se_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pareja = pool.conn.reservas.catalogo[(TENANT_A, PROFESIONAL_1, SERVICIO_1)]
    for cambio in ({"activo": False}, {"modo": "deposit"}):
        pareja.update(cambio)
        assert (await _reservar(app, cookie)).status_code == 404
        pareja.update(activo=True, modo="auto")
    _no_escribio_nada(pool)


# --- Límites del negocio ---------------------------------------------------------------------------------------------


async def test_la_anticipacion_minima_del_negocio_se_respeta():
    app, pool = _escenario()
    pool.conn.reservas.settings[TENANT_A] = {"booking_min_notice_minutes": "1440"}
    cookie = await _entrar(app)
    # Mañana a las 10 está a menos de 24 horas del reloj de prueba (lunes 12:00).
    r = await _reservar(app, cookie, inicio="2026-11-03T10:00:00-03:00")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "anticipacion_insuficiente"
    _no_escribio_nada(pool)


async def test_un_horario_pasado_o_a_minutos_de_ahora_no_se_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    for inicio in ("2026-11-02T11:00:00-03:00", "2026-11-02T12:10:00-03:00"):
        r = await _reservar(app, cookie, inicio=inicio)
        assert r.status_code == 422 and r.json()["detail"]["codigo"] == "anticipacion_insuficiente"
    _no_escribio_nada(pool)


async def test_mas_alla_de_noventa_dias_no_se_reserva():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, inicio="2027-03-08T10:00:00-03:00")
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "fecha_fuera_de_rango"
    _no_escribio_nada(pool)


async def test_el_tope_de_turnos_activos_del_negocio_da_409():
    app, pool = _escenario()
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_active_per_customer": "1"}
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    r = await _reservar(app, cookie, inicio=LUNES_11)
    assert r.status_code == 409 and r.json()["detail"]["codigo"] == "tope_de_turnos_activos"
    assert len(pool.conn.reservas.bookings) == 1


async def test_el_limite_de_reservas_por_hora_de_una_persona_da_429():
    app, pool = _escenario()
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "1"}
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    r = await _reservar(app, cookie, inicio=LUNES_11)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiadas_reservas"
    assert r.headers["retry-after"] == "3600"
    assert len(pool.conn.reservas.bookings) == 1


# --- Tope de reservas por hora desde una misma IP -------------------------------------------------------------------


async def test_el_tope_por_ip_es_configurable_y_da_429_con_retry_after():
    app, pool = _escenario(limite_reservas_por_ip=2)
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "60", "booking_max_active_per_customer": "50"}
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, inicio=LUNES_10)).status_code == 201
    assert (await _reservar(app, cookie, inicio=LUNES_11)).status_code == 201
    r = await _reservar(app, cookie, inicio=LUNES_12)
    assert r.status_code == 429 and r.json()["detail"]["codigo"] == "demasiadas_reservas"
    assert int(r.headers["retry-after"]) == 3600
    assert len(pool.conn.reservas.bookings) == 2
    # Otra IP no comparte el tope; y el conteo guarda solo el HMAC de la IP.
    assert (await _reservar(app, cookie, ip="198.51.100.9", inicio=LUNES_12)).status_code == 201
    hashes = {f["ip_hash"] for f in pool.conn.reservas.reservas_ip}
    assert hashes == {hash_ip_reserva(CLAVE_HMAC, TENANT_A, IP), hash_ip_reserva(CLAVE_HMAC, TENANT_A, "198.51.100.9")}
    assert IP not in str(pool.conn.reservas.reservas_ip)


async def test_el_tope_por_ip_es_por_negocio():
    app, pool = _escenario(limite_reservas_por_ip=1)
    cookie_a = await _entrar(app)
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email=OTRO_EMAIL)
    assert (await _reservar(app, cookie_a)).status_code == 201
    assert (await _reservar(app, cookie_a, inicio=LUNES_11)).status_code == 429
    r = await _reservar(app, cookie_b, slug="luna", servicio_id=str(SERVICIO_2), profesional_id=str(PROFESIONAL_2))
    assert r.status_code == 201


async def test_una_reserva_rechazada_no_cuenta_para_el_tope_por_ip():
    app, pool = _escenario(limite_reservas_por_ip=1)
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, acepta_politica=False)).status_code == 422
    assert (await _reservar(app, cookie, inicio="2026-11-08T10:00:00-03:00")).status_code == 409
    assert pool.conn.reservas.reservas_ip == []
    assert (await _reservar(app, cookie)).status_code == 201


async def test_el_lock_por_ip_se_toma_antes_de_contar():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.acceso.orden.clear()
    pool.conn.acceso.bloqueos.clear()
    assert (await _reservar(app, cookie)).status_code == 201
    assert pool.conn.acceso.orden == ["lock", "conteo"]
    ip_h = hash_ip_reserva(CLAVE_HMAC, TENANT_A, IP)
    assert f"reserva_ip:{TENANT_A}:{ip_h}" in pool.conn.acceso.bloqueos
    # Cliente y profesional después, en el orden fijo del alta.
    assert [b.split(":")[0] for b in pool.conn.acceso.bloqueos] == ["reserva_ip", "cliente", "buzon", "profesional"]


async def test_sin_ip_conocida_no_se_cuenta():
    import httpx

    app, pool = _escenario(limite_reservas_por_ip=1)
    cookie = await _entrar(app)
    # Sin encabezado de la IP real ni dirección del cliente: la IP es desconocida y no se cuenta como una persona.
    sin_ip = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("", 0)), base_url="https://reservas-api.ejemplo.test"
    )
    for inicio in (LUNES_10, LUNES_11):
        r = await sin_ip.post(
            "/negocios/sol/reservas", json=_cuerpo(inicio=inicio), headers={"Origin": ORIGEN, **cookie}
        )
        assert r.status_code == 201
    assert pool.conn.reservas.reservas_ip == []


# --- Entradas con tope -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cambio",
    [
        {"nombre": "x" * 101},
        {"telefono": "1" * 31},
        {"inicio": "2026-11-09T10:00:00-03:00" + " " * 20},
        {"version_politica": "v" * 51},
        {"servicio_id": "a" * 37},
        {"profesional_id": "no-es-un-uuid"},
        {"servicio_id": ""},
        {"acepta_politica": "quizás"},
        {"campo_de_mas": "x"},
    ],
)
async def test_lo_que_supera_su_tope_o_sobra_es_422_y_nunca_500(cambio):
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, **cambio)
    assert r.status_code == 422 and r.json()["detail"]["codigo"] == "parametros_invalidos"
    for valor in cambio.values():
        if isinstance(valor, str) and len(valor) > 3:
            assert valor not in r.text
    _no_escribio_nada(pool)


async def test_un_cuerpo_enorme_se_rechaza_con_413():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, nombre="x" * 100_000)
    assert r.status_code == 413
    _no_escribio_nada(pool)


async def test_un_cuerpo_que_no_es_un_objeto_json_es_422():
    app, _ = _escenario()
    cookie = await _entrar(app)
    for contenido in (b"no es json", b"[1, 2]", b"null"):
        r = await http(app).post(
            "/negocios/sol/reservas",
            content=contenido,
            headers={**_encabezados(), **cookie, "Content-Type": "application/json"},
        )
        assert r.status_code == 422


async def test_el_slug_de_la_ruta_tiene_su_tope_y_los_inexistentes_dan_404():
    app, _ = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie, slug="x" * 101)).status_code == 422
    assert (await _reservar(app, cookie, slug="no-existe")).status_code == 404
    assert (await http(app).get("/negocios/no-existe/mis-turnos", headers=cookie)).status_code == 404


# --- Auditoría -----------------------------------------------------------------------------------------------------


async def test_cada_escritura_deja_su_fila_de_auditoria_con_la_ficha_como_actor():
    app, pool = _escenario()
    cookie = await _entrar(app)
    marca = len(pool.conn.acceso.auditoria)
    assert (await _reservar(app, cookie)).status_code == 201
    nuevas = pool.conn.acceso.auditoria[marca:]
    assert [a["accion"] for a in nuevas] == ["web_ficha_completada", "web_politica_aceptada", "booking_created"]
    ficha = str(_ficha_id(pool))
    assert {(a["tenant"], a["actor"]) for a in nuevas} == {(str(TENANT_A), ficha)}
    assert [a["entidad"] for a in nuevas] == ["end_customers", "end_customers", "bookings"]
    assert nuevas[0]["metadata"] == {"campos": ["nombre", "telefono"]}
    assert nuevas[1]["metadata"] == {"version": VERSION_POLITICA}
    assert nuevas[2]["metadata"] == {"a": "confirmed"}
    assert nuevas[2]["entidad_id"] == pool.conn.reservas.bookings[0]["id"]
    # La metadata nunca lleva datos de la persona.
    for a in nuevas:
        texto = str(a["metadata"])
        assert NOMBRE not in texto and TELEFONO_E164 not in texto and EMAIL not in texto


# --- Aislamiento entre negocios ------------------------------------------------------------------------------------


async def test_dos_negocios_reservan_sin_verse():
    app, pool = _escenario()
    cookie_a = await _entrar(app)
    cookie_b = await _entrar(app, slug="luna", tenant=TENANT_B, email=OTRO_EMAIL)
    assert (await _reservar(app, cookie_a)).status_code == 201
    r = await _reservar(app, cookie_b, slug="luna", servicio_id=str(SERVICIO_2), profesional_id=str(PROFESIONAL_2))
    assert r.status_code == 201
    assert {b["tenant_id"] for b in pool.conn.reservas.bookings} == {TENANT_A, TENANT_B}
    assert {(f["destino"], f["tenant_id"]) for f in pool.conn.reservas.outbox} == {
        ("cliente", TENANT_A),
        ("negocio", TENANT_A),
        ("cliente", TENANT_B),
        ("negocio", TENANT_B),
    }
    mis_a = (await http(app).get("/negocios/sol/mis-turnos", headers=cookie_a)).json()["turnos"]
    mis_b = (await http(app).get("/negocios/luna/mis-turnos", headers=cookie_b)).json()["turnos"]
    assert [t["servicio"] for t in mis_a] == ["Corte"] and [t["servicio"] for t in mis_b] == ["Barba"]
    auditoria = {a["tenant"] for a in pool.conn.acceso.auditoria if a["accion"] == "booking_created"}
    assert auditoria == {str(TENANT_A), str(TENANT_B)}


# --- Mis turnos ----------------------------------------------------------------------------------------------------


async def test_mis_turnos_exige_sesion():
    app, _ = _escenario()
    r = await http(app).get("/negocios/sol/mis-turnos")
    assert r.status_code == 401 and r.json()["detail"]["codigo"] == "sesion_invalida"
    assert "Max-Age=0" in r.headers["set-cookie"]


async def test_mis_turnos_lista_solo_los_de_la_persona_con_datos_minimos_y_en_orden():
    app, pool = _escenario()
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "60", "booking_max_active_per_customer": "50"}
    ana = await _entrar(app)
    beto = await _entrar(app, email=OTRO_EMAIL)
    assert (await _reservar(app, ana, inicio=LUNES_11)).status_code == 201
    assert (await _reservar(app, ana, inicio=LUNES_10)).status_code == 201
    assert (
        await _reservar(app, beto, inicio=LUNES_12, nombre="Beto Gómez", telefono="11 4444-0001")
    ).status_code == 201
    r = await http(app).get("/negocios/sol/mis-turnos", headers=ana)
    assert r.status_code == 200
    turnos = r.json()["turnos"]
    assert [t["inicio"][:16] for t in turnos] == ["2026-11-09T10:00", "2026-11-09T11:00"]
    assert all(set(t) == CAMPOS_DE_TURNO_PROPIO for t in turnos)
    assert "Beto" not in r.text and OTRO_EMAIL not in r.text and TELEFONO_E164 not in r.text
    de_beto = (await http(app).get("/negocios/sol/mis-turnos", headers=beto)).json()["turnos"]
    assert [t["inicio"][:16] for t in de_beto] == ["2026-11-09T12:00"]
    assert {t["id"] for t in turnos}.isdisjoint({t["id"] for t in de_beto})


async def test_mis_turnos_no_muestra_los_cancelados_ni_los_ya_terminados():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    reserva = pool.conn.reservas.bookings[0]
    reserva["status"] = "cancelled"
    cuerpo = (await http(app).get("/negocios/sol/mis-turnos", headers=cookie)).json()
    assert cuerpo["turnos"] == [] and [t["desenlace"] for t in cuerpo["cancelados"]] == ["cancelado"]
    reserva.update(status="confirmed", inicio=AHORA - timedelta(hours=2), fin=AHORA - timedelta(hours=1))
    assert (await http(app).get("/negocios/sol/mis-turnos", headers=cookie)).json() == {"turnos": [], "cancelados": []}


async def test_mis_turnos_no_escribe_nada_ni_encola_avisos():
    app, pool = _escenario()
    cookie = await _entrar(app)
    marca = len(pool.conn.acceso.auditoria)
    await http(app).get("/negocios/sol/mis-turnos", headers=cookie)
    assert pool.conn.reservas.outbox == [] and len(pool.conn.acceso.auditoria) == marca


# --- Simultaneidad ---------------------------------------------------------------------------------------------------


async def test_dos_reservas_simultaneas_del_mismo_horario_terminan_en_un_turno_y_un_409():
    app, pool = _escenario()
    ana = await _entrar(app)
    beto = await _entrar(app, email=OTRO_EMAIL)
    r1, r2 = await asyncio.gather(_reservar(app, ana), _reservar(app, beto))
    assert sorted([r1.status_code, r2.status_code]) == [201, 409]
    assert len(pool.conn.reservas.bookings) == 1


async def test_el_aviso_al_cliente_de_una_reserva_desde_la_web_lleva_origen_web():
    app, pool = _escenario()
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    (aviso,) = [f for f in pool.conn.reservas.outbox if f["destino"] == "cliente"]
    assert aviso["origen"] == "web"
