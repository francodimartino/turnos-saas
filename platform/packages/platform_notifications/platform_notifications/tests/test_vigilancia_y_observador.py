"""`CanalVigilado`, `SinRegistro` y `ObservadorDeIntentos`: lo que usa el enviador."""

import asyncio
import uuid

import httpx
import pytest

from platform_notifications import (
    CanalVigilado,
    ErrorEnvio,
    ObservadorDeIntentos,
    RegistradorIntentos,
    SinRegistro,
    TelegramAdapter,
)
from platform_notifications.tests.conftest import cliente_con


class AdapterQueFalla(TelegramAdapter):
    def __init__(self, error=None):
        super().__init__("123456:token-de-prueba", cliente_con(lambda r: httpx.Response(200)))
        self.error = error
        self.enviados = []

    async def send_message(self, destinatario, texto):
        if self.error is not None:
            raise self.error
        self.enviados.append((destinatario, texto))


class RegistradorQueGuarda(RegistradorIntentos):
    def __init__(self, falla=None):
        self.llamadas = []
        self.falla = falla

    async def registrar(self, **datos):
        if self.falla is not None:
            raise self.falla
        self.llamadas.append(datos)
        return datos.get("notification_id") or uuid.uuid4()


async def test_el_canal_vigilado_envia_y_recuerda_el_ultimo_error():
    real = AdapterQueFalla(ErrorEnvio("403", "bloqueado", estado_http=403))
    vigilado = CanalVigilado(real)
    assert vigilado.canal == "telegram" and vigilado.ultimo_error is None
    with pytest.raises(ErrorEnvio):
        await vigilado.send_message("chat", "texto")
    assert vigilado.ultimo_error is not None and not vigilado.ultimo_error.reintentable
    real.error = None
    await vigilado.send_message("chat", "hola")
    assert real.enviados == [("chat", "hola")]


async def test_sin_registro_devuelve_un_id_y_no_escribe_nada():
    nuevo = await SinRegistro().registrar(end_customer_id=None, channel="email", template="x", status="pending")
    existente = uuid.uuid4()
    assert isinstance(nuevo, uuid.UUID)
    assert (
        await SinRegistro().registrar(
            end_customer_id=None, channel="email", template="x", status="sent", notification_id=existente
        )
        == existente
    )


async def _intento(observador, **cambios):
    datos = {"end_customer_id": uuid.uuid4(), "channel": "email", "template": "t", "status": "pending", **cambios}
    return await observador.registrar(**datos)


async def test_el_observador_recuerda_estado_y_error_y_delega():
    real = RegistradorQueGuarda()
    observador = ObservadorDeIntentos(real)
    await _intento(observador, status="failed", last_error="boom")
    assert (observador.estado, observador.ultimo_error) == ("failed", "boom") and len(real.llamadas) == 1


async def test_por_defecto_un_fallo_del_registrador_se_propaga():
    observador = ObservadorDeIntentos(RegistradorQueGuarda(RuntimeError("log caído")))
    with pytest.raises(RuntimeError):
        await _intento(observador)


async def test_con_ante_fallo_el_envio_sigue_con_un_id_de_reemplazo():
    avisos = []
    observador = ObservadorDeIntentos(
        RegistradorQueGuarda(RuntimeError("log caído")), ante_fallo=lambda e, datos: avisos.append(type(e).__name__)
    )
    assert isinstance(await _intento(observador), uuid.UUID)
    assert avisos == ["RuntimeError"] and observador.estado == "pending"


async def test_cerrar_fallido_deja_failed_el_intento_en_pending_y_solo_ese():
    real = RegistradorQueGuarda()
    observador = ObservadorDeIntentos(real)
    await observador.cerrar_fallido("sin intento")  # sin intento en curso no hace nada
    assert real.llamadas == []
    notificacion = await _intento(observador, retry_count=2)
    await observador.cerrar_fallido("plazo_agotado")
    ultimo = real.llamadas[-1]
    assert (ultimo["status"], ultimo["last_error"], ultimo["retry_count"]) == ("failed", "plazo_agotado", 2)
    assert ultimo["notification_id"] == notificacion
    cantidad = len(real.llamadas)
    await observador.cerrar_fallido("otra vez")  # ya está en un estado final
    assert len(real.llamadas) == cantidad


# Solo para que una prueba rota no se cuelgue.
CORTE_SI_SE_CUELGA_SEG = 60


class RegistradorLento(RegistradorQueGuarda):
    """Con `soltar`, no termina de escribir hasta que se abra; `status == sent` puede colgarse una vez."""

    def __init__(self, soltar=None, colgar_sent_una_vez=False):
        super().__init__()
        self.soltar = soltar
        self.escribiendo = asyncio.Event()
        self.colgar_sent_una_vez = colgar_sent_una_vez

    async def registrar(self, **datos):
        if datos["status"] == "sent" and self.colgar_sent_una_vez:
            self.colgar_sent_una_vez = False
            await asyncio.sleep(3600)
        self.escribiendo.set()
        if self.soltar is not None:
            await self.soltar.wait()
        return await super().registrar(**datos)


async def test_con_plazo_de_registro_la_escritura_en_curso_termina_aunque_cancelen_al_que_espera():
    soltar = asyncio.Event()
    real = RegistradorLento(soltar=soltar)
    observador = ObservadorDeIntentos(real, plazo_registro=CORTE_SI_SE_CUELGA_SEG)
    tarea = asyncio.ensure_future(_intento(observador, status="sent"))
    await asyncio.wait_for(real.escribiendo.wait(), CORTE_SI_SE_CUELGA_SEG)
    tarea.cancel()
    for _ in range(50):  # el corte llega al que espera con la escritura todavía en curso
        await asyncio.sleep(0)
    soltar.set()
    with pytest.raises(asyncio.CancelledError):
        await tarea
    assert [d["status"] for d in real.llamadas] == ["sent"]  # la escritura no quedó a medias
    assert observador.estado == "sent" and observador.aceptado
    await observador.confirmar_enviado()  # ya estaba escrito: no repite
    assert len(real.llamadas) == 1


async def test_si_la_escritura_de_sent_no_llega_a_la_base_confirmar_enviado_la_completa_y_cerrar_fallido_no_la_pisa():
    real = RegistradorLento(colgar_sent_una_vez=True)
    observador = ObservadorDeIntentos(real, plazo_registro=0.5, ante_fallo=lambda e, d: None)
    await _intento(observador)  # pending
    await _intento(observador, status="sent")  # se cuelga y vence su plazo: tolerado
    assert observador.aceptado and [d["status"] for d in real.llamadas] == ["pending"]
    await observador.cerrar_fallido("plazo_agotado")  # el proveedor aceptó: no se marca failed
    assert [d["status"] for d in real.llamadas] == ["pending"]
    await observador.confirmar_enviado()
    assert [d["status"] for d in real.llamadas] == ["pending", "sent"]
