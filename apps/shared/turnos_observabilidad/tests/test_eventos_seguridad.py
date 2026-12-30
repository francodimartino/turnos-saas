"""Eventos de seguridad: formato fijo, catálogo cerrado, sin datos personales y sin romper a quien emite."""

import asyncio
import io
import json
import logging
import re
import secrets
import uuid

import pytest

from turnos_observabilidad import (
    ActorEvento,
    ErrorEventoSeguridad,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    configurar_clave_eventos,
    configurar_logging,
    emitir_evento_seguridad,
    fijar_id_de_pedido,
    nuevo_id_de_pedido,
)
from turnos_observabilidad import eventos_seguridad as ev
from turnos_observabilidad.logs import CAMPOS_EXTRA_PERMITIDOS

TENANT = str(uuid.uuid4())
EMAIL = "ana.perez@ejemplo.test"
ACTOR_EMAIL = ActorEvento(TipoIdentidad.EMAIL, EMAIL)
IP = "203.0.113.77"
IP_V6 = "2001:db8::7a3"
TELEFONO = "+54 9 11 5555-0123"

_EMAIL = re.compile(r"[^\s\"@]+@[^\s\"@]+\.[^\s\"@]+")
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")
_IPV6 = re.compile(r"[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){2,7}")
_TELEFONO = re.compile(r"\+?\d[\d\s().-]{8,}\d")

CATALOGO = {
    "login_ok",
    "login_fallido",
    "mfa_fallido",
    "sesion_refrescada",
    "sesion_cerrada",
    "acceso_denegado",
    "cambio_permisos",
    "baja_staff",
    "cambio_credenciales",
    "borrado_datos",
    "acceso_admin_negocio",
    "fallo_integracion",
    "ejecucion_job",
    "pedido_codigo",
    "lectura_cliente",
}


@pytest.fixture(autouse=True)
def clave():
    anterior = ev._clave
    configurar_clave_eventos(secrets.token_urlsafe(32))
    yield
    ev._clave = anterior


@pytest.fixture
def salida():
    raiz = logging.getLogger()
    antes, nivel = list(raiz.handlers), raiz.level
    buf = io.StringIO()
    configurar_logging(stream=buf)
    yield buf
    raiz.handlers[:] = antes
    raiz.setLevel(nivel)


def _eventos(buf: io.StringIO) -> list[dict]:
    return [json.loads(linea) for linea in buf.getvalue().splitlines() if linea.strip()]


def _sin_datos_personales(texto: str) -> None:
    # La fecha del log (`09:07:17`) se parece a una IPv6: se mira todo menos ella.
    texto = re.sub(r'"timestamp": "[^"]*", ', "", texto)
    # Los uuid (ids internos) no son datos personales y el filtro de los logs también los deja pasar.
    texto = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "uuid", texto)
    for patron in (_EMAIL, _IPV4, _IPV6, _TELEFONO):
        assert not patron.search(texto), f"{patron.pattern} en {texto}"
    for crudo in (EMAIL, IP, IP_V6, TELEFONO, "ana.perez", "5555"):
        assert crudo not in texto


def test_el_catalogo_es_cerrado_y_sus_campos_estan_permitidos():
    assert {t.value for t in TipoEvento} == CATALOGO
    assert set(ev.CAMPOS_DEL_EVENTO) <= CAMPOS_EXTRA_PERMITIDOS


@pytest.mark.parametrize("tipo", sorted(CATALOGO))
def test_cada_evento_se_emite_exactamente_una_vez_con_el_formato_fijo(salida, tipo):
    request_id = nuevo_id_de_pedido()
    assert emitir_evento_seguridad(
        tipo,
        resultado="denegado",
        recurso="sesion",
        recurso_id=uuid.uuid4(),
        actor=ACTOR_EMAIL,
        tenant_id=TENANT,
        ip=IP,
        motivo="sin_permiso",
        request_id=request_id,
    )
    [evento] = _eventos(salida)
    assert evento["evento"] == tipo
    assert evento["resultado"] == "denegado"
    assert evento["tenant_id"] == TENANT
    assert evento["request_id"] == request_id
    assert evento["motivo"] == "sin_permiso"
    assert evento["recurso"].startswith("sesion:")
    assert re.fullmatch(r"[a-p]{16}", evento["actor_id"])
    assert re.fullmatch(r"[a-p]{16}", evento["huella_ip"])
    assert set(ev.CAMPOS_DEL_EVENTO) <= set(evento)
    _sin_datos_personales(salida.getvalue())


def test_un_evento_con_todo_vacio_conserva_los_campos_fijos(salida):
    assert emitir_evento_seguridad(TipoEvento.EJECUCION_JOB, resultado=Resultado.OK, recurso="job_vencimiento")
    [evento] = _eventos(salida)
    assert evento["actor_id"] is None and evento["huella_ip"] is None and evento["motivo"] is None
    assert evento["tenant_id"] is None and evento["request_id"] is None
    assert evento["recurso"] == "job_vencimiento"


def test_el_seudonimo_es_estable_distinto_por_valor_y_depende_de_la_clave():
    uno = ev.actor_id_de(ACTOR_EMAIL)
    assert uno == ev.actor_id_de(ActorEvento(TipoIdentidad.EMAIL, "  ANA.PEREZ@ejemplo.test "))
    assert uno != ev.actor_id_de(ActorEvento(TipoIdentidad.EMAIL, "otra.persona@ejemplo.test"))
    assert ev.actor_id_de(ActorEvento(TipoIdentidad.EMAIL, IP)) != ev.huella_de_ip(IP)  # etiquetas distintas
    configurar_clave_eventos(secrets.token_urlsafe(32))
    assert ev.actor_id_de(ACTOR_EMAIL) != uno


def test_la_huella_de_una_ip_v4_escrita_como_v6_es_la_misma():
    assert ev.huella_de_ip(IP) == ev.huella_de_ip(f"::ffff:{IP}")
    assert ev.huella_de_ip(IP_V6) == ev.huella_de_ip("2001:0db8:0:0:0:0:0:07a3")
    assert ev.huella_de_ip(IP) != ev.huella_de_ip("203.0.113.78")


@pytest.mark.parametrize(
    "datos, codigo",
    [
        ({"resultado": "ok", "recurso": "sesion", "tipo": "evento_inventado"}, "evento_desconocido"),
        ({"resultado": "quizas", "recurso": "sesion"}, "resultado_invalido"),
        ({"resultado": "ok", "recurso": EMAIL}, "recurso_invalido"),
        ({"resultado": "ok", "recurso": "Sesion"}, "recurso_invalido"),
        ({"resultado": "ok", "recurso": ""}, "recurso_invalido"),
        ({"resultado": "ok", "recurso": "reserva", "recurso_id": "5551234567"}, "recurso_id_invalido"),
        ({"resultado": "ok", "recurso": "reserva", "recurso_id": EMAIL}, "recurso_id_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "tenant_id": "no-es-uuid"}, "tenant_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "actor": ActorEvento(TipoIdentidad.EMAIL, "")}, "actor_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "actor": ActorEvento(TipoIdentidad.EMAIL, "   ")}, "actor_invalido"),
        (
            {"resultado": "ok", "recurso": "sesion", "actor": ActorEvento(TipoIdentidad.EMAIL, "a" * 321)},
            "actor_invalido",
        ),
        ({"resultado": "ok", "recurso": "sesion", "actor": ActorEvento(TipoIdentidad.EMAIL, "a\nb")}, "actor_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "ip": "desconocida"}, "ip_invalida"),
        ({"resultado": "ok", "recurso": "sesion", "ip": "999.1.1.1"}, "ip_invalida"),
        ({"resultado": "ok", "recurso": "sesion", "motivo": "Texto libre con espacios"}, "motivo_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "motivo": EMAIL}, "motivo_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "request_id": "corto"}, "request_id_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "request_id": "x" * 65}, "request_id_invalido"),
        ({"resultado": "ok", "recurso": "sesion", "request_id": "a b c d e f g h"}, "request_id_invalido"),
    ],
)
def test_un_dato_invalido_se_descarta_con_su_codigo_y_nunca_levanta(salida, datos, codigo):
    tipo = datos.pop("tipo", "login_ok")
    with pytest.raises(ErrorEventoSeguridad) as error:
        ev.construir_evento(tipo, **datos)
    assert error.value.codigo == codigo
    assert emitir_evento_seguridad(tipo, **datos) is False
    [aviso] = _eventos(salida)
    assert aviso["message"] == "evento_seguridad_descartado" and aviso["codigo_error"] == codigo
    # Ni el aviso ni el error repiten lo recibido.
    _sin_datos_personales(salida.getvalue())
    assert EMAIL not in str(error.value)


def test_un_argumento_desconocido_no_rompe_a_quien_emite(salida):
    assert emitir_evento_seguridad("login_ok", resultado="ok", recurso="sesion", email=EMAIL) is False
    [aviso] = _eventos(salida)
    assert aviso["codigo_error"] == "argumentos_invalidos"
    assert EMAIL not in salida.getvalue()


def test_valores_en_el_borde_son_validos(salida):
    assert emitir_evento_seguridad(
        "login_ok",
        resultado="ok",
        recurso="a" * 40,
        actor=ActorEvento(TipoIdentidad.EMAIL, "a" * 320),
        request_id="x" * 64,
        motivo="m" * 60,
    )
    assert emitir_evento_seguridad("login_ok", resultado="ok", recurso="a", request_id="x" * 8, motivo="m")
    assert len(_eventos(salida)) == 2
    assert emitir_evento_seguridad("login_ok", resultado="ok", recurso="a" * 41) is False


def test_la_clave_corta_se_rechaza_con_su_codigo():
    with pytest.raises(ErrorEventoSeguridad) as error:
        configurar_clave_eventos("corta")
    assert error.value.codigo == "clave_invalida"


def test_el_tenant_y_el_request_id_salen_del_contexto_si_no_se_pasan(salida):
    from turnos_observabilidad import contexto_log

    with contexto_log(tenant_id=TENANT), fijar_id_de_pedido("req-contexto-1"):
        emitir_evento_seguridad("acceso_denegado", resultado="denegado", recurso="sesion")
    [evento] = _eventos(salida)
    assert evento["tenant_id"] == TENANT and evento["request_id"] == "req-contexto-1"


def test_el_pedido_siguiente_no_hereda_el_request_id(salida):
    with fijar_id_de_pedido("req-contexto-1"):
        pass
    emitir_evento_seguridad("login_ok", resultado="ok", recurso="sesion")
    assert _eventos(salida)[0]["request_id"] is None


def test_eventos_simultaneos_no_mezclan_sus_request_id(salida):
    async def pedido(n: int):
        rid = f"pedido-{n:04d}-abcd"
        with fijar_id_de_pedido(rid):
            await asyncio.sleep(0)
            emitir_evento_seguridad(
                "login_fallido",
                resultado="fallido",
                recurso="sesion",
                actor=ActorEvento(TipoIdentidad.EMAIL, f"persona-{n}"),
            )
            await asyncio.sleep(0)
        return rid

    async def todos():
        return await asyncio.gather(*(pedido(n) for n in range(50)))

    esperados = asyncio.run(todos())
    obtenidos = [e["request_id"] for e in _eventos(salida)]
    assert sorted(obtenidos) == sorted(esperados)
    assert len({e["actor_id"] for e in _eventos(salida)}) == 50


def test_dos_hechos_iguales_son_dos_eventos(salida):
    for _ in range(2):
        emitir_evento_seguridad("login_fallido", resultado="fallido", recurso="sesion", actor=ACTOR_EMAIL)
    assert len(_eventos(salida)) == 2


def test_el_nivel_depende_del_resultado(salida):
    emitir_evento_seguridad("login_ok", resultado="ok", recurso="sesion")
    emitir_evento_seguridad("login_fallido", resultado="fallido", recurso="sesion")
    assert [e["level"] for e in _eventos(salida)] == ["INFO", "WARNING"]


def test_el_filtro_de_sentry_deja_pasar_los_campos_del_evento():
    from turnos_observabilidad import sentry_before_send

    evento = ev.construir_evento(
        "login_ok", resultado="ok", recurso="sesion", actor=ACTOR_EMAIL, ip=IP, tenant_id=TENANT
    )
    salida = sentry_before_send({"extra": evento.campos()}, {})
    assert salida["extra"]["actor_id"] == evento.actor_id and salida["extra"]["huella_ip"] == evento.huella_ip


def test_el_filtro_de_sentry_sigue_quitando_email_ip_y_token_de_los_otros_campos_de_un_evento():
    """Un evento de seguridad que viaja a Sentry junto con otros datos (un extra, el pedido, el mensaje) conserva sus
    ocho campos, pero el filtro sigue quitando el email, la IP y el token de todo lo demás."""
    from turnos_observabilidad import sentry_before_send

    token = "tok-" + secrets.token_urlsafe(24)
    evento = ev.construir_evento("login_fallido", resultado="fallido", recurso="sesion", actor=ACTOR_EMAIL, ip=IP)
    entrada = {
        "message": f"login de {EMAIL} desde {IP}",
        "extra": {
            **evento.campos(),
            "email": EMAIL,
            "ip": IP,
            "token": token,
            "url": f"/callback?access_token={token}&estado=1",
            "nota": f"{EMAIL} entró desde {IP} con {TELEFONO}",
        },
        "request": {
            "headers": {"X-Forwarded-For": IP, "Authorization": f"Bearer {token}"},
            "data": {"email": EMAIL, "password": token},
        },
        "contexts": {"usuario": {"email": EMAIL, "ip_address": IP}},
        "user": {"email": EMAIL, "ip_address": IP},
    }
    salida = sentry_before_send(entrada, {})
    for campo in ev.CAMPOS_DEL_EVENTO:
        assert salida["extra"][campo] == evento.campos()[campo]
    texto = json.dumps(salida)
    for crudo in (EMAIL, IP, token, "5555-0123"):
        assert crudo not in texto


# --- El actor_id: un tipo de identidad explícito y una sola función ---------------------------------------------------

_UUID = "7f1c2a4e-5b6d-4e8f-9a0b-1c2d3e4f5a6b"


def test_el_mismo_uuid_con_distinto_formato_da_el_mismo_actor_id():
    base = ev.actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, _UUID))
    assert base == ev.actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, uuid.UUID(_UUID)))
    assert base == ev.actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, f" {_UUID.upper()} "))
    assert re.fullmatch(r"[a-p]{16}", base) and _UUID not in base


def test_el_tipo_de_identidad_entra_en_el_calculo():
    usuario = ev.actor_id_de(ActorEvento(TipoIdentidad.USUARIO_AUTH, _UUID))
    ficha = ev.actor_id_de(ActorEvento(TipoIdentidad.FICHA_CLIENTE, _UUID))
    assert usuario != ficha


@pytest.mark.parametrize("tipo", [TipoIdentidad.USUARIO_AUTH, TipoIdentidad.FICHA_CLIENTE])
@pytest.mark.parametrize("valor", ["", "   ", "no-es-uuid", EMAIL, None, 123, _UUID + "0", object()])
def test_un_actor_de_uuid_con_un_valor_que_no_es_uuid_es_invalido(tipo, valor):
    with pytest.raises(ErrorEventoSeguridad) as error:
        ev.actor_id_de(ActorEvento(tipo, valor))
    assert error.value.codigo == "actor_invalido"


@pytest.mark.parametrize(
    "actor", [EMAIL, _UUID, ("email", EMAIL), ActorEvento("inventado", EMAIL), ActorEvento(None, EMAIL), 5]
)
def test_un_actor_que_no_es_un_actor_de_evento_con_tipo_conocido_es_invalido(actor):
    with pytest.raises(ErrorEventoSeguridad) as error:
        ev.actor_id_de(actor)
    assert error.value.codigo == "actor_invalido"
    assert emitir_evento_seguridad("login_ok", resultado="ok", recurso="sesion", actor=actor) is False


def test_el_email_en_el_borde_y_con_caracteres_de_control():
    assert ev.actor_id_de(ActorEvento(TipoIdentidad.EMAIL, "a" * 320))
    for valor in ("a" * 321, "", " \t ", "a\x00b", "a\x7fb", 5, None):
        with pytest.raises(ErrorEventoSeguridad):
            ev.actor_id_de(ActorEvento(TipoIdentidad.EMAIL, valor))


def test_actor_de_no_arma_actor_si_no_hay_valor():
    assert ev.actor_de(TipoIdentidad.USUARIO_AUTH, None) is None
    assert ev.actor_de(TipoIdentidad.EMAIL, EMAIL) == ActorEvento(TipoIdentidad.EMAIL, EMAIL)


def test_el_mismo_actor_da_el_mismo_actor_id_desde_hilos_concurrentes():
    from concurrent.futures import ThreadPoolExecutor

    actor = ActorEvento(TipoIdentidad.FICHA_CLIENTE, _UUID)
    with ThreadPoolExecutor(max_workers=8) as pool:
        resultados = set(pool.map(lambda _: ev.actor_id_de(actor), range(200)))
    assert resultados == {ev.actor_id_de(actor)}


def test_cada_servicio_tiene_su_clave_y_el_mismo_actor_da_otro_actor_id_con_otra_clave():
    actor = ActorEvento(TipoIdentidad.USUARIO_AUTH, _UUID)
    configurar_clave_eventos(secrets.token_urlsafe(32))
    en_un_servicio = ev.actor_id_de(actor)
    assert en_un_servicio == ev.actor_id_de(actor)  # estable dentro del servicio
    configurar_clave_eventos(secrets.token_urlsafe(32))
    assert ev.actor_id_de(actor) != en_un_servicio  # compartimentación entre servicios
