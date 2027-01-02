"""Ni los logs ni Sentry reciben el email, el código, el token ni los datos del cliente (turnos_observabilidad)."""

import asyncio
import io
import json
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import patch

import pytest
import sentry_sdk
from platform_notifications import BACKOFF_POR_DEFECTO
from sentry_sdk.transport import Transport
from turnos_observabilidad import configurar_logging, iniciar_sentry, reportar_a_sentry

from enviador_app.bucle import Enviador
from enviador_app.procesador import ProcesadorOutbox
from enviador_app.tests.soporte import (
    CHAT,
    EMAIL_CLIENTE,
    EMAIL_NEGOCIO,
    TOKEN,
    CorreoSimulado,
    Mundo,
    Telegram,
    destino,
    email,
    fila,
    sin_espera,
    telegram,
)

# Con letras fuera del hexadecimal: un código de solo dígitos puede aparecer por azar dentro de un UUID, de un id de
# Sentry o de los microsegundos de una hora.
CODIGO = "ZQ482913"
NOMBRE = "Ana Perez Gonzalez"
TELEFONO = "+5491155550123"
TENANT = uuid.uuid4()
SECRETOS = (EMAIL_CLIENTE, EMAIL_NEGOCIO, CHAT, TOKEN, CODIGO, NOMBRE, TELEFONO, "Corte de pelo")


class CorreoRoto(CorreoSimulado):
    """Una librería que arma su excepción con todo lo sensible a mano: nada de eso puede llegar al log ni a Sentry."""

    async def enviar(self, destino_, asunto, texto, html=None, *, clave_idempotencia=None):
        raise RuntimeError(f"fallo con {destino_} code={CODIGO} token={TOKEN} nombre={NOMBRE} tel={TELEFONO} {texto}")


def _telegram_que_repite_los_datos():
    """Bot API simulada cuya descripción de error repite el chat y el token del pedido."""

    class TelegramHostil(Telegram):
        def _responder(self, req):
            import httpx

            cuerpo = json.loads(req.content)
            self.pedidos.append((str(req.url), cuerpo))
            descripcion = f"chat {cuerpo['chat_id']} no existe, token {TOKEN}, mensaje {cuerpo['text']}"
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": descripcion})

    return TelegramHostil()


@contextmanager
def _captura() -> Iterator[tuple[list[dict], io.StringIO]]:
    """Los eventos de Sentry y los logs que se producen dentro del bloque, y nada más: Sentry arrastra en el ámbito los
    registros (breadcrumbs) de lo que corrió antes, y `configurar_logging` deja puesto su handler."""
    eventos: list[dict] = []

    class Captura(Transport):
        def capture_envelope(self, envelope):
            if envelope.get_event() is not None:
                eventos.append(envelope.get_event())

    buffer = io.StringIO()
    raiz = logging.getLogger()
    handlers, nivel = raiz.handlers[:], raiz.level
    with sentry_sdk.isolation_scope() as de_aislamiento, sentry_sdk.new_scope() as actual:
        de_aislamiento.clear()
        actual.clear()
        try:
            configurar_logging(stream=buffer)
            with patch("turnos_observabilidad.sentry.sentry_sdk.init", wraps=sentry_sdk.init) as init:
                iniciar_sentry("https://" + "0123456789abcdef" * 2 + "@o1.ingest.sentry.io/1", "turnos-enviador")
            sentry_sdk.init(**{**init.call_args.kwargs, "transport": Captura()})
            yield eventos, buffer
            sentry_sdk.flush()
        finally:
            sentry_sdk.get_client().close()
            sentry_sdk.init()  # deja el SDK desactivado
            raiz.handlers[:] = handlers
            raiz.setLevel(nivel)


def _textos(dato, ruta: str) -> Iterator[tuple[str, str]]:
    """Cada clave y cada valor de `dato`, con el lugar donde está."""
    if isinstance(dato, dict):
        for clave, valor in dato.items():
            yield f"{ruta} (clave)", str(clave)
            yield from _textos(valor, f"{ruta}.{clave}")
    elif isinstance(dato, list | tuple):
        for i, valor in enumerate(dato):
            yield from _textos(valor, f"{ruta}[{i}]")
    else:
        yield ruta, str(dato)


def _apariciones_de_secretos(eventos: list[dict], log: str) -> list[str]:
    """Qué dato sensible apareció y dónde, con el texto que lo rodea (sin volcar toda la salida)."""
    lugares = [par for i, evento in enumerate(eventos) for par in _textos(evento, f"sentry[{i}]")]
    lugares += [(f"log, línea {i}", linea) for i, linea in enumerate(log.splitlines(), 1)]
    encontrados = []
    for lugar, texto in lugares:
        for secreto in SECRETOS:
            if (en := texto.find(secreto)) >= 0:
                alrededor = texto[max(0, en - 40) : en + len(secreto) + 40]
                encontrados.append(f"{secreto!r} en {lugar}: {alrededor!r}")
    return encontrados


async def test_ni_los_logs_ni_sentry_reciben_datos_personales_ni_credenciales():
    with _captura() as (eventos, buffer):
        mundo = Mundo()
        # 1) cliente con Telegram (el bot responde con un error que repite los datos) y email roto
        # 2) cliente solo con email y un 422
        # 3) aviso al negocio con un error inesperado
        f1, f2, f3 = fila(TENANT), fila(TENANT), fila(TENANT, "aviso_negocio_reserva", negocio=True)
        mundo.poner(f1, [telegram(), email()])
        mundo.poner(f2, [email()])
        mundo.poner(f3, [destino("email", EMAIL_NEGOCIO, clave="tu:1:email", destino_fila="negocio")])
        mundo.con_bot(TENANT)
        mundo.cola = [f1, f2, f3]
        correo = CorreoRoto()
        proc = ProcesadorOutbox(
            mundo,
            cliente_http=_telegram_que_repite_los_datos().cliente,
            cliente_email=correo,
            base_url_telegram="https://api.telegram.org",
            backoff=BACKOFF_POR_DEFECTO,
            esperar=sin_espera,
            max_intentos=2,
            reintento_seg=300,
            reportar=reportar_a_sentry,
        )
        env = Enviador(
            mundo,
            proc,
            lote=5,
            concurrencia=3,
            arriendo_seg=300,
            max_intentos=2,
            plazo_fila_seg=5.0,
            plazo_apagado_seg=1.0,
            intervalo_seg=1.0,
            espera_maxima_seg=2.0,
            reportar=reportar_a_sentry,
        )
        # `f1` y `f2` llegan en su último intento: fallan de verdad y se reportan
        f1["attempts"] = f2["attempts"] = f3["attempts"] = 2
        await env.ciclo(asyncio.Event())
        # un fallo del reclamo también se reporta
        mundo.falla_reclamo = [RuntimeError(f"base caída para {EMAIL_CLIENTE}")]
        env._en_fallo = False
        try:
            await env.ciclo(asyncio.Event())
        except RuntimeError as error:
            env._fallo_del_ciclo(error)
    assert env.contadores.fallos == 3
    assert eventos, "el servicio tiene que haber reportado los fallos"
    assert "entrega_canal" in buffer.getvalue(), "los logs del servicio tienen que haberse capturado"
    encontrados = _apariciones_de_secretos(eventos, buffer.getvalue())
    assert not encontrados, "\n".join(encontrados)
    # lo que sí se reporta: el tenant y un motivo corto
    etiquetas = [e["tags"] for e in eventos if e.get("tags")]
    assert {"motivo": "telegram:http_400, email:interno", "tenant_id": str(TENANT)} in etiquetas
    assert any(t.get("motivo") == "RuntimeError" for t in etiquetas)


async def test_los_registros_de_lo_que_corrio_antes_no_entran_en_la_captura():
    with sentry_sdk.isolation_scope():
        sentry_sdk.init()
        sentry_sdk.add_breadcrumb(message=f"de otra prueba: {CODIGO} {NOMBRE} Corte de pelo")
        await test_ni_los_logs_ni_sentry_reciben_datos_personales_ni_credenciales()


@pytest.mark.parametrize("secreto", SECRETOS, ids=[f"dato{i}" for i in range(len(SECRETOS))])  # el token es al azar
def test_cada_dato_sensible_se_detecta_en_sentry_y_en_los_logs(secreto):
    """Cada dato se agrega a lo ya capturado, sin pasar por ningún filtro, para probar que la búsqueda lo ve."""
    with _captura() as (eventos, buffer):
        sentry_sdk.capture_message("fallo")
        logging.getLogger("enviador_app").warning("fallo")
    evento = {**eventos[0], "breadcrumbs": {"values": [{"data": {"url": f"https://x.test/{secreto}/y"}}]}}
    en_sentry = _apariciones_de_secretos([evento], "")
    en_los_logs = _apariciones_de_secretos([], buffer.getvalue() + f'{{"message": "dato {secreto}"}}\n')
    assert any(repr(secreto) in a and "sentry[0].breadcrumbs.values[0].data.url" in a for a in en_sentry), en_sentry
    assert any(repr(secreto) in a and "log, línea 2" in a for a in en_los_logs), en_los_logs
