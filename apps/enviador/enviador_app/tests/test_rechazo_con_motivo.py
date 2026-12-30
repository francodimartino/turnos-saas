"""El aviso de rechazo que manda el enviador lleva el motivo del negocio, como texto plano."""

from enviador_app.tests.soporte import CHAT, EMAIL_CLIENTE, email, fila, telegram
from enviador_app.tests.test_procesador import TENANT, _mundo, _procesador, _procesar

MOTIVO = "No llegamos <a> tiempo & perdón"


async def _enviar(plantilla: str, motivo: str | None):
    f = fila(TENANT, plantilla)
    mundo = _mundo((f, [telegram(), email()]))
    mundo.motivos[f["id"]] = motivo
    procesador, tg, correo = _procesador(mundo)
    await _procesar(procesador, f)
    return mundo, tg, correo


async def test_el_rechazo_lleva_el_motivo_por_todos_los_canales():
    mundo, tg, correo = await _enviar("turno_rechazado", MOTIVO)
    ((destinatario, asunto, texto),) = correo.enviados
    assert destinatario == EMAIL_CLIENTE and MOTIVO not in asunto
    assert texto.endswith(f"Motivo del negocio: {MOTIVO}")  # va en el cuerpo de texto: nada se interpreta
    assert mundo.lecturas_de_motivo == [(str(TENANT), next(iter(mundo.motivos)))]
    assert tg.chats == [CHAT]


async def test_sin_motivo_el_aviso_queda_como_siempre():
    _, _, correo = await _enviar("turno_rechazado", None)
    assert correo.enviados[0][2].endswith("fue rechazada por el negocio.")


async def test_otra_plantilla_no_pide_el_motivo():
    mundo, _, correo = await _enviar("turno_cancelado", MOTIVO)
    assert not mundo.lecturas_de_motivo and MOTIVO not in correo.enviados[0][2]
