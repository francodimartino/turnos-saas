"""Eventos de seguridad del web-backend: cuáles emite, que cada hecho da un solo evento y que ninguno lleva datos
personales. La base es el doble en memoria; el catálogo y el formato están en `turnos_observabilidad`."""

import io
import json
import logging
import re
import uuid

import asyncpg
import pytest
from turnos_observabilidad import configurar_logging
from turnos_observabilidad.eventos_seguridad import CAMPOS_DEL_EVENTO
from turnos_observabilidad.logs import FormateadorJson

from web_backend import consultas_datos
from web_backend.tests.soporte import ORIGEN, TENANT_A, app_de_prueba, config_prueba, http
from web_backend.tests.test_acceso_unitario import (
    EMAIL,
    EMAIL_NORMALIZADO,
    IP,
    _entrar,
    _equivocado,
    _pedir,
    _sesion_abierta,
)
from web_backend.tests.test_acceso_unitario import _con_cookie as _cookie
from web_backend.tests.test_cambios_unitario import _cancelar, _con_turno, _huecos, _mover
from web_backend.tests.test_cambios_unitario import _entrar as _entrar_con_turno
from web_backend.tests.test_datos_propios_unitario import RUTA, _con_codigo_nuevo, _con_origen, _reautenticar
from web_backend.tests.test_reservas_unitario import OTRO_EMAIL

TELEFONO = "+54 9 11 5555-0123"
LOGGER = "turnos_observabilidad.seguridad"
_EMAIL = re.compile(r"[^\s\"@]+@[^\s\"@]+\.[^\s\"@]+")
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])")
_TELEFONO = re.compile(r"\+?\d[\d\s().-]{8,}\d")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class _Captura(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.registros: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.registros.append(record)


@pytest.fixture
def eventos():
    """Los eventos de seguridad emitidos durante el test, ya con el formato que sale por los logs."""
    captura = _Captura()
    registro = logging.getLogger(LOGGER)
    nivel = registro.level
    registro.setLevel(logging.DEBUG)
    registro.addHandler(captura)
    formato = FormateadorJson()

    class _Lista:
        def completos(self) -> list[dict]:
            return [json.loads(formato.format(r)) for r in captura.registros]

        def todos(self) -> list[dict]:
            """Todos menos `pedido_codigo`: cada pedido de código lo emite, y los demás tests miran el resto."""
            return [e for e in self.completos() if e.get("evento") != "pedido_codigo"]

        def de(self, tipo: str) -> list[dict]:
            return [e for e in self.completos() if e.get("evento") == tipo]

        def tipos(self) -> list[str]:
            return [e["evento"] for e in self.todos()]

    yield _Lista()
    registro.removeHandler(captura)
    registro.setLevel(nivel)


def _sin_datos_personales(evento: dict) -> None:
    """Falla si el evento lleva un email, un teléfono o una IP completa (también si salen del filtro de los logs)."""
    texto = json.dumps({k: v for k, v in evento.items() if k != "timestamp"})
    texto = _UUID.sub("uuid", texto)
    for patron in (_EMAIL, _IPV4, _IPV6, _TELEFONO):
        assert not patron.search(texto), f"{patron.pattern} en {texto}"
    for crudo in (EMAIL, EMAIL_NORMALIZADO, IP, TELEFONO, "ana.perez", "ejemplo.test"):
        assert crudo.lower() not in texto.lower(), f"{crudo} en {texto}"
    assert set(CAMPOS_DEL_EVENTO) <= set(evento)


def _todos_sin_datos_personales(eventos) -> None:
    for e in eventos.todos():
        _sin_datos_personales(e)


# --- La comprobación misma -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "dato",
    [EMAIL, "ana.perez@ejemplo.test", IP, "2001:db8:0:0:0:0:0:7a3", "+54 9 11 5555-0123", "1155550123"],
)
def test_la_comprobacion_falla_si_un_evento_lleva_un_dato_personal(dato):
    evento = {"evento": "login_ok", **dict.fromkeys(CAMPOS_DEL_EVENTO, None), "motivo": dato}
    with pytest.raises(AssertionError):
        _sin_datos_personales(evento)


# --- login_ok / login_fallido ------------------------------------------------------------------------------------


async def test_el_canje_correcto_emite_un_solo_login_ok_sin_datos_personales(eventos):
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    assert eventos.tipos() == []  # pedir un código no es un evento de acceso
    assert (await _entrar(cliente, app.state.cliente_email.ultimo_codigo())).status_code == 200
    [evento] = eventos.todos()
    assert evento["evento"] == "login_ok" and evento["resultado"] == "ok" and evento["recurso"] == "sesion"
    assert evento["tenant_id"] == str(TENANT_A)
    assert re.fullmatch(r"[a-p]{16}", evento["actor_id"]) and re.fullmatch(r"[a-p]{16}", evento["huella_ip"])
    assert uuid.UUID(evento["request_id"])
    _sin_datos_personales(evento)


async def test_el_mismo_email_da_el_mismo_actor_y_cada_pedido_su_request_id(eventos):
    app, _ = app_de_prueba()
    cliente = http(app)
    for _ in range(2):
        assert (await _pedir(cliente)).status_code == 202
        assert (await _entrar(cliente, app.state.cliente_email.ultimo_codigo())).status_code == 200
    uno, dos = eventos.de("login_ok")
    assert uno["actor_id"] == dos["actor_id"] and uno["request_id"] != dos["request_id"]


async def test_un_codigo_equivocado_emite_un_solo_login_fallido(eventos):
    app, _ = app_de_prueba()
    cliente = http(app)
    await _pedir(cliente)
    r = await _entrar(cliente, _equivocado(app.state.cliente_email.ultimo_codigo()))
    assert r.status_code == 401
    [evento] = eventos.todos()
    assert evento["evento"] == "login_fallido" and evento["resultado"] == "fallido"
    assert evento["motivo"] == "codigo_invalido"
    _sin_datos_personales(evento)


async def test_cada_intento_fallido_es_un_evento_y_el_tope_emite_el_suyo(eventos):
    app, _ = app_de_prueba(config=config_prueba(limite_fallos_por_ip_codigo=1))
    cliente = http(app)
    await _pedir(cliente)
    codigo = app.state.cliente_email.ultimo_codigo()
    codigos = [(await _entrar(cliente, _equivocado(codigo))).status_code for _ in range(3)]
    assert codigos == [401, 429, 429]
    assert [e["motivo"] for e in eventos.de("login_fallido")] == [
        "codigo_invalido",
        "tope_de_intentos",
        "tope_de_intentos",
    ]
    _todos_sin_datos_personales(eventos)


async def test_un_email_invalido_o_un_cuerpo_invalido_no_emiten_nada_y_no_son_500(eventos):
    app, _ = app_de_prueba()
    cliente = http(app)
    r = await cliente.post(
        "/negocios/sol/sesion", json={"email": "esto no es un email", "codigo": "123456"}, headers={"Origin": ORIGEN}
    )
    assert r.status_code in (403, 422)
    r = await cliente.post("/negocios/sol/sesion", content=b"\xff\xfe", headers={"Origin": ORIGEN})
    assert r.status_code < 500
    assert eventos.todos() == []


async def test_una_escritura_sin_origin_es_403_y_emite_un_solo_acceso_denegado_de_origen(eventos):
    app, _ = app_de_prueba()
    r = await http(app).post("/negocios/sol/sesion", json={"email": "ana@ejemplo.com", "codigo": "123456"})
    assert r.status_code == 403
    assert r.json() == {"detail": {"codigo": "origen_no_permitido", "mensaje": "Origen no permitido"}}
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["recurso"] == "origen"
    assert evento["motivo"] == "origen_ausente" and evento["actor_id"] is None


# --- mfa_fallido: la reautenticación -----------------------------------------------------------------------------


async def test_reautenticar_con_codigo_equivocado_emite_un_solo_mfa_fallido(eventos):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    eventos_previos = len(eventos.todos())
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    r = await _reautenticar(cliente, token, _equivocado(codigo))
    assert r.status_code == 401
    nuevos = eventos.todos()[eventos_previos:]
    assert [e["evento"] for e in nuevos] == ["mfa_fallido"]
    assert nuevos[0]["recurso"] == "reautenticacion" and nuevos[0]["motivo"] == "codigo_invalido"
    _sin_datos_personales(nuevos[0])


async def test_reautenticar_bien_emite_un_login_ok_de_reautenticacion(eventos):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    assert (await _reautenticar(cliente, token, codigo)).status_code == 200
    ultimo = eventos.todos()[-1]
    assert (ultimo["evento"], ultimo["recurso"]) == ("login_ok", "reautenticacion")
    assert eventos.tipos().count("login_ok") == 2 and "mfa_fallido" not in eventos.tipos()


async def test_reautenticar_sin_sesion_es_un_acceso_denegado_y_no_un_mfa_fallido(eventos):
    app, _ = app_de_prueba()
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    r = await cliente.post(
        "/negocios/sol/sesion/reautenticar", json={"email": EMAIL, "codigo": codigo}, headers={"Origin": ORIGEN}
    )
    assert r.status_code == 401
    assert eventos.tipos() == ["acceso_denegado"]


# --- acceso_denegado: 401, 403 y 404 -----------------------------------------------------------------------------


@pytest.mark.parametrize("metodo", ["GET", "DELETE"])
async def test_sin_sesion_es_un_solo_acceso_denegado(eventos, metodo):
    app, _ = app_de_prueba()
    r = await http(app).request(metodo, RUTA, headers={"Origin": ORIGEN})
    assert r.status_code == 401
    [evento] = eventos.todos()
    assert evento["evento"] == "acceso_denegado" and evento["resultado"] == "denegado"
    assert (evento["recurso"], evento["motivo"], evento["actor_id"]) == ("sesion", "sesion_invalida", None)
    assert evento["tenant_id"] == str(TENANT_A)
    _sin_datos_personales(evento)


async def test_preguntar_si_hay_sesion_sin_cookie_no_es_un_acceso_denegado(eventos):
    app, _ = app_de_prueba()
    r = await http(app).get("/negocios/sol/sesion")
    assert r.status_code == 401
    assert eventos.todos() == []


async def test_una_sesion_revocada_o_de_otro_negocio_es_un_acceso_denegado_por_pedido(eventos):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    antes = len(eventos.todos())
    pool.conn.acceso.sesiones[0]["revocada"] = True
    for _ in range(2):
        assert (await http(app).get(RUTA, headers=_cookie(token))).status_code == 401
    assert eventos.tipos()[antes:] == ["acceso_denegado", "acceso_denegado"]


async def test_volver_a_pedir_los_datos_propios_sin_verificacion_reciente_no_es_un_acceso_denegado(eventos):
    """La web los vuelve a pedir pasados los 10 minutos para saber si hace falta un código: no es un ataque."""
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(11 * 60)
    antes = len(eventos.todos())
    r = await http(app).get(RUTA, headers=_cookie(token))
    assert (r.status_code, r.json()["detail"]["codigo"]) == (403, "requiere_codigo_reciente")
    assert eventos.todos()[antes:] == []


async def test_borrar_los_datos_sin_verificacion_reciente_es_un_403_con_la_ficha_como_actor(eventos):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    pool.conn.acceso.avanzar(11 * 60)
    antes = len(eventos.todos())
    r = await http(app).delete(RUTA, headers=_cookie(token, Origin=ORIGEN))
    assert r.status_code == 403
    [evento] = eventos.todos()[antes:]
    assert (evento["evento"], evento["recurso"], evento["motivo"]) == (
        "acceso_denegado",
        "datos_propios",
        "requiere_codigo_reciente",
    )
    assert re.fullmatch(r"[a-p]{16}", evento["actor_id"])
    _sin_datos_personales(evento)


@pytest.mark.parametrize("accion", ["cancelar", "mover", "huecos"])
async def test_el_turno_de_otra_persona_es_un_404_y_un_solo_acceso_denegado_con_su_id(eventos, accion):
    app, _, _, turno = await _con_turno()
    cookie_beto = await _entrar_con_turno(app, email=OTRO_EMAIL)
    antes = len(eventos.todos())
    if accion == "cancelar":
        r = await _cancelar(app, cookie_beto, turno)
    elif accion == "mover":
        r = await _mover(app, cookie_beto, turno)
    else:
        r = await _huecos(app, cookie_beto, turno)
    assert r.status_code == 404
    [evento] = eventos.todos()[antes:]
    assert evento["evento"] == "acceso_denegado" and evento["recurso"] == f"reserva:{turno}"
    assert evento["motivo"] == "turno_ajeno_o_inexistente" and evento["actor_id"] is not None
    _sin_datos_personales(evento)


async def test_un_id_que_no_es_uuid_emite_el_evento_sin_el_id_y_nunca_es_500(eventos):
    app, _, cookie, _ = await _con_turno()
    antes = len(eventos.todos())
    r = await _cancelar(app, cookie, "5551234567")
    assert r.status_code == 404
    [evento] = eventos.todos()[antes:]
    assert evento["recurso"] == "reserva"
    r = await _cancelar(app, cookie, "ana.perez@ejemplo.test")
    assert r.status_code == 404
    _todos_sin_datos_personales(eventos)


async def test_el_turno_propio_no_emite_nada_de_denegado(eventos):
    app, _, cookie, turno = await _con_turno()
    antes = len(eventos.todos())
    assert (await _cancelar(app, cookie, turno)).status_code == 200
    assert eventos.todos()[antes:] == []


async def test_un_404_de_un_negocio_inexistente_no_es_un_acceso_denegado(eventos):
    app, _ = app_de_prueba()
    assert (await http(app).get("/negocios/no-existe")).status_code == 404
    assert eventos.todos() == []


# --- borrado_datos -------------------------------------------------------------------------------------------------


async def test_borrar_los_propios_datos_emite_un_solo_borrado_y_repetirlo_un_acceso_denegado(eventos):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    antes = len(eventos.todos())
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    [evento] = eventos.todos()[antes:]
    assert (evento["evento"], evento["resultado"], evento["recurso"]) == ("borrado_datos", "ok", "datos_propios")
    assert evento["tenant_id"] == str(TENANT_A) and re.fullmatch(r"[a-p]{16}", evento["actor_id"])
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 401
    assert eventos.tipos()[antes:] == ["borrado_datos", "acceso_denegado"]
    _todos_sin_datos_personales(eventos)


async def test_si_la_base_no_puede_borrar_el_evento_es_un_borrado_fallido(eventos):
    app, pool = app_de_prueba()
    token = await _sesion_abierta(app)
    original = pool.conn.fetchval

    async def falla(sql, *args):
        if sql == consultas_datos.SQL_ANONIMIZAR:
            raise asyncpg.CheckViolationError("violates check constraint")
        return await original(sql, *args)

    pool.conn.fetchval = falla  # type: ignore[method-assign]
    antes = len(eventos.todos())
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 503
    [evento] = eventos.todos()[antes:]
    assert (evento["evento"], evento["resultado"], evento["motivo"]) == (
        "borrado_datos",
        "fallido",
        "borrado_no_disponible",
    )


# --- fallo_integracion ---------------------------------------------------------------------------------------------


async def test_turnstile_caido_emite_un_solo_fallo_de_integracion(eventos):
    app, _ = app_de_prueba()
    app.state.turnstile.error = RuntimeError("caído")
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "turnstile_no_disponible"
    [evento] = eventos.todos()
    assert (evento["evento"], evento["recurso"], evento["motivo"]) == (
        "fallo_integracion",
        "turnstile",
        "no_disponible",
    )
    assert evento["tenant_id"] == str(TENANT_A)


async def test_el_captcha_rechazado_no_es_un_fallo_de_integracion_sino_un_login_fallido_por_turnstile(eventos):
    app, _ = app_de_prueba()
    app.state.turnstile.valido = False
    assert (await _pedir(http(app))).status_code == 400
    [evento] = eventos.todos()
    assert (evento["evento"], evento["motivo"], evento["resultado"]) == (
        "login_fallido",
        "turnstile_invalido",
        "fallido",
    )
    _sin_datos_personales(evento)


async def test_cada_pedido_de_codigo_emite_un_pedido_codigo_sin_datos_personales(eventos):
    app, _ = app_de_prueba()
    assert (await _pedir(http(app))).status_code == 202
    [evento] = eventos.de("pedido_codigo")
    assert (evento["resultado"], evento["recurso"], evento["tenant_id"]) == ("ok", "codigo", str(TENANT_A))
    _sin_datos_personales(evento)


async def test_un_pedido_con_el_captcha_caido_o_rechazado_tambien_cuenta_como_pedido_de_codigo(eventos):
    app, _ = app_de_prueba()
    app.state.turnstile.valido = False
    await _pedir(http(app))
    assert len(eventos.de("pedido_codigo")) == 1


async def test_el_email_caido_emite_un_solo_fallo_de_integracion(eventos):
    app, _ = app_de_prueba()
    app.state.cliente_email.error = RuntimeError("caído")
    r = await _pedir(http(app))
    assert r.status_code == 503 and r.json()["detail"]["codigo"] == "envio_no_disponible"
    [evento] = eventos.todos()
    assert (evento["evento"], evento["recurso"], evento["motivo"]) == ("fallo_integracion", "email", "envio_fallido")
    _sin_datos_personales(evento)


@pytest.mark.parametrize("error", [ConnectionRefusedError("sin base"), OSError("sin ruta"), TimeoutError()])
async def test_la_base_caida_emite_un_solo_fallo_de_integracion_y_es_503(eventos, error):
    app, pool = app_de_prueba()
    pool.conn.error = error
    r = await http(app).get("/negocios/sol")
    assert r.status_code == 503
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["recurso"] == "base_de_datos"


async def test_las_denuncias_con_turnstile_caido_emiten_su_fallo_sin_negocio(eventos):
    app, _ = app_de_prueba()
    app.state.turnstile.error = RuntimeError("caído")
    r = await http(app).post(
        "/negocios/sol/reportes",
        json={"motivo": "fraude", "texto": "Cobra señas.", "turnstile_token": "t"},
        headers={"Origin": ORIGEN, "CF-Connecting-IP": IP},
    )
    assert r.status_code == 503
    [evento] = eventos.todos()
    assert evento["evento"] == "fallo_integracion" and evento["tenant_id"] is None


# --- Lo que no pasa en este servicio y la configuración ---------------------------------------------------------


async def test_ninguna_ruta_de_lectura_publica_emite_eventos(eventos):
    app, _ = app_de_prueba()
    for ruta in ("/negocios/sol", "/health"):
        await http(app).get(ruta)
    assert eventos.todos() == []


async def test_los_eventos_llegan_a_los_logs_json_sin_datos_personales():
    raiz = logging.getLogger()
    antes, nivel = list(raiz.handlers), raiz.level
    buf = io.StringIO()
    configurar_logging(stream=buf)
    try:
        app, _ = app_de_prueba()
        cliente = http(app)
        await _pedir(cliente)
        await _entrar(cliente, _equivocado(app.state.cliente_email.ultimo_codigo()))
    finally:
        raiz.handlers[:] = antes
        raiz.setLevel(nivel)
    lineas = [json.loads(linea) for linea in buf.getvalue().splitlines() if linea.strip()]
    [evento] = [e for e in lineas if e.get("evento") == "login_fallido"]
    _sin_datos_personales(evento)
    for linea in buf.getvalue().splitlines():
        assert EMAIL_NORMALIZADO not in linea and IP not in linea


async def test_cien_pedidos_de_codigo_al_servicio_disparan_la_alerta_de_pico():
    from turnos_observabilidad import alertas_seguridad as alertas

    recibidas: list[dict] = []
    anterior = alertas.configurar_detector(alertas.DetectorDeAlertas(notificador=recibidas.append))
    try:
        app, _ = app_de_prueba()
        cliente = http(app)
        for _ in range(100):
            await _pedir(cliente)  # los topes por email o IP pueden responder 429: cuenta igual como pedido
    finally:
        alertas.configurar_detector(anterior)
    assert [a["alerta"] for a in recibidas] == [alertas.PICO_PEDIDOS_CODIGO]
    assert recibidas[0]["tenant_id"] == str(TENANT_A)
    assert EMAIL not in json.dumps(recibidas) and IP not in json.dumps(recibidas)


# --- el actor_id: el mismo cliente, el mismo seudónimo en el login y en los eventos que siguen ---------------------


def _actor_sin_datos_en_claro(evento: dict) -> None:
    """El actor es un seudónimo de letras: ni el email ni un uuid (el de la ficha) aparecen en el evento."""
    assert re.fullmatch(r"[a-p]{16}", evento["actor_id"])
    sin_ids_propios = {k: v for k, v in evento.items() if k not in ("tenant_id", "request_id", "recurso", "timestamp")}
    texto = json.dumps(sin_ids_propios)
    assert not _UUID.search(texto) and not _EMAIL.search(texto)
    assert "ana.perez" not in texto.lower()


async def test_el_login_y_el_evento_posterior_del_mismo_cliente_comparten_actor_id(eventos):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    [login] = eventos.de("login_ok")
    assert (await http(app).delete(RUTA, headers=_con_origen(token))).status_code == 204
    [borrado] = eventos.de("borrado_datos")
    assert login["actor_id"] == borrado["actor_id"]
    _actor_sin_datos_en_claro(login)
    _actor_sin_datos_en_claro(borrado)


async def test_la_reautenticacion_y_su_fallo_tienen_el_mismo_actor_id_que_el_login(eventos):
    app, _ = app_de_prueba()
    token = await _sesion_abierta(app)
    cliente = http(app)
    codigo = await _con_codigo_nuevo(app, cliente)
    assert (await _reautenticar(cliente, token, _equivocado(codigo))).status_code == 401
    assert (await _reautenticar(cliente, token, codigo)).status_code == 200
    [login, reauth] = eventos.de("login_ok")
    [fallo] = eventos.de("mfa_fallido")
    assert login["actor_id"] == reauth["actor_id"] == fallo["actor_id"]
    for evento in (login, reauth, fallo):
        _actor_sin_datos_en_claro(evento)


async def test_un_login_fallido_usa_el_email_seudonimizado_y_no_coincide_con_el_de_la_ficha(eventos):
    app, _ = app_de_prueba()
    cliente = http(app)
    assert (await _pedir(cliente)).status_code == 202
    assert (await _entrar(cliente, _equivocado(app.state.cliente_email.ultimo_codigo()))).status_code == 401
    [fallido] = eventos.de("login_fallido")
    token = await _sesion_abierta(app)
    assert token
    [login] = eventos.de("login_ok")
    assert re.fullmatch(r"[a-p]{16}", fallido["actor_id"]) and fallido["actor_id"] != login["actor_id"]
