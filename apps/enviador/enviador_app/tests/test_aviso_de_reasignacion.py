"""El enviador y el aviso de cambio de persona: lo vigente, con su enlace privado."""

from datetime import datetime, timedelta

import pytest
from turnos_dominio.lista_espera import huella_de_clave_de_enlace
from turnos_negocio import ZONA_HORARIA

from enviador_app.tests.soporte import email, fila, telegram
from enviador_app.tests.test_procesador import TENANT, _cierre, _mundo, _procesador, _procesar

DATOS = {
    "vigente": True,
    "anterior": "Juanita",
    "anterior_activo": False,
    "slug": "lola",
    "cliente": "Ana Pérez",
    "plazo": "2",
}
# Lejos en el tiempo: dentro del plazo para cambiar online sea cual sea el día en que corra la prueba.
FUTURO = datetime(2099, 1, 6, 15, tzinfo=ZONA_HORARIA)


def _destinos(inicio=FUTURO):
    datos = {"professional_name": "Pedro", "service_name": "Corte", "starts_at": inicio}
    return [telegram(**datos), email(**datos)]


async def test_manda_lo_vigente_por_cada_canal_con_su_texto_y_el_enlace():
    f = fila(TENANT, "turno_reasignado")
    m = _mundo((f, _destinos()))
    m.reasignaciones[f["id"]] = DATOS
    proc, tg, correo = _procesador(m, origen_web="https://agendemos.ar")

    salida = await _procesar(proc, f)

    assert salida.tipo == "enviada"
    ((_, cuerpo),) = tg.pedidos
    texto = cuerpo["text"]
    assert texto.startswith("Hola Ana. Juanita ya no atiende en Peluquería Sol. Tu turno del martes 6 a las 15:00 ")
    assert "(Corte) ahora es con Pedro. Si preferís otra cosa, podés cambiarlo o cancelarlo acá: " in texto
    token = texto.split("https://agendemos.ar/lola/turno#")[1]
    assert m.huellas_de_enlace == [huella_de_clave_de_enlace(token)]  # se guarda la huella, nunca el token
    _, asunto, del_email = correo.enviados[0][:3]
    assert asunto == "Peluquería Sol: tu turno del martes 6 ahora es con Pedro"
    assert del_email.startswith("Hola Ana.\nJuanita ya no atiende en Peluquería Sol. Tu turno del martes 6 de enero")
    assert del_email.endswith(f"Ver mi turno: https://agendemos.ar/lola/turno#{token}")


@pytest.mark.parametrize(
    "plazo, en_plazo", [("2", True), (None, True), ("720", False)], ids=["dos_horas", "sin_ajuste", "un_mes"]
)
async def test_la_ultima_oracion_sigue_el_plazo_del_negocio(plazo, en_plazo):
    f = fila(TENANT, "turno_reasignado")
    m = _mundo((f, _destinos(datetime.now(ZONA_HORARIA) + timedelta(days=3))))
    m.reasignaciones[f["id"]] = {**DATOS, "plazo": plazo}
    proc, tg, correo = _procesador(m, origen_web="https://agendemos.ar")

    await _procesar(proc, f)

    ((_, cuerpo),) = tg.pedidos
    for texto in (cuerpo["text"], correo.enviados[0][2]):
        assert ("Si no te sirve, escribile al local." in texto) is not en_plazo
        assert "https://agendemos.ar/lola/turno#" in texto


async def test_si_ya_no_esta_vigente_no_manda_nada():
    f = fila(TENANT, "turno_reasignado")
    m = _mundo((f, [telegram()]))
    m.reasignaciones[f["id"]] = {**DATOS, "vigente": False}
    proc, tg, correo = _procesador(m, origen_web="https://agendemos.ar")

    await _procesar(proc, f)

    assert tg.pedidos == [] and correo.enviados == []
    assert _cierre(m, f)[:2] == ("failed", "reasignacion_no_vigente")
