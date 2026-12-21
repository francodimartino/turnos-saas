"""Reservas idempotentes (cabecera `Idempotency-Key`) con el doble en memoria de la base.

La lógica de la clave en la base (atomicidad, retención, aislamiento por rol) se prueba en pgTAP y en
`test_integracion_claves_reserva`; el flujo completo contra Postgres, en `test_integracion_reservas_idempotentes`.
Acá: el servicio y la ruta, incluido cada caso límite y cada falla de la base.
"""

import asyncio
import uuid
from datetime import timedelta

import asyncpg
import pytest

from web_backend import reservas
from web_backend.tests.soporte import AHORA, TENANT_A, TENANT_B, http
from web_backend.tests.test_reservas_unitario import (
    EMAIL,
    LUNES_10,
    LUNES_11,
    OTRO_EMAIL,
    _cuerpo,
    _encabezados,
    _entrar,
    _escenario,
)

CLAVE = "3f2b8c1e-5a4d-4e6f-9b0a-1c2d3e4f5a6b"
OTRA_CLAVE = "9d1c7a20-6b3e-4f81-8a52-0e4f6b7c8d9a"


async def _reservar(app, cookie, clave=CLAVE, *, slug="sol", **cambios):
    encabezados = {**_encabezados(), **cookie}
    if clave is not None:
        encabezados["Idempotency-Key"] = clave
    return await http(app).post(f"/negocios/{slug}/reservas", json=_cuerpo(**cambios), headers=encabezados)


def _codigo(respuesta) -> str:
    return respuesta.json()["detail"]["codigo"]


def _asentado(pool) -> tuple:
    r = pool.conn.reservas
    return len(r.bookings), len(r.outbox), len(r.reservas_ip), len(pool.conn.acceso.auditoria), len(r.claves)


# --- Sin cabecera y primera vez ------------------------------------------------------------------------------------


async def test_sin_cabecera_la_reserva_funciona_como_siempre_y_no_registra_ninguna_clave():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie, None)
    assert r.status_code == 201 and "idempotent-replayed" not in r.headers
    assert pool.conn.reservas.claves == {}
    assert len(pool.conn.reservas.bookings) == 1


async def test_con_clave_el_turno_y_la_clave_nacen_juntos():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await _reservar(app, cookie)
    assert r.status_code == 201 and "idempotent-replayed" not in r.headers
    (clave,) = pool.conn.reservas.claves.values()
    assert str(clave["turno_id"]) == r.json()["id"] == str(pool.conn.reservas.bookings[0]["id"])


async def test_la_clave_en_mayusculas_es_la_misma_que_en_minusculas():
    app, pool = _escenario()
    cookie = await _entrar(app)
    primera = await _reservar(app, cookie, CLAVE.lower())
    repetida = await _reservar(app, cookie, CLAVE.upper())
    assert repetida.status_code == 201 and repetida.json() == primera.json()
    assert len(pool.conn.reservas.bookings) == 1


# --- El reintento ----------------------------------------------------------------------------------------------------


async def test_el_reintento_devuelve_el_mismo_turno_con_el_mismo_cuerpo_sin_crear_otro():
    app, pool = _escenario()
    cookie = await _entrar(app)
    primera = await _reservar(app, cookie)
    asentado = _asentado(pool)
    repetida = await _reservar(app, cookie)
    assert primera.status_code == 201 and repetida.status_code == 201
    assert repetida.json() == primera.json()
    assert repetida.headers["idempotent-replayed"] == "true"
    assert _asentado(pool) == asentado  # ni turno, ni avisos, ni auditoría, ni conteo de IP, ni otra clave


async def test_el_reintento_de_un_pendiente_conserva_su_estado_y_su_vencimiento():
    app, pool = _escenario()
    _con_aprobacion(pool)
    cookie = await _entrar(app)
    primera = await _reservar(app, cookie)
    repetida = await _reservar(app, cookie)
    assert primera.json()["estado"] == "pending" and primera.json()["vence_en"] is not None
    assert repetida.json() == primera.json()


async def test_el_reintento_no_gasta_cupo_aunque_los_topes_esten_al_limite():
    app, pool = _escenario(limite_reservas_por_ip=1)
    pool.conn.reservas.settings[TENANT_A] = {"booking_max_per_hour": "1", "booking_max_active_per_customer": "1"}
    cookie = await _entrar(app)
    assert (await _reservar(app, cookie)).status_code == 201
    # Sin clave el tope por IP, el de activos y el de por hora lo frenarían; con la clave es el mismo turno.
    assert (await _reservar(app, cookie, None, inicio=LUNES_11)).status_code in (409, 429)
    repetida = await _reservar(app, cookie)
    assert repetida.status_code == 201 and repetida.headers["idempotent-replayed"] == "true"
    assert len(pool.conn.reservas.bookings) == 1 and len(pool.conn.reservas.reservas_ip) == 1


async def test_el_reintento_no_pide_de_nuevo_el_horario_libre_que_ocupa_el_propio_turno():
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    # Con otra clave el mismo horario está ocupado (por el turno de la primera); con la misma, es el mismo turno.
    ocupado = await _reservar(app, cookie, OTRA_CLAVE)
    assert ocupado.status_code == 409 and _codigo(ocupado) == "horario_ocupado"
    assert (await _reservar(app, cookie)).status_code == 201


async def test_el_reintento_con_otro_profesional_no_salta_al_siguiente_ni_crea_otro_turno():
    """Quien eligió 'cualquiera' manda un profesional; si el reintento llega con otro, no es el mismo pedido."""
    app, pool = _escenario()
    cookie = await _entrar(app)
    primera = await _reservar(app, cookie)
    asentado = _asentado(pool)
    r = await _reservar(app, cookie, profesional_id=str(uuid.uuid4()))
    assert r.status_code == 409 and _codigo(r) == "clave_reutilizada"
    assert _asentado(pool) == asentado
    assert (await _reservar(app, cookie)).json() == primera.json()


async def test_el_mismo_pedido_con_el_inicio_en_otra_zona_horaria_es_el_mismo_pedido():
    app, pool = _escenario()
    cookie = await _entrar(app)
    primera = await _reservar(app, cookie, inicio="2026-11-09T10:00:00-03:00")
    repetida = await _reservar(app, cookie, inicio="2026-11-09T13:00:00+00:00")
    assert repetida.status_code == 201 and repetida.json() == primera.json()
    assert len(pool.conn.reservas.bookings) == 1


# --- La misma clave con otro cuerpo ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cambio",
    [
        {"inicio": LUNES_11},
        {"servicio_id": str(uuid.uuid4())},
        {"nombre": "Otra Persona"},
        {"telefono": "11 5555-0199"},
    ],
)
async def test_la_misma_clave_con_otro_cuerpo_es_409_clave_reutilizada_y_no_toca_nada(cambio):
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    asentado = _asentado(pool)
    r = await _reservar(app, cookie, **cambio)
    assert r.status_code == 409 and _codigo(r) == "clave_reutilizada"
    assert set(r.json()["detail"]) == {"codigo", "mensaje"}
    assert _asentado(pool) == asentado


async def test_una_reserva_que_falla_no_deja_la_clave_y_el_reintento_arranca_limpio():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.agregar_turno(TENANT_A, uuid.uuid4(), *_catalogo_1(pool), AHORA + timedelta(days=7, hours=-2))
    ocupado = await _reservar(app, cookie)
    assert ocupado.status_code == 409 and _codigo(ocupado) == "horario_ocupado"
    assert pool.conn.reservas.claves == {}
    # Con otro horario la misma clave sirve: no quedó atada al pedido que falló.
    r = await _reservar(app, cookie, inicio=LUNES_11)
    assert r.status_code == 201 and len(pool.conn.reservas.claves) == 1


def _con_aprobacion(pool) -> None:
    for pareja in pool.conn.reservas.catalogo.values():
        pareja["modo"] = "approval"


def _catalogo_1(pool):
    (_, profesional, servicio) = next(iter(pool.conn.reservas.catalogo))
    return servicio, profesional


# --- Aislamiento -----------------------------------------------------------------------------------------------------


async def test_la_clave_de_otra_persona_no_devuelve_su_turno_y_crea_el_propio():
    app, pool = _escenario()
    ana = await _entrar(app)
    beto = await _entrar(app, email=OTRO_EMAIL)
    de_ana = await _reservar(app, ana)
    de_beto = await _reservar(app, beto, inicio=LUNES_11)
    assert de_beto.status_code == 201 and "idempotent-replayed" not in de_beto.headers
    assert de_beto.json()["id"] != de_ana.json()["id"]
    assert len(pool.conn.reservas.bookings) == 2 and len(pool.conn.reservas.claves) == 2


async def test_la_clave_de_otro_negocio_no_devuelve_su_turno():
    app, pool = _escenario()
    en_a = await _entrar(app)
    en_b = await _entrar(app, slug="luna", tenant=TENANT_B)
    de_a = await _reservar(app, en_a)
    de_b = await _reservar(
        app,
        en_b,
        slug="luna",
        servicio_id="11111111-0000-4000-8000-000000000002",
        profesional_id="22222222-0000-4000-8000-000000000002",
    )
    assert de_b.status_code == 201 and "idempotent-replayed" not in de_b.headers
    assert de_b.json()["id"] != de_a.json()["id"]
    assert {c[0] for c in pool.conn.reservas.claves} == {TENANT_A, TENANT_B}


# --- La clave inválida ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "clave",
    [
        "",
        " ",
        "abc",
        "no-es-un-uuid-no-es-un-uuid-no-es-un",
        CLAVE + "0",
        CLAVE[:-1],
        CLAVE.replace("-", ""),
        " " + CLAVE,
        CLAVE + " ",
        "3f2b8c1e-5a4d-4e6f-9b0a-1c2d3e4f5a6g",
        "x" * 5000,
    ],
)
async def test_una_clave_que_no_es_un_uuid_es_422_y_no_llega_a_la_base(clave):
    app, pool = _escenario()
    cookie = await _entrar(app)
    antes = len(pool.conn.ejecutado)
    r = await _reservar(app, cookie, clave)
    assert r.status_code == 422 and _codigo(r) == "clave_idempotencia_invalida"
    assert set(r.json()["detail"]) == {"codigo", "mensaje"}
    assert clave.strip() == "" or clave.strip() not in r.text  # nunca repite lo recibido
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.claves == {}
    llamadas = [sql for sql, _ in pool.conn.ejecutado[antes:] if "reclamar_clave_reserva_web" in sql]
    assert llamadas == []


async def test_dos_cabeceras_de_clave_son_422():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r = await http(app).post(
        "/negocios/sol/reservas",
        json=_cuerpo(),
        headers=[*_encabezados().items(), *cookie.items(), ("Idempotency-Key", CLAVE), ("Idempotency-Key", OTRA_CLAVE)],
    )
    assert r.status_code == 422 and _codigo(r) == "clave_idempotencia_invalida"
    assert pool.conn.reservas.bookings == []


@pytest.mark.parametrize(
    "clave", ["a\x00b" + CLAVE, "\x00", CLAVE[:10] + "\x00" + CLAVE[11:], CLAVE + "\n", "\ud800" + CLAVE, "\u0661" * 36]
)
def test_la_validacion_rechaza_un_caracter_nul_o_de_control_antes_de_tocar_la_base(clave):
    with pytest.raises(reservas.ClaveIdempotenciaInvalida):
        reservas.validar_clave_idempotencia(clave)


def test_la_validacion_normaliza_a_minusculas_y_acepta_none():
    assert reservas.validar_clave_idempotencia(CLAVE.upper()) == CLAVE
    assert reservas.validar_clave_idempotencia(None) is None


async def test_sin_sesion_una_clave_invalida_es_401():
    app, pool = _escenario()
    r = await _reservar(app, {}, "no-es-un-uuid")
    assert r.status_code == 401 and _codigo(r) == "sesion_invalida"


# --- El turno de la clave ya no está vigente ---------------------------------------------------------------------


async def test_si_el_turno_se_cancelo_el_reintento_no_lo_presenta_como_reserva_vigente():
    app, pool = _escenario()
    cookie = await _entrar(app)
    primera = await _reservar(app, cookie)
    pool.conn.reservas.bookings[0]["status"] = "cancelled"
    asentado = _asentado(pool)
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reserva_ya_no_vigente"
    assert "idempotent-replayed" not in r.headers and primera.json()["id"] not in r.text
    assert _asentado(pool) == asentado  # no resucita el turno ni crea otro


async def test_si_el_pendiente_ya_vencio_el_reintento_tampoco_lo_presenta_como_vigente():
    app, pool = _escenario()
    _con_aprobacion(pool)
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    pool.conn.reservas.bookings[0]["pending_expires_at"] = AHORA - timedelta(minutes=1)
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reserva_ya_no_vigente"


@pytest.mark.parametrize("estado", ["completed"])
async def test_un_turno_terminado_no_se_presenta_como_vigente(estado):
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    pool.conn.reservas.bookings[0]["status"] = estado
    assert _codigo(await _reservar(app, cookie)) == "reserva_ya_no_vigente"


async def test_un_turno_que_ya_paso_no_se_presenta_como_vigente():
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    b = pool.conn.reservas.bookings[0]
    b["inicio"], b["fin"] = AHORA - timedelta(hours=2), AHORA - timedelta(hours=1)
    assert _codigo(await _reservar(app, cookie)) == "reserva_ya_no_vigente"


# --- Fallas de la base -----------------------------------------------------------------------------------------------


async def test_un_deadlock_al_reclamar_la_clave_se_reintenta_y_la_reserva_sale_bien():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.fallas_una_vez["reclamar_clave_reserva_web"] = "40P01"
    r = await _reservar(app, cookie)
    assert r.status_code == 201 and len(pool.conn.reservas.bookings) == 1 and len(pool.conn.reservas.claves) == 1


@pytest.mark.parametrize("sqlstate", ["40P01", "40001"])
async def test_un_deadlock_que_persiste_es_409_reintentar_reserva_y_no_deja_nada(sqlstate):
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.fallas["reclamar_clave_reserva_web"] = sqlstate
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reintentar_reserva"
    assert r.status_code != 500
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.claves == {} and pool.conn.reservas.outbox == []


async def test_si_la_base_no_decide_la_clave_tras_sus_vueltas_pide_reintentar():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.resultado_forzado_clave = "reintentar"
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reintentar_reserva"
    assert pool.conn.reservas.bookings == []


async def test_una_ficha_que_la_base_no_encuentra_es_sesion_invalida():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.resultado_forzado_clave = "ficha_inexistente"
    r = await _reservar(app, cookie)
    assert r.status_code == 401 and _codigo(r) == "sesion_invalida"
    assert pool.conn.reservas.bookings == []


@pytest.mark.parametrize("resultado", ["clave_invalida", "huella_invalida", "pedido_invalido", "algo_nuevo"])
async def test_un_resultado_inesperado_de_la_base_es_error_de_dominio_y_no_500(resultado):
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.resultado_forzado_clave = resultado
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reserva_no_completada"
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.claves == {}


@pytest.mark.parametrize(
    "error",
    [
        asyncpg.InsufficientPrivilegeError("sin permiso"),
        asyncpg.QueryCanceledError("tiempo agotado"),
        asyncpg.ConnectionDoesNotExistError("conexión cortada"),
    ],
)
async def test_otro_error_de_la_base_al_reclamar_es_503_con_codigo_y_no_500(error):
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.fallas["reclamar_clave_reserva_web"] = error
    r = await _reservar(app, cookie)
    assert r.status_code == 503 and _codigo(r) == "base_no_disponible"
    assert pool.conn.reservas.bookings == []


async def test_una_conexion_caida_al_reclamar_es_503_y_no_deja_nada():
    app, pool = _escenario()
    cookie = await _entrar(app)
    pool.conn.reservas.fallas["reclamar_clave_reserva_web"] = "caida"
    r = await _reservar(app, cookie)
    assert r.status_code == 503 and _codigo(r) == "base_no_disponible"
    assert pool.conn.reservas.bookings == [] and pool.conn.reservas.claves == {}


async def test_si_falla_leer_el_turno_de_la_clave_es_503_y_no_500():
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    pool.conn.reservas.fallas["as vence_en"] = asyncpg.QueryCanceledError("tiempo agotado")
    r = await _reservar(app, cookie)
    assert r.status_code == 503 and _codigo(r) == "base_no_disponible"


async def test_si_el_turno_de_la_clave_no_aparece_es_409_reserva_no_completada():
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    pool.conn.reservas.bookings.clear()
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reserva_no_completada"


async def test_si_al_cerrar_la_transaccion_el_turno_no_llego_a_insertarse_es_409_y_no_500(monkeypatch):
    """La clave tiene FK diferida al turno: si se cierra sin él, la base responde 23503 (`foreign_key_violation`)."""
    app, pool = _escenario()
    cookie = await _entrar(app)

    async def sin_turno(*_args, **_kwargs):
        raise asyncpg.ForeignKeyViolationError("insert or update on table violates foreign key constraint")

    monkeypatch.setattr(reservas, "reservar", sin_turno)
    r = await _reservar(app, cookie)
    assert r.status_code == 409 and _codigo(r) == "reserva_no_completada"
    assert "foreign key" not in r.text


async def test_otra_violacion_de_integridad_no_se_confunde_con_la_de_la_clave(monkeypatch):
    app, pool = _escenario()
    cookie = await _entrar(app)

    async def unica(*_args, **_kwargs):
        raise asyncpg.UniqueViolationError("duplicate key")

    monkeypatch.setattr(reservas, "reservar", unica)
    r = await _reservar(app, cookie)
    assert r.status_code == 503 and _codigo(r) == "base_no_disponible"


# --- Simultaneidad ---------------------------------------------------------------------------------------------------


async def test_dos_reintentos_simultaneos_con_la_misma_clave_terminan_en_un_turno():
    app, pool = _escenario()
    cookie = await _entrar(app)
    r1, r2 = await asyncio.gather(_reservar(app, cookie), _reservar(app, cookie))
    assert sorted((r1.status_code, r2.status_code)) == [201, 201]
    assert r1.json() == r2.json()
    assert len(pool.conn.reservas.bookings) == 1 and len(pool.conn.reservas.claves) == 1


async def test_el_email_de_la_ficha_no_aparece_en_la_clave_ni_en_la_respuesta_repetida():
    app, pool = _escenario()
    cookie = await _entrar(app)
    await _reservar(app, cookie)
    repetida = await _reservar(app, cookie)
    assert EMAIL not in repetida.text and LUNES_10 not in str(pool.conn.reservas.claves)
    assert set(repetida.json()) == {"id", "estado", "servicio", "profesional", "inicio", "fin", "vence_en"}
