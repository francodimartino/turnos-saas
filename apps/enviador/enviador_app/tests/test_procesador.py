"""Una fila del outbox: destinatarios, canales, reintentos, cierre y registro por canal, con dobles de prueba."""

import asyncio
import json
import logging
import uuid
from datetime import timedelta

import httpx
import pytest
from platform_notifications import BACKOFF_POR_DEFECTO

from enviador_app.procesador import (
    MAX_DESTINATARIOS_POR_FILA,
    CredencialesDelLote,
    ProcesadorOutbox,
    es_codigo_permanente,
)
from enviador_app.tests.soporte import (
    CHAT,
    CORTE_SI_SE_CUELGA_SEG,
    EMAIL_CLIENTE,
    EMAIL_NEGOCIO,
    INICIO,
    PLAZO_QUE_VENCE_LA_PRUEBA,
    TOKEN,
    CorreoSimulado,
    Esperas,
    Mundo,
    PlazoDeFila,
    Reportes,
    RondasDelCorte,
    Telegram,
    destino,
    email,
    error_email,
    esperan,
    fila,
    hasta,
    observar_semaforos,
    sin_canal,
    sin_espera,
    telegram,
)

MAX_INTENTOS = 5
REINTENTO = 300
TENANT = uuid.uuid4()


def _procesador(
    mundo, tg=None, correo=None, esperar=sin_espera, reportes=None, backoff=BACKOFF_POR_DEFECTO, **opciones
):
    tg = tg or Telegram(mundo=mundo)
    correo = correo or CorreoSimulado(mundo=mundo)
    return (
        ProcesadorOutbox(
            mundo,
            cliente_http=tg.cliente,
            cliente_email=correo,
            base_url_telegram="https://api.telegram.org",
            backoff=backoff,
            esperar=esperar,
            max_intentos=MAX_INTENTOS,
            reintento_seg=REINTENTO,
            reportar=reportes if reportes is not None else Reportes(),
            **opciones,
        ),
        tg,
        correo,
    )


def _mundo(*pares, bot=True):
    m = Mundo()
    for f, d in pares:
        m.poner(f, d)
        if bot:
            m.con_bot(f["tenant_id"])
    return m


async def _procesar(proc, f):
    return await proc.procesar(f, CredencialesDelLote())


def _cierre(m, f):
    (c,) = [c for c in m.cierres if c[0] == f["id"]]
    return c[1], c[2], c[3], c[4]  # status, error, reintento, tenant del contexto


# --- Por canal y mixto ---------------------------------------------------------------------------------------------


async def test_envia_por_telegram_y_por_email_y_cierra_la_fila():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada"
    assert tg.chats == [CHAT]
    assert [(d, a) for d, a, _ in correo.enviados] == [(EMAIL_CLIENTE, "Tu turno fue confirmado · Peluquería Sol")]
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))
    assert m.entregas == {(f["id"], "cc:tg"): ("sent", None), (f["id"], "cc:mail"): ("sent", None)}


async def test_el_texto_del_aviso_sale_por_los_dos_canales_y_usa_el_token_del_negocio():
    f = fila(TENANT, "turno_cancelado")
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m)
    await _procesar(proc, f)
    ((url, cuerpo),) = tg.pedidos
    assert f"/bot{TOKEN}/sendMessage" in url
    assert cuerpo["text"] == correo.enviados[0][2]
    assert "Corte de pelo" in cuerpo["text"] and "cancelado" in cuerpo["text"]


async def test_si_falla_telegram_con_un_error_permanente_el_email_sale_igual():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m, Telegram({CHAT: 403}, mundo=None))
    salida = await _procesar(proc, f)
    assert [(c.canal, c.estado, c.permanente) for c in salida.canales] == [
        ("telegram", "failed", True),
        ("email", "sent", False),
    ]
    assert len(correo.enviados) == 1
    # el 403 es permanente (sin reintentos); el email llegó, así que la fila se cierra `sent` con el motivo del fallo
    assert salida.tipo == "enviada"
    status, error, _, _ = _cierre(m, f)
    assert status == "sent" and error.startswith("telegram: 403")
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "http_403")
    assert m.entregas[(f["id"], "cc:mail")] == ("sent", None)


async def test_si_falla_el_email_de_forma_transitoria_telegram_sale_y_la_fila_se_reprograma():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m, correo=CorreoSimulado({EMAIL_CLIENTE: error_email(503)}, mundo=m))
    salida = await _procesar(proc, f)
    assert salida.tipo == "reprogramada"
    assert tg.chats == [CHAT]
    assert len(correo.enviados) == 1 + len(BACKOFF_POR_DEFECTO)  # primer intento y los tres reintentos
    status, error, reintento, _ = _cierre(m, f)
    assert (status, reintento) == ("pending", REINTENTO) and error.startswith("email: ")
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None)
    assert m.entregas[(f["id"], "cc:mail")] == ("failed", "http_503")


async def test_el_reintento_no_repite_el_canal_ya_entregado_y_solo_envia_el_email():
    """Una fila con el Telegram ya registrado envía únicamente el email."""
    f = fila(TENANT, intentos=2)
    m = _mundo((f, [telegram(entregado=True), email()]))
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert tg.pedidos == []
    assert [d for d, _, _ in correo.enviados] == [EMAIL_CLIENTE]
    assert salida.tipo == "enviada" and _cierre(m, f)[0] == "sent"
    assert [(c[2]) for c in m.entregas_llamadas] == ["cc:mail"]  # no registra de nuevo el Telegram


async def test_dos_pasadas_sobre_la_misma_fila_no_repiten_lo_que_ya_salio():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m, correo=CorreoSimulado({EMAIL_CLIENTE: error_email(500)}, mundo=m))
    assert (await _procesar(proc, f)).tipo == "reprogramada"
    correo.errores.clear()  # el proveedor se recupera
    f["attempts"] = 2
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert tg.chats == [CHAT]  # Telegram salió una sola vez entre las dos pasadas
    assert len(correo.enviados) == 1 + len(BACKOFF_POR_DEFECTO) + 1


async def test_con_todos_los_canales_ya_entregados_solo_cierra_la_fila():
    f = fila(TENANT)
    m = _mundo((f, [telegram(entregado=True), email(entregado=True)]))
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and tg.pedidos == [] and correo.enviados == []
    assert _cierre(m, f)[0] == "sent"


async def test_fallan_los_dos_canales_de_forma_transitoria_con_intentos_disponibles():
    f = fila(TENANT, intentos=4)
    m = _mundo((f, [telegram(), email()]))
    proc, _, _ = _procesador(m, Telegram({CHAT: 500}), CorreoSimulado({EMAIL_CLIENTE: error_email(500)}))
    salida = await _procesar(proc, f)
    assert salida.tipo == "reprogramada"
    assert _cierre(m, f)[:3:2] == ("pending", REINTENTO)


async def test_en_el_ultimo_intento_un_fallo_transitorio_sin_nada_entregado_deja_la_fila_failed():
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, [telegram(), email()]))
    proc, _, _ = _procesador(m, Telegram({CHAT: 500}), CorreoSimulado({EMAIL_CLIENTE: error_email(500)}))
    salida = await _procesar(proc, f)
    assert salida.tipo == "fallo"
    status, error, _, _ = _cierre(m, f)
    assert status == "failed" and "telegram: " in error and "email: " in error


async def test_en_el_ultimo_intento_con_un_canal_entregado_la_fila_se_cierra_sent():
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, [telegram(), email()]))
    proc, _, _ = _procesador(m, correo=CorreoSimulado({EMAIL_CLIENTE: error_email(500)}))
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and _cierre(m, f)[0] == "sent"


async def test_los_dos_canales_fallan_de_forma_permanente():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram(), email()]))
    proc, _, correo = _procesador(m, Telegram({CHAT: 400}), CorreoSimulado({EMAIL_CLIENTE: error_email(422)}))
    salida = await _procesar(proc, f)
    assert salida.tipo == "fallo" and _cierre(m, f)[0] == "failed"
    assert len(correo.enviados) == 1  # un 4xx no se reintenta


async def test_un_timeout_de_telegram_se_reintenta_con_el_backoff_de_la_politica():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    esperas = Esperas()
    proc, tg, _ = _procesador(m, Telegram(error_de_red=httpx.ReadTimeout("x")), esperar=esperas)
    salida = await _procesar(proc, f)
    assert esperas.segundos == [1, 5, 25]
    assert salida.tipo == "reprogramada" and _cierre(m, f)[:3:2] == ("pending", REINTENTO)
    assert salida.canales[0].codigo == "red"


async def test_un_timeout_del_email_es_transitorio_y_no_pierde_el_telegram():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, _ = _procesador(m, correo=CorreoSimulado({EMAIL_CLIENTE: error_email(None)}))
    salida = await _procesar(proc, f)
    assert salida.tipo == "reprogramada" and tg.chats == [CHAT]
    assert m.entregas[(f["id"], "cc:mail")] == ("failed", "red")


# --- Credenciales ----------------------------------------------------------------------------------------------------


async def test_sin_integracion_de_telegram_ese_canal_falla_y_el_email_sale():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]), bot=False)
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert tg.pedidos == [] and len(correo.enviados) == 1
    assert [(c.canal, c.codigo, c.permanente) for c in salida.canales if c.estado == "failed"] == [
        ("telegram", "sin_integracion", True)
    ]
    assert salida.tipo == "enviada"


async def test_solo_telegram_y_sin_integracion_deja_la_fila_failed_sin_reintentar():
    f = fila(TENANT)
    m = _mundo((f, telegram()), bot=False)
    proc, tg, _ = _procesador(m)
    salida = await _procesar(proc, f)
    assert tg.pedidos == [] and salida.tipo == "fallo"
    assert _cierre(m, f)[:2] == ("failed", "telegram: IntegracionNoConfigurada")


async def test_un_secret_sin_token_es_una_credencial_invalida_y_no_se_envia():
    f = fila(TENANT)
    m = _mundo((f, telegram()), bot=False)
    m.integraciones[str(TENANT)] = json.dumps({"webhook_secret": "x"})
    proc, tg, _ = _procesador(m)
    salida = await _procesar(proc, f)
    assert tg.pedidos == [] and salida.tipo == "fallo"
    assert _cierre(m, f)[:2] == ("failed", "telegram: CredencialInvalida")


async def test_un_token_revocado_es_permanente_y_no_se_reintenta():
    f = fila(TENANT)
    m = _mundo((f, telegram()))
    esperas = Esperas()
    proc, tg, _ = _procesador(m, Telegram({CHAT: 401}), esperar=esperas)
    salida = await _procesar(proc, f)
    assert esperas.segundos == [] and len(tg.pedidos) == 1 and salida.tipo == "fallo"


async def test_las_filas_del_mismo_tenant_comparten_la_lectura_del_token_del_lote():
    filas = [fila(TENANT) for _ in range(3)]
    m = _mundo(*[(f, telegram()) for f in filas])
    proc, tg, _ = _procesador(m)
    lote = CredencialesDelLote()
    for f in filas:
        await proc.procesar(f, lote)
    assert len(tg.pedidos) == 3
    assert m.lecturas_de_secret == [str(TENANT)]  # una sola lectura por tenant y lote
    otra = fila(TENANT)
    m.poner(otra, telegram())
    await proc.procesar(otra, CredencialesDelLote())
    assert m.lecturas_de_secret == [str(TENANT)] * 2  # el lote siguiente vuelve a leerlo (toma una rotación)


# --- Sin a quién enviar -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("destinos", "motivo"),
    [
        (None, "turno_inexistente"),
        ([telegram(tenant_active=False), email(tenant_active=False)], "tenant_inactivo"),
        ([sin_canal(anonimizada=True)], "cliente_sin_destinatario"),
        ([sin_canal()], "sin_destinatarios"),
    ],
)
async def test_sin_a_quien_avisar_la_fila_se_cierra_failed_con_el_motivo_y_no_se_envia(destinos, motivo):
    f = fila(TENANT)
    m = _mundo((f, destinos))
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("descartada", motivo)
    assert _cierre(m, f)[:2] == ("failed", motivo)
    assert tg.pedidos == [] and correo.enviados == [] and m.entregas == {}


async def test_un_destinatario_vacio_de_un_aviso_al_negocio_se_cierra_failed():
    f = fila(TENANT, "aviso_negocio_reserva", negocio=True)
    m = _mundo((f, [sin_canal(destino_fila="negocio")]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).motivo == "sin_destinatarios" and correo.enviados == []


async def test_una_plantilla_que_no_es_un_aviso_de_turno_se_descarta():
    f = fila(TENANT, "plantilla_inexistente")
    m = _mundo((f, [telegram()]))
    proc, tg, _ = _procesador(m)
    assert (await _procesar(proc, f)).motivo == "plantilla_desconocida" and tg.pedidos == []


# --- Cambio de horario vencido con el turno cancelado (lo encola el job de vencimiento) ----------------------------


def _fila_de_cambio_vencido(template, *, negocio=False):
    """Una fila con los params exactos que encola `revert_expired_booking_changes` para cada plantilla."""
    f = fila(TENANT, template, negocio=negocio)
    params = {"booking_id": str(uuid.uuid4()), "inicio": INICIO.isoformat()}
    if not negocio:
        params["inicio_propuesto"] = (INICIO + timedelta(hours=5)).isoformat()
    return {**f, "params": json.dumps(params)}


@pytest.mark.parametrize(
    ("template", "negocio"),
    [("cambio_horario_vencido_cancelado", False), ("aviso_negocio_cambio_vencido_cancelado", True)],
)
def test_los_params_que_encola_el_job_pasan_la_validacion_del_enviador(template, negocio):
    from turnos_negocio.parametros_aviso import validar_parametros_del_aviso

    parametros = validar_parametros_del_aviso(_fila_de_cambio_vencido(template, negocio=negocio))
    assert parametros.inicio == INICIO and (parametros.inicio_propuesto is None) is negocio


async def test_el_cambio_vencido_cancelado_sale_por_todos_los_canales_con_el_nombre_del_negocio():
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((_, cuerpo),) = tg.pedidos
    ((destinatario, asunto, texto),) = correo.enviados
    assert (destinatario, asunto) == (
        EMAIL_CLIENTE,
        "Tu turno fue cancelado: venció tu cambio de horario · Peluquería Sol",
    )
    assert cuerpo["text"] == texto
    assert "Peluquería Sol" in texto and "Corte de pelo" in texto and "cancelado" in texto
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))


async def test_el_cambio_vencido_cancelado_sin_nombre_de_negocio_igual_sale():
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    m = _mundo((f, [email(negocio_nombre=None)]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert "en el negocio venció" in correo.enviados[0][2]


async def test_el_aviso_al_negocio_del_cambio_vencido_va_al_personal_sin_datos_de_la_persona():
    f = _fila_de_cambio_vencido("aviso_negocio_cambio_vencido_cancelado", negocio=True)
    destinatario = destino("email", EMAIL_NEGOCIO, clave="neg:mail", destino_fila="negocio")
    m = _mundo((f, [destinatario]))
    proc, tg, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((a, asunto, texto),) = correo.enviados
    assert (a, asunto) == (
        EMAIL_NEGOCIO,
        "Se canceló un turno por un cambio de horario vencido · Peluquería Sol",
    )
    assert "Corte de pelo" in texto and "Ana" in texto and EMAIL_CLIENTE not in texto and tg.pedidos == []


_PLANTILLAS_DE_EMAIL = [
    ("reserva_confirmada", False),
    ("reserva_pendiente", False),
    ("turno_confirmado", False),
    ("turno_rechazado", False),
    ("turno_cancelado", False),
    ("turno_movido", False),
    ("turno_vencido", False),
    ("cambio_horario_aprobado", False),
    ("cambio_horario_rechazado", False),
    ("cambio_horario_vencido", False),
    ("cambio_horario_vencido_cancelado", False),
    ("aviso_negocio_reserva", True),
    ("aviso_negocio_cancelacion", True),
    ("aviso_negocio_movimiento", True),
    ("aviso_negocio_aprobacion", True),
    ("aviso_negocio_cambio_vencido_cancelado", True),
]


@pytest.mark.parametrize(("template", "negocio"), _PLANTILLAS_DE_EMAIL)
async def test_el_asunto_de_cada_aviso_por_email_lleva_el_nombre_del_negocio_de_la_fila(template, negocio):
    from turnos_negocio import asunto_aviso_turno

    f = fila(TENANT, template, negocio=negocio)
    destinatario = destino("email", EMAIL_NEGOCIO, clave="neg:mail", destino_fila="negocio") if negocio else email()
    m = _mundo((f, [destinatario]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((_, asunto, _),) = correo.enviados
    assert asunto == f"{asunto_aviso_turno(template)} · Peluquería Sol"


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        (None, "Tu turno fue confirmado"),
        ("", "Tu turno fue confirmado"),
        ("Sol\r\nBcc: x@y.test", "Tu turno fue confirmado · Sol Bcc: x@y.test"),
        ('Sol & "Luna" <b>', 'Tu turno fue confirmado · Sol & "Luna" <b>'),
        ("Uñas 💅", "Tu turno fue confirmado · Uñas 💅"),
    ],
)
async def test_un_nombre_de_negocio_vacio_o_con_caracteres_especiales_no_rompe_el_envio(nombre, esperado):
    f = fila(TENANT, "turno_confirmado")
    m = _mundo((f, [email(negocio_nombre=nombre)]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((_, asunto, _),) = correo.enviados
    assert asunto == esperado


async def test_un_nombre_de_negocio_larguisimo_se_acota_en_el_asunto_y_el_aviso_sale():
    f = fila(TENANT, "turno_confirmado")
    m = _mundo((f, [email(negocio_nombre="N" * 100_000)]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert len(correo.enviados[0][1]) < 120


async def test_el_aviso_por_telegram_no_cambia_con_el_nombre_del_negocio():
    f = fila(TENANT, "turno_confirmado")
    m = _mundo((f, [telegram()]))
    proc, tg, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert correo.enviados == [] and len(tg.pedidos) == 1


async def test_reprocesar_el_cambio_vencido_cancelado_no_repite_lo_ya_entregado():
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m)
    await _procesar(proc, f)
    m.poner(f, [telegram(entregado=True), email(entregado=True)])
    await _procesar(proc, f)
    assert len(tg.pedidos) == 1 and len(correo.enviados) == 1


async def test_el_cambio_vencido_cancelado_de_un_negocio_inactivo_o_ficha_anonimizada_no_sale():
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    for cambios, motivo in (
        ({"tenant_active": False}, "tenant_inactivo"),
        ({"anonimizada": True}, "cliente_sin_destinatario"),
    ):
        m = _mundo((f, [email(**cambios)]))
        proc, _, correo = _procesador(m)
        assert (await _procesar(proc, f)).motivo == motivo and correo.enviados == []


# --- Payload (`params`) inválido ----------------------------------------------------------------------------------

SECRETO_EN_PARAMS = "dato-personal-que-no-debe-salir"
PARAMS_INVALIDOS = [
    pytest.param("{}", id="objeto_vacio"),
    pytest.param("[]", id="lista"),
    pytest.param("null", id="nulo"),
    pytest.param("no es json", id="no_es_json"),
    pytest.param(json.dumps({"booking_id": SECRETO_EN_PARAMS}), id="booking_id_mal_formado"),
    pytest.param(json.dumps({"booking_id": 7, "inicio": SECRETO_EN_PARAMS}), id="tipos_erroneos"),
    pytest.param(json.dumps({"booking_id": str(uuid.uuid4()), "inicio": "2031-03-01T10:00:00"}), id="inicio_sin_zona"),
    pytest.param(json.dumps({"booking_id": str(uuid.uuid4()), "relleno": "x" * 100_000}), id="enorme"),
]


@pytest.mark.parametrize("params", PARAMS_INVALIDOS)
@pytest.mark.parametrize("plantilla", ["turno_confirmado", "aviso_negocio_reserva", "sincronizacion_calendar"])
async def test_un_payload_invalido_va_directo_a_failed_sin_gastar_reintentos_ni_enviar(params, plantilla):
    f = {**fila(TENANT, plantilla, intentos=1), "params": params}
    m = _mundo((f, [telegram(), email()]))
    reportes = Reportes()
    proc, tg, correo = _procesador(m, reportes=reportes)
    salida = await _procesar(proc, f)
    assert (salida.tipo, salida.motivo) == ("descartada", "payload_invalido")
    # `failed` de una vez (nunca `pending` con reintento, aunque queden reclamos) y el motivo no lleva datos
    assert _cierre(m, f) == ("failed", "payload_invalido", None, str(TENANT))
    assert tg.pedidos == [] and correo.enviados == [] and m.entregas == {}
    assert m.lecturas == []  # ni siquiera se consultó el turno ni los destinatarios
    assert SECRETO_EN_PARAMS not in repr(reportes.items)


async def test_el_payload_invalido_se_registra_sin_datos_personales(caplog):
    f = {**fila(TENANT), "params": json.dumps({"booking_id": SECRETO_EN_PARAMS})}
    m = _mundo((f, [telegram()]))
    proc, _, _ = _procesador(m)
    with caplog.at_level(logging.INFO, logger="enviador_app.procesador"):
        await _procesar(proc, f)
    (registro,) = [r for r in caplog.records if r.getMessage() == "outbox_payload_invalido"]
    assert registro.campos_invalidos == ["booking_id"] and registro.outbox_id == str(f["id"])
    assert SECRETO_EN_PARAMS not in caplog.text


async def test_un_payload_invalido_no_frena_a_la_fila_siguiente():
    mala = {**fila(TENANT), "params": "{}"}
    buena = fila(TENANT)
    m = _mundo((mala, [telegram()]), (buena, [telegram()]))
    proc, tg, _ = _procesador(m)
    assert (await _procesar(proc, mala)).motivo == "payload_invalido"
    assert (await _procesar(proc, buena)).tipo == "enviada"
    assert tg.chats == [CHAT]


async def test_los_campos_de_mas_en_los_params_no_impiden_el_envio():
    f = {
        **fila(TENANT),
        "params": json.dumps({"booking_id": str(uuid.uuid4()), "inicio": "2031-03-01T10:00:00+00:00", "nuevo": [1]}),
    }
    m = _mundo((f, [telegram()]))
    proc, tg, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada" and tg.chats == [CHAT]


# --- Fila reclamada por otra instancia / cierre -------------------------------------------------------------------


async def test_si_otra_instancia_ya_cerro_la_fila_el_cierre_no_la_pisa():
    f = fila(TENANT)
    m = _mundo((f, [telegram()]))
    m.cierres_perdidos.add(f["id"])
    proc, _, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "cerrada"


async def test_si_el_cierre_falla_la_fila_queda_pending_y_no_corta_el_proceso(caplog):
    f = fila(TENANT)
    m = _mundo((f, [telegram()]))
    m.falla_cierre = RuntimeError("base caída")
    proc, tg, _ = _procesador(m)
    with caplog.at_level(logging.WARNING):
        salida = await _procesar(proc, f)
    assert salida.tipo == "cerrada" and tg.chats == [CHAT]
    assert any(r.getMessage() == "outbox_sin_cerrar" for r in caplog.records)


async def test_si_no_se_puede_resolver_el_error_sube_para_que_lo_cuente_quien_llama():
    f = fila(TENANT)
    m = _mundo((f, [telegram()]))
    m.falla_resolver = True
    proc, tg, _ = _procesador(m)
    with pytest.raises(RuntimeError):
        await _procesar(proc, f)
    assert tg.pedidos == [] and m.cierres == []


async def test_si_falla_el_registro_en_notifications_log_el_envio_sale_igual_y_una_sola_vez(caplog):
    f = fila(TENANT)
    m = _mundo((f, [telegram()]))
    m.falla_registro_envio = RuntimeError("log caído")
    proc, tg, _ = _procesador(m)
    with caplog.at_level(logging.WARNING):
        salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and len(tg.pedidos) == 1
    assert any(r.getMessage() == "registro_de_envio_fallido" for r in caplog.records)


async def test_si_no_se_puede_registrar_la_entrega_se_cuenta_pero_no_se_pierde_el_envio(caplog):
    f = fila(TENANT)
    m = _mundo((f, [telegram()]))
    m.falla_registrar_entrega = RuntimeError("base caída")
    proc, tg, _ = _procesador(m)
    with caplog.at_level(logging.WARNING):
        salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and len(tg.pedidos) == 1
    assert salida.canales[0].registrada is False
    assert any(r.getMessage() == "entrega_sin_registrar" for r in caplog.records)


async def test_un_error_inesperado_en_un_canal_no_impide_el_otro():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]))

    class CorreoRoto(CorreoSimulado):
        async def enviar(self, *a, **k):
            raise RuntimeError("falla con " + EMAIL_CLIENTE)

    proc, tg, _ = _procesador(m, correo=CorreoRoto(), backoff=())
    salida = await _procesar(proc, f)
    assert tg.chats == [CHAT]
    mail = [c for c in salida.canales if c.canal == "email"][0]
    assert mail.estado == "failed" and "interno" in mail.motivo
    assert EMAIL_CLIENTE not in json.dumps(
        [c.motivo for c in salida.canales]
    )  # el texto de la excepción no se arrastra


# --- Avisos al negocio -----------------------------------------------------------------------------------------------


async def test_un_aviso_al_negocio_va_por_email_a_cada_destinatario_y_no_toca_notifications_log():
    f = fila(TENANT, "aviso_negocio_reserva", negocio=True)
    otro = "socia@negocio.test"
    m = _mundo(
        (
            f,
            [
                destino("email", EMAIL_NEGOCIO, clave="tu:1:email", destino_fila="negocio"),
                destino("email", otro, clave="tu:2:email", destino_fila="negocio"),
            ],
        )
    )
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada" and tg.pedidos == []
    assert sorted(d for d, _, _ in correo.enviados) == sorted([EMAIL_NEGOCIO, otro])
    assert {a for _, a, _ in correo.enviados} == {"Nueva reserva · Peluquería Sol"}
    assert "Nueva reserva: Corte de pelo con Ana" in correo.enviados[0][2]
    assert m.registros == []  # no hay ficha de cliente: `record_notification_attempt` no aplica
    assert set(m.entregas) == {(f["id"], "tu:1:email"), (f["id"], "tu:2:email")}


async def test_un_destinatario_del_negocio_que_falla_no_impide_a_los_demas():
    f = fila(TENANT, "aviso_negocio_cancelacion", negocio=True)
    m = _mundo(
        (
            f,
            [
                destino("email", EMAIL_NEGOCIO, clave="tu:1:email", destino_fila="negocio"),
                destino("email", "otra@negocio.test", clave="tu:2:email", destino_fila="negocio"),
            ],
        )
    )
    proc, _, correo = _procesador(m, correo=CorreoSimulado({EMAIL_NEGOCIO: error_email(422)}))
    salida = await _procesar(proc, f)
    assert len(correo.enviados) == 2 and salida.tipo == "enviada"


# --- Registro en notifications_log y aislamiento -------------------------------------------------------------------


async def test_cada_registro_de_envio_lleva_el_tenant_de_la_fila_y_su_canal():
    otro_tenant = uuid.uuid4()
    f1, f2 = fila(TENANT), fila(otro_tenant)
    m = _mundo((f1, [telegram(), email()]), (f2, [telegram(), email()]))
    proc, _, _ = _procesador(m)
    for f in (f1, f2):
        await _procesar(proc, f)
    por_tenant = {}
    for ctx, cliente, canal, plantilla, estado in m.registros:
        por_tenant.setdefault(ctx, set()).add((cliente, canal, plantilla, estado))
    assert set(por_tenant) == {str(TENANT), str(otro_tenant)}
    for f in (f1, f2):
        assert por_tenant[str(f["tenant_id"])] == {
            (f["end_customer_id"], canal, "turno_confirmado", estado)
            for canal in ("telegram", "email")
            for estado in ("pending", "sent")
        }
    # cierre y entregas, con el contexto de la fila
    assert {c[4] for c in m.cierres if c[0] == f1["id"]} == {str(TENANT)}
    assert {e[0] for e in m.entregas_llamadas if e[1] == f2["id"]} == {str(otro_tenant)}


async def test_cada_tenant_envia_con_su_propio_token():
    otro = uuid.uuid4()
    f1, f2 = fila(TENANT), fila(otro)
    m = Mundo()
    for f in (f1, f2):
        m.poner(f, telegram())
    m.con_bot(TENANT, "111111:token-del-primero")
    m.con_bot(otro, "222222:token-del-segundo")
    proc, tg, _ = _procesador(m)
    lote = CredencialesDelLote()
    await proc.procesar(f1, lote)
    await proc.procesar(f2, lote)
    assert [
        "/bot111111:token-del-primero/" in tg.pedidos[0][0],
        "/bot222222:token-del-segundo/" in tg.pedidos[1][0],
    ] == [
        True,
        True,
    ]


# --- Llamadas externas fuera de la transacción ------------------------------------------------------------------


async def test_ninguna_llamada_externa_ocurre_con_una_transaccion_abierta():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(
        m, Telegram({CHAT: 500}, mundo=m), CorreoSimulado({EMAIL_CLIENTE: error_email(503)}, mundo=m)
    )
    await _procesar(proc, f)
    assert len(m.http_con_tx) == len(tg.pedidos) + len(correo.enviados) > 2
    assert set(m.http_con_tx) == {0}
    assert m.tx_abiertas == 0


# --- Tope de destinatarios ----------------------------------------------------------------------------------------


def _formato_jsonb(entregas):
    """El texto que da Postgres para un jsonb: claves ordenadas por largo y luego por contenido, `", "` y `": "`."""
    partes = []
    for clave in sorted(entregas, key=lambda k: (len(k), k)):
        v = entregas[clave]
        interior = ", ".join(f'"{k}": {json.dumps(v[k])}' for k in sorted(v, key=lambda k: (len(k), k)))
        partes.append(f'"{clave}": {{{interior}}}')
    return "{" + ", ".join(partes) + "}"


def test_las_entregas_de_la_cantidad_maxima_de_destinatarios_caben_en_el_limite_de_la_tabla():
    from enviador_app.procesador import MAX_CODIGO_ERROR

    peor = {
        f"tu:{uuid.uuid4()}:email": {
            "estado": "failed",
            "error": "x" * MAX_CODIGO_ERROR,
            "at": "2026-11-28T13:12:43.431624+00:00",
        }
        for _ in range(MAX_DESTINATARIOS_POR_FILA)
    }
    assert len(_formato_jsonb(peor)) <= 16000 - 1000  # el CHECK de `notification_outbox.entregas` y un margen


async def test_con_mas_destinatarios_que_el_tope_solo_se_envia_hasta_el_tope_y_se_reporta():
    f = fila(TENANT, "aviso_negocio_reserva", negocio=True)
    exceso = MAX_DESTINATARIOS_POR_FILA + 20
    m = _mundo(
        (
            f,
            [
                destino("email", f"p{i}@negocio.test", clave=f"tu:{i:03d}:email", destino_fila="negocio")
                for i in range(exceso)
            ],
        )
    )
    reportes = Reportes()
    proc, _, correo = _procesador(m, reportes=reportes)
    salida = await _procesar(proc, f)
    assert len(correo.enviados) == MAX_DESTINATARIOS_POR_FILA and salida.tipo == "enviada"
    assert [e[1]["motivo"] for e in reportes.items] == ["destinatarios_excedidos"]
    assert "negocio.test" not in json.dumps([(d, {k: str(v) for k, v in e.items()}) for d, e in reportes.items])


def test_el_codigo_corto_de_error_no_pasa_del_maximo_de_la_tabla():
    from platform_notifications import ErrorEnvio

    from enviador_app.procesador import MAX_CODIGO_ERROR, _codigo_corto

    assert len(_codigo_corto(ErrorEnvio("x", "y", estado_http=503))) <= MAX_CODIGO_ERROR
    assert _codigo_corto(None) == "interno" and _codigo_corto(ErrorEnvio("red", "x")) == "red"


# --- Un fallo permanente no se reintenta nunca ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("codigo", "permanente"),
    [
        ("http_400", True),
        ("http_403", True),
        ("http_422", True),
        ("sin_integracion", True),
        ("http_429", False),
        ("http_500", False),
        ("http_503", False),
        ("red", False),
        ("plazo", False),
        ("interno", False),
        (None, False),
    ],
)
def test_que_codigos_de_entregas_son_fallos_permanentes(codigo, permanente):
    assert es_codigo_permanente(codigo) is permanente


async def test_dos_pasadas_con_un_canal_permanente_y_otro_transitorio_piden_una_sola_vez_al_permanente():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m, Telegram({CHAT: 403}), CorreoSimulado({EMAIL_CLIENTE: error_email(503)}, mundo=m))
    primera = await _procesar(proc, f)
    assert primera.tipo == "reprogramada"
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "http_403")

    correo.errores.clear()  # el email se recupera
    f["attempts"] = 2
    segunda = await _procesar(proc, f)
    assert len(tg.pedidos) == 1  # el 403 no se vuelve a pedir
    assert [c.canal for c in segunda.canales] == ["email"]
    assert segunda.tipo == "enviada" and m.cierres[-1][1] == "sent"  # el segundo cierre (el primero reprogramó)
    telegram_en_el_log = [r for r in m.registros if r[2] == "telegram"]
    assert sorted(r[4] for r in telegram_en_el_log) == ["failed", "pending"]  # un único intento: pending y failed


async def test_con_todos_los_canales_ya_fallados_de_forma_permanente_la_fila_se_cierra_failed_sin_enviar():
    f = fila(TENANT, intentos=2)
    m = _mundo((f, [telegram(), email()]))
    m.entregas[(f["id"], "cc:tg")] = ("failed", "http_403")
    m.entregas[(f["id"], "cc:mail")] = ("failed", "http_422")
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert tg.pedidos == [] and correo.enviados == []
    assert salida.tipo == "fallo" and _cierre(m, f)[:2] == ("failed", "canales_con_fallo_permanente")


async def test_un_canal_con_fallo_transitorio_registrado_si_se_reintenta():
    f = fila(TENANT, intentos=2)
    m = _mundo((f, [telegram()]))
    m.entregas[(f["id"], "cc:tg")] = ("failed", "http_503")
    proc, tg, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada" and len(tg.pedidos) == 1


# --- Plazo de la fila ---------------------------------------------------------------------------------------------


class CorreoColgado(CorreoSimulado):
    async def enviar(self, destino_, asunto, texto, html=None, *, clave_idempotencia=None):
        self.enviados.append((destino_, asunto, texto))
        await asyncio.sleep(3600)


async def test_el_canal_que_agota_el_plazo_queda_failed_en_entregas_y_en_el_log_y_la_fila_se_reprograma(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram(), email()]))
    correo = CorreoColgado(mundo=m)
    proc, tg, _ = _procesador(m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA)
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: correo.enviados and _telegram_enviado(m, f))
    assert tg.chats == [CHAT]
    assert salida.tipo == "reprogramada" and _cierre(m, f)[:3:2] == ("pending", REINTENTO)
    assert m.entregas[(f["id"], "cc:mail")] == ("failed", "plazo")
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None)
    estados_del_email = [r[4] for r in m.registros if r[2] == "email"]
    assert estados_del_email[-1] == "failed"  # nunca queda `pending`
    assert m.tx_abiertas == 0


async def test_el_plazo_agotado_en_el_ultimo_intento_cierra_la_fila_segun_lo_entregado(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, [telegram(), email()]))
    correo = CorreoColgado(mundo=m)
    proc, _, _ = _procesador(m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA)
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: correo.enviados and _telegram_enviado(m, f))
    assert salida.tipo == "enviada" and _cierre(m, f)[0] == "sent"  # el Telegram salió
    g = fila(TENANT, intentos=MAX_INTENTOS)
    m2 = _mundo((g, [email()]))
    correo2 = CorreoColgado(mundo=m2)
    plazo.vencido.clear()
    proc2, _, _ = _procesador(m2, correo=correo2, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA)
    segunda = await plazo.vencer_tras(_procesar(proc2, g), lambda: correo2.enviados)
    assert segunda.tipo == "fallo" and _cierre(m2, g)[0] == "failed"


async def test_el_canal_que_espera_su_cupo_cuando_vence_el_plazo_no_deja_rastro_de_envio(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [email(), telegram()]))
    correo = CorreoColgado(mundo=m)
    proc, tg, _ = _procesador(m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, concurrencia_envios=1)
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: correo.enviados and esperan(proc._cupos_envio) == 1)
    # el email tomó el único cupo y se colgó; Telegram nunca empezó: no hay pedido, ni entrega, ni fila en el log
    assert tg.pedidos == [] and [c.codigo for c in salida.canales] == ["plazo", "plazo"]
    assert (f["id"], "cc:tg") not in m.entregas and not [r for r in m.registros if r[2] == "telegram"]
    assert salida.tipo == "reprogramada"


async def test_cerrar_agotada_en_el_ultimo_reclamo_cierra_segun_las_entregas_registradas():
    con_entrega = fila(TENANT, intentos=MAX_INTENTOS)
    sin_entrega = fila(TENANT, intentos=MAX_INTENTOS)
    m = Mundo()
    m.entregas[(con_entrega["id"], "cc:tg")] = ("sent", None)
    m.entregas[(sin_entrega["id"], "cc:tg")] = ("failed", "http_503")
    proc, _, _ = _procesador(m)
    assert await proc.cerrar_agotada(con_entrega) is True and await proc.cerrar_agotada(sin_entrega) is True
    assert _cierre(m, con_entrega)[:2] == ("sent", "plazo")
    assert _cierre(m, sin_entrega)[:2] == ("failed", "plazo")


async def test_cerrar_agotada_con_reclamos_disponibles_no_toca_la_fila():
    f = fila(TENANT, intentos=1)
    m = Mundo()
    proc, _, _ = _procesador(m)
    assert await proc.cerrar_agotada(f) is False and m.cierres == []


# --- Concurrencia de envíos ---------------------------------------------------------------------------------------


class CorreoMedido(CorreoSimulado):
    """Mide cuántos pedidos externos hay en curso a la vez."""

    def __init__(self):
        super().__init__()
        self.en_curso = 0
        self.maximo = 0
        self.soltar = asyncio.Event()

    async def enviar(self, destino_, asunto, texto, html=None, *, clave_idempotencia=None):
        self.en_curso += 1
        self.maximo = max(self.maximo, self.en_curso)
        try:
            await self.soltar.wait()
            self.enviados.append((destino_, asunto, texto))
        finally:
            self.en_curso -= 1


async def _al_llegar_al_tope(correo, proc, total, procesando):
    """Retiene los envíos hasta que los `total` llegaron (en curso o esperando cupo) y recién ahí suelta."""
    tarea = asyncio.ensure_future(procesando)
    await hasta(lambda: correo.en_curso + esperan(proc._cupos_envio) == total)
    correo.soltar.set()
    return await asyncio.wait_for(tarea, CORTE_SI_SE_CUELGA_SEG)


def _destinatarios_del_negocio(n, prefijo="p"):
    return [
        destino("email", f"{prefijo}{i}@negocio.test", clave=f"tu:{prefijo}{i:03d}:email", destino_fila="negocio")
        for i in range(n)
    ]


async def test_una_fila_con_muchos_destinatarios_no_supera_el_tope_de_envios_simultaneos():
    f = fila(TENANT, "aviso_negocio_reserva", negocio=True)
    m = _mundo((f, _destinatarios_del_negocio(40)))
    correo = CorreoMedido()
    proc, _, _ = _procesador(m, correo=correo, concurrencia_envios=4)
    salida = await _al_llegar_al_tope(correo, proc, 40, _procesar(proc, f))
    assert len(correo.enviados) == 40 and salida.tipo == "enviada"
    assert correo.maximo == 4  # llegó al tope y no lo pasó


async def test_varias_filas_comparten_el_tope_de_envios_simultaneos():
    filas = [fila(TENANT, "aviso_negocio_reserva", negocio=True) for _ in range(5)]
    m = _mundo(*[(f, _destinatarios_del_negocio(10, f"f{i}")) for i, f in enumerate(filas)])
    correo = CorreoMedido()
    proc, _, _ = _procesador(m, correo=correo, concurrencia_envios=6)
    lote = CredencialesDelLote()
    salidas = await _al_llegar_al_tope(correo, proc, 50, asyncio.gather(*(proc.procesar(f, lote) for f in filas)))
    assert len(correo.enviados) == 50 and {s.tipo for s in salidas} == {"enviada"}
    assert correo.maximo == 6


# --- Cortes en los puntos límite: el proveedor ya aceptó, el registro, sin credencial, sin rastro ------------------


def _telegram_enviado(m, f):
    return m.entregas.get((f["id"], "cc:tg")) == ("sent", None)


def _registros_de(m, canal):
    return [r[4] for r in m.registros if r[2] == canal]


async def test_si_cortan_mientras_se_escribe_sent_en_el_log_el_mensaje_queda_enviado_y_no_se_reenvia(monkeypatch):
    """El proveedor ya aceptó el mensaje cuando cae el plazo, justo en `record_notification_attempt(sent)`."""
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.colgar_sent_una_vez = True
    proc, tg, _ = _procesador(m, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, plazo_registro_seg=2.0)
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: not m.colgar_sent_una_vez)
    assert [(c.canal, c.estado) for c in salida.canales] == [("telegram", "sent")]
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None)  # no `failed`/`plazo`
    assert _registros_de(m, "telegram") == ["pending", "sent"]  # el log no queda `pending`
    assert salida.tipo == "enviada" and _cierre(m, f)[0] == "sent" and m.tx_abiertas == 0
    # la pasada siguiente (otro reclamo) no reenvía: la entrega figura `sent`
    f["attempts"] = 2
    await _procesar(proc, f)
    assert len(tg.pedidos) == 1


async def test_si_cortan_entre_el_envio_y_el_registro_de_la_entrega_esta_se_registra_igual(monkeypatch):
    plazo, corte = PlazoDeFila(monkeypatch), RondasDelCorte(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.sostener_entrega = asyncio.Event()  # la escritura de la entrega tarda más que el plazo de la fila
    proc, tg, _ = _procesador(m, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, plazo_registro_seg=CORTE_SI_SE_CUELGA_SEG)
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await hasta(lambda: m.entregas_en_vuelo > 0)
    plazo.vencido.set()
    await hasta(lambda: corte.rondas == 2)  # el canal recibió el corte con la entrega todavía en vuelo
    m.sostener_entrega.set()
    salida = await tarea
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None)
    assert [(c.estado, c.registrada) for c in salida.canales] == [("sent", True)]
    assert salida.tipo == "enviada" and len(tg.pedidos) == 1 and m.tx_abiertas == 0


async def test_si_la_base_no_responde_al_registrar_la_entrega_el_corte_no_cuelga_ni_deja_una_transaccion_abierta(
    monkeypatch,
):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.demora_entrega = 3600  # la base no contesta
    proc, tg, _ = _procesador(m, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, plazo_registro_seg=0.5)
    # lo acota el plazo de la escritura
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: m.entregas_en_vuelo > 0)
    assert [(c.estado, c.registrada) for c in salida.canales] == [("sent", False)]  # enviado, entrega sin registrar
    assert (f["id"], "cc:tg") not in m.entregas and m.tx_abiertas == 0 and len(tg.pedidos) == 1


async def test_sin_integracion_el_fallo_queda_en_notifications_log_aunque_el_email_salga():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]), bot=False)
    proc, tg, correo = _procesador(m)
    await _procesar(proc, f)
    assert tg.pedidos == [] and len(correo.enviados) == 1
    assert _registros_de(m, "telegram") == ["failed"]  # una fila `failed` en el panel
    assert _registros_de(m, "email") == ["pending", "sent"]
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "sin_integracion")


async def test_una_credencial_invalida_tambien_deja_el_fallo_en_notifications_log():
    f = fila(TENANT)
    m = _mundo((f, [telegram()]), bot=False)
    m.integraciones[str(TENANT)] = json.dumps({"webhook_secret": "x"})
    proc, _, _ = _procesador(m)
    await _procesar(proc, f)
    assert _registros_de(m, "telegram") == ["failed"]


async def test_un_aviso_al_negocio_sin_integracion_no_escribe_notifications_log():
    f = fila(TENANT, "aviso_negocio_reserva", negocio=True)
    m = _mundo((f, [destino("email", EMAIL_NEGOCIO, clave="tu:1:email", destino_fila="negocio")]), bot=False)
    proc, _, _ = _procesador(m)
    await _procesar(proc, f)
    assert m.registros == []


async def test_en_el_ultimo_reclamo_el_canal_que_esperaba_su_cupo_queda_failed_con_su_rastro(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, [email(), telegram()]))
    correo = CorreoColgado(mundo=m)
    proc, tg, _ = _procesador(m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, concurrencia_envios=1)
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: correo.enviados and esperan(proc._cupos_envio) == 1)
    assert tg.pedidos == []  # nunca llegó a enviar
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "plazo")
    assert m.entregas[(f["id"], "cc:mail")] == ("failed", "plazo")
    assert _registros_de(m, "telegram") == ["failed"] and _registros_de(m, "email")[-1] == "failed"
    assert salida.tipo == "fallo" and _cierre(m, f)[0] == "failed"


async def test_en_un_reclamo_intermedio_el_canal_que_esperaba_su_cupo_no_deja_rastro_y_sale_en_la_pasada_siguiente(
    monkeypatch,
):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=2)
    m = _mundo((f, [email(), telegram()]))
    correo = CorreoColgado(mundo=m)
    proc, tg, _ = _procesador(m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, concurrencia_envios=1)
    await plazo.vencer_tras(_procesar(proc, f), lambda: correo.enviados and esperan(proc._cupos_envio) == 1)
    assert (f["id"], "cc:tg") not in m.entregas and _registros_de(m, "telegram") == []
    assert _cierre(m, f)[0] == "pending"
    proc2, tg2, _ = _procesador(m, tg=tg)
    f["attempts"] = 3
    await _procesar(proc2, f)  # la pasada siguiente: Telegram sale (el email ya quedó `failed`/`plazo`, transitorio)
    assert len(tg.pedidos) == 1


async def test_en_el_ultimo_reclamo_el_canal_cortado_mientras_se_lee_el_token_deja_su_rastro(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, [telegram()]))
    m.colgar_lectura_token = True
    proc, tg, _ = _procesador(m, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA)
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: m.lecturas_colgadas > 0)
    assert tg.pedidos == [] and m.tx_abiertas == 0
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "plazo") and _registros_de(m, "telegram") == ["failed"]
    assert salida.tipo == "fallo"


async def test_si_cancelan_la_fila_entera_en_el_ultimo_reclamo_los_canales_dejan_su_rastro():
    """El bucle o el apagado cancelan `procesar`: cada canal cortado deja constancia antes de seguir la cancelación."""
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, [email(), telegram()]))
    correo = CorreoColgado(mundo=m)
    proc, _, _ = _procesador(m, correo=correo, concurrencia_envios=1)
    tarea = asyncio.ensure_future(_procesar(proc, f))
    # el email está en vuelo y Telegram espera el cupo
    await hasta(lambda: correo.enviados and esperan(proc._cupos_envio) == 1)
    tarea.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert m.entregas[(f["id"], "cc:mail")] == ("failed", "plazo")
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "plazo")
    assert _registros_de(m, "email")[-1] == "failed" and _registros_de(m, "telegram") == ["failed"]
    assert m.tx_abiertas == 0


async def test_si_cancelan_la_fila_entera_con_el_mensaje_ya_aceptado_queda_sent(monkeypatch):
    corte = RondasDelCorte(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.sostener_entrega = asyncio.Event()
    proc, tg, _ = _procesador(m, plazo_registro_seg=CORTE_SI_SE_CUELGA_SEG)
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await hasta(lambda: m.entregas_en_vuelo > 0)  # el mensaje ya salió y se está escribiendo la entrega
    tarea.cancel()
    await hasta(lambda: corte.rondas == 2)  # el corte llegó hasta el canal que está escribiendo
    m.sostener_entrega.set()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None) and len(tg.pedidos) == 1
    assert _registros_de(m, "telegram") == ["pending", "sent"]


# --- Lectura del token, segundo corte, limpieza acotada y `sent` que vence su plazo ----------------------------------


async def test_si_la_lectura_del_token_falla_por_la_base_el_canal_queda_failed_tambien_en_notifications_log():
    f = fila(TENANT)
    m = _mundo((f, [telegram(), email()]))
    m.falla_lectura_token = RuntimeError("base caída")
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert tg.pedidos == [] and len(correo.enviados) == 1
    assert _registros_de(m, "telegram") == ["failed"]  # visible en el panel, no solo en `entregas`
    assert m.entregas[(f["id"], "cc:tg")] == ("failed", "lectura_token")
    # un fallo de la base no es permanente: la fila se reprograma y la pasada siguiente lo reintenta
    assert salida.tipo == "reprogramada" and _cierre(m, f)[0] == "pending"
    m.falla_lectura_token = None
    f["attempts"] = 2
    proc2, tg2, _ = _procesador(m)
    await _procesar(proc2, f)
    assert len(tg2.pedidos) == 1 and m.entregas[(f["id"], "cc:tg")] == ("sent", None)


async def test_un_segundo_corte_mientras_el_canal_espera_su_cierre_no_lo_suelta(monkeypatch):
    """Cancelan `procesar` dos veces: la segunda llega mientras la escritura de la entrega todavía está en curso."""
    corte = RondasDelCorte(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.sostener_entrega = asyncio.Event()
    proc, tg, _ = _procesador(m, plazo_registro_seg=CORTE_SI_SE_CUELGA_SEG)
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await hasta(lambda: m.entregas_en_vuelo > 0)  # el mensaje ya salió y se está escribiendo la entrega
    tarea.cancel()
    await hasta(lambda: corte.rondas == 2)  # el primer corte espera el cierre del canal
    tarea.cancel()
    await hasta(lambda: corte.rondas == 3)  # el segundo llegó y se volvió a esperar
    m.sostener_entrega.set()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    # al terminar la tarea no queda nada suelto: la entrega y el log ya están escritos y ninguna transacción abierta
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None) and _registros_de(m, "telegram") == ["pending", "sent"]
    assert m.tx_abiertas == 0 and len(tg.pedidos) == 1


async def test_un_segundo_corte_tras_vencer_el_plazo_de_la_fila_tampoco_suelta_el_cierre(monkeypatch):
    plazo, corte = PlazoDeFila(monkeypatch), RondasDelCorte(monkeypatch)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.sostener_entrega = asyncio.Event()
    proc, tg, _ = _procesador(m, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, plazo_registro_seg=CORTE_SI_SE_CUELGA_SEG)
    tarea = asyncio.ensure_future(_procesar(proc, f))
    await hasta(lambda: m.entregas_en_vuelo > 0)
    plazo.vencido.set()
    await hasta(lambda: corte.rondas == 2)  # el plazo venció y el canal cortado está cerrando lo suyo
    tarea.cancel()
    await hasta(lambda: corte.rondas == 3)  # el segundo corte llegó y se volvió a esperar
    m.sostener_entrega.set()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None) and m.tx_abiertas == 0


def _muchos_emails(cantidad):
    return [destino("email", f"p{i}@ejemplo.test", clave=f"cc:mail{i}") for i in range(cantidad)]


async def test_la_limpieza_de_los_canales_cortados_en_el_ultimo_reclamo_se_hace_en_paralelo(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=MAX_INTENTOS)
    destinos = _muchos_emails(40)
    m = _mundo((f, destinos))
    m.sostener_entrega = asyncio.Event()
    correo = CorreoColgado(mundo=m)
    proc, _, _ = _procesador(
        m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, plazo_registro_seg=30.0, concurrencia_envios=1
    )
    de_limpieza = observar_semaforos(monkeypatch)  # el de los envíos ya existe: solo los de la limpieza
    en_vuelo_y_en_cupo = lambda: correo.enviados and esperan(proc._cupos_envio) == 39  # noqa: E731
    tarea = asyncio.ensure_future(plazo.vencer_tras(_procesar(proc, f), en_vuelo_y_en_cupo))
    await hasta(lambda: m.entregas_en_vuelo == 1)  # primero, la del canal que estaba en vuelo
    m.sostener_entrega.set()
    m.sostener_entrega.clear()  # suelta esa sola: las de la limpieza quedan retenidas
    # los 39 que faltan llegaron: escribiendo o esperando su cupo
    await hasta(lambda: m.entregas_en_vuelo >= 10 and m.entregas_en_vuelo + esperan(*de_limpieza) == 39)
    m.sostener_entrega.set()
    salida = await tarea
    # 39 canales esperaban cupo y uno estaba en vuelo: se escriben de a diez a la vez (en serie, el máximo sería 1).
    # Se cuentan las que se superponen y no los segundos, que dependen de la carga de la máquina.
    assert m.entregas_a_la_vez == 10, m.entregas_a_la_vez
    assert {c.clave for c in salida.canales} == {d["clave"] for d in destinos}
    assert all(m.entregas[(f["id"], d["clave"])] == ("failed", "plazo") for d in destinos)
    assert salida.tipo == "fallo" and m.tx_abiertas == 0


async def test_la_limpieza_de_los_canales_cortados_tiene_un_tope_total_aunque_la_base_no_conteste(monkeypatch):
    plazo = PlazoDeFila(monkeypatch)
    f = fila(TENANT, intentos=MAX_INTENTOS)
    m = _mundo((f, _muchos_emails(40)))
    m.demora_entrega = 3600  # la base no contesta ninguna escritura de entrega
    correo = CorreoColgado(mundo=m)
    proc, _, _ = _procesador(
        m, correo=correo, plazo_fila_seg=PLAZO_QUE_VENCE_LA_PRUEBA, plazo_registro_seg=0.1, concurrencia_envios=1
    )
    salida = await plazo.vencer_tras(_procesar(proc, f), lambda: correo.enviados and esperan(proc._cupos_envio) == 39)
    # Cada tanda de diez dura un plazo y el tope son dos: las últimas no llegan a empezar. Se cuenta cuántas empezaron
    # y no los segundos, que dependen de la carga de la máquina.
    assert m.entregas_empezadas < 40, m.entregas_empezadas
    assert salida.tipo == "fallo" and m.tx_abiertas == 0
    assert all(c.estado == "failed" for c in salida.canales)


async def test_si_la_escritura_de_sent_vence_su_plazo_sin_corte_se_confirma_igual_al_terminar_el_envio():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [telegram()]))
    m.colgar_sent_una_vez = True  # la primera escritura de `sent` en el log no contesta y vence su propio plazo
    proc, tg, _ = _procesador(m, plazo_registro_seg=0.5)
    salida = await _procesar(proc, f)
    assert len(tg.pedidos) == 1 and salida.tipo == "enviada"
    assert _registros_de(m, "telegram") == ["pending", "sent"]  # el log no queda `pending` de un mensaje que salió
    assert m.entregas[(f["id"], "cc:tg")] == ("sent", None) and m.tx_abiertas == 0


# --- Idempotencia del email ------------------------------------------------------------------------------------------


class _CorreoQueExpiraUnaVez(CorreoSimulado):
    """Falla con un timeout (`ErrorEmail` sin estado) en el primer envío y acepta los siguientes."""

    async def enviar(self, destino_, asunto, texto, html=None, *, clave_idempotencia=None):
        await super().enviar(destino_, asunto, texto, html, clave_idempotencia=clave_idempotencia)
        if len(self.enviados) == 1:
            raise error_email(None)


async def test_un_timeout_del_email_seguido_del_reintento_manda_la_misma_clave():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [email()]))
    correo = _CorreoQueExpiraUnaVez(mundo=m)
    proc, _, _ = _procesador(m, correo=correo)
    salida = await _procesar(proc, f)
    assert salida.tipo == "enviada"
    assert len(correo.enviados) == 2
    assert correo.claves[0] == correo.claves[1] == f"{f['id']}:cc:mail"


async def test_el_reclamo_siguiente_de_la_fila_reusa_la_clave_del_primero():
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [email()]))
    correo = CorreoSimulado({EMAIL_CLIENTE: error_email(500)}, mundo=m)
    proc, _, _ = _procesador(m, correo=correo)
    assert (await _procesar(proc, f)).tipo == "reprogramada"
    f2 = {**f, "attempts": 2}
    await _procesar(proc, f2)
    assert len(set(correo.claves)) == 1 and correo.claves[0] == f"{f['id']}:cc:mail"


async def test_cada_destinatario_de_una_fila_tiene_su_propia_clave():
    f = fila(TENANT, "aviso_negocio_reserva", negocio=True)
    m = _mundo(
        (
            f,
            [
                destino("email", EMAIL_NEGOCIO, clave="tu:1:email", destino_fila="negocio"),
                destino("email", "socia@negocio.test", clave="tu:2:email", destino_fila="negocio"),
            ],
        )
    )
    proc, _, correo = _procesador(m)
    await _procesar(proc, f)
    assert sorted(correo.claves) == sorted([f"{f['id']}:tu:1:email", f"{f['id']}:tu:2:email"])


async def test_la_clave_de_idempotencia_no_lleva_la_direccion_ni_se_loguea(caplog):
    caplog.set_level(logging.DEBUG)
    f = fila(TENANT, intentos=1)
    m = _mundo((f, [email()]))
    proc, _, correo = _procesador(m)
    await _procesar(proc, f)
    assert EMAIL_CLIENTE not in correo.claves[0]
    assert correo.claves[0] not in caplog.text


# --- Aviso agrupado de cancelación (varios turnos de la misma persona en un solo mensaje) --------------------------


def _fila_agrupada(turnos, template="turno_cancelado"):
    from turnos_negocio import params_de_turnos_cancelados

    f = fila(TENANT, template)
    params = {"booking_id": str(uuid.uuid4()), "inicio": INICIO.isoformat(), **params_de_turnos_cancelados(turnos)}
    return {**f, "params": json.dumps(params)}


def _turnos_agrupados(cantidad):
    from turnos_negocio import TurnoCancelado

    return [TurnoCancelado(INICIO + timedelta(days=i), f"Servicio {i}") for i in range(cantidad)]


async def test_el_aviso_agrupado_sale_una_vez_por_cada_canal_con_la_lista_y_el_asunto_en_plural():
    f = _fila_agrupada(_turnos_agrupados(3))
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((_, cuerpo),) = tg.pedidos
    ((_, asunto, texto),) = correo.enviados
    assert asunto == "Tus turnos fueron cancelados · Peluquería Sol"
    assert cuerpo["text"] == texto
    assert texto.startswith("Se cancelaron tus 3 turnos:") and texto.count("\n- ") == 3
    assert "Servicio 0" in texto and "Servicio 2" in texto
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))


async def test_el_aviso_agrupado_de_un_solo_turno_usa_el_texto_y_el_asunto_individuales():
    f = _fila_agrupada(_turnos_agrupados(1))
    m = _mundo((f, [email()]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((_, asunto, texto),) = correo.enviados
    assert asunto == "Tu turno fue cancelado · Peluquería Sol"
    assert texto.startswith("Tu turno de Servicio 0 del ") and texto.endswith("fue cancelado.")


async def test_el_aviso_agrupado_con_el_tope_de_turnos_entra_en_el_limite_de_telegram():
    from turnos_negocio import LIMITE_MENSAJE, MAX_TURNOS_AGRUPADOS

    f = _fila_agrupada(_turnos_agrupados(MAX_TURNOS_AGRUPADOS))
    m = _mundo((f, [telegram()]))
    proc, tg, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert len(tg.pedidos[0][1]["text"]) <= LIMITE_MENSAJE


@pytest.mark.parametrize(
    "extra",
    [
        {"turnos": [[1, 3]], "servicios": ["a"]},  # posición fuera de lista
        {"turnos": []},
        {"turnos": [[1, 0]]},  # sin servicios
    ],
)
async def test_un_aviso_agrupado_malformado_va_a_cuarentena_sin_enviar_nada(extra):
    f = fila(TENANT, "turno_cancelado")
    f = {**f, "params": json.dumps({"booking_id": str(uuid.uuid4()), "inicio": INICIO.isoformat(), **extra})}
    m = _mundo((f, [telegram(), email()]))
    proc, tg, correo = _procesador(m)
    salida = await _procesar(proc, f)
    assert salida.motivo == "payload_invalido" and tg.pedidos == [] and correo.enviados == []


async def test_una_lista_de_turnos_en_otra_plantilla_se_descarta_sin_enviar():
    f = _fila_agrupada(_turnos_agrupados(2), template="turno_movido")
    m = _mundo((f, [telegram()]))
    proc, tg, _ = _procesador(m)
    salida = await _procesar(proc, f)
    assert salida.motivo == "payload_invalido" and tg.pedidos == []


def _sin_clave_negocio(destinatario):
    """El destino como lo devolvería una función que no trae el nombre del negocio."""
    return {k: v for k, v in destinatario.items() if k != "negocio_nombre"}


_NOMBRES_AUSENTES = ["__ausente__", None, "", "   ", "\t\n"]


def _destino_con_nombre(constructor, nombre):
    destinatario = constructor()
    if nombre == "__ausente__":
        return _sin_clave_negocio(destinatario)
    return {**destinatario, "negocio_nombre": nombre}


@pytest.mark.parametrize("nombre", _NOMBRES_AUSENTES)
async def test_un_aviso_por_email_sin_nombre_de_negocio_sale_con_texto_neutro_y_deja_una_advertencia(nombre, caplog):
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    m = _mundo((f, [_destino_con_nombre(email, nombre)]))
    proc, _, correo = _procesador(m)
    with caplog.at_level("WARNING", logger="enviador_app.procesador"):
        assert (await _procesar(proc, f)).tipo == "enviada"
    ((destinatario, asunto, texto),) = correo.enviados
    assert destinatario == EMAIL_CLIENTE
    assert " · " not in asunto and "en el negocio venció" in texto
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))
    avisos = [r for r in caplog.records if r.getMessage() == "negocio_sin_nombre"]
    assert len(avisos) == 1
    assert EMAIL_CLIENTE not in caplog.text and str(f["id"]) in str(avisos[0].__dict__)


@pytest.mark.parametrize("nombre", _NOMBRES_AUSENTES)
async def test_un_aviso_por_telegram_sin_nombre_de_negocio_sale(nombre):
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    m = _mundo((f, [_destino_con_nombre(telegram, nombre)]))
    proc, tg, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    ((_, cuerpo),) = tg.pedidos
    assert "en el negocio venció" in cuerpo["text"]
    assert _cierre(m, f) == ("sent", None, None, str(TENANT))


async def test_un_nombre_de_negocio_con_espacios_alrededor_se_usa_sin_ellos():
    f = _fila_de_cambio_vencido("cambio_horario_vencido_cancelado")
    m = _mundo((f, [email(negocio_nombre="  Peluquería Sol  ")]))
    proc, _, correo = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert correo.enviados[0][1].endswith(" · Peluquería Sol")
    assert "en Peluquería Sol venció" in correo.enviados[0][2]


async def test_el_registro_de_cada_canal_y_el_cierre_llevan_el_token_del_reclamo_de_la_fila():
    """Una instancia que perdió el arriendo no puede pisar a la que reclamó después: todo lo que escribe lleva el
    `attempts` de su reclamo y la base lo compara."""
    f = fila(TENANT, intentos=3)
    m = _mundo((f, [telegram(), email()]))
    proc, _, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "enviada"
    assert len(m.entregas_llamadas) == 2 and len(m.cierres) == 1
    assert m.reclamos_usados == [3, 3, 3]


async def test_el_cierre_de_una_instancia_con_el_reclamo_vencido_no_cuenta_como_cerrada():
    f = fila(TENANT, intentos=2)
    m = _mundo((f, [telegram(), email()]))
    m.cierres_perdidos.add(f["id"])  # la base devuelve `false`: la fila ya es de otra instancia
    proc, _, _ = _procesador(m)
    assert (await _procesar(proc, f)).tipo == "cerrada"
    assert m.reclamos_usados[-1] == 2


async def test_un_registro_de_entrega_que_la_base_rechaza_queda_en_el_log_y_no_corta_la_fila(caplog):
    f = fila(TENANT, intentos=2)
    m = _mundo((f, [telegram()]))
    m.registro_rechazado = True
    proc, tg, _ = _procesador(m)
    with caplog.at_level(logging.WARNING):
        salida = await _procesar(proc, f)
    assert tg.chats == [CHAT] and salida.tipo == "enviada"
    assert _cierre(m, f)[0] == "sent"  # la fila se cierra igual
    rechazos = [r for r in caplog.records if r.getMessage() == "entrega_no_registrada"]
    assert len(rechazos) == 1
    assert rechazos[0].estado == "sent" and rechazos[0].intento == 2 and rechazos[0].outbox_id == str(f["id"])
