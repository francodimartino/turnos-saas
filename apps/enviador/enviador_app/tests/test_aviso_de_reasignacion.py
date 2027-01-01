"""El enviador y el aviso de cambio de persona: lo vigente, con su enlace privado."""

from turnos_dominio.lista_espera import huella_de_clave_de_enlace

from enviador_app.tests.soporte import email, fila, telegram
from enviador_app.tests.test_procesador import TENANT, _cierre, _mundo, _procesador, _procesar

DATOS = {"vigente": True, "anterior": "Juanita", "anterior_activo": False, "slug": "lola"}


async def test_manda_lo_vigente_por_todos_los_canales_con_el_enlace():
    f = fila(TENANT, "turno_reasignado")
    m = _mundo((f, [telegram(professional_name="Pedro"), email(professional_name="Pedro")]))
    m.reasignaciones[f["id"]] = DATOS
    proc, tg, correo = _procesador(m, origen_web="https://agendemos.ar")

    salida = await _procesar(proc, f)

    assert salida.tipo == "enviada"
    ((_, cuerpo),) = tg.pedidos
    texto = cuerpo["text"]
    assert texto == correo.enviados[0][2]
    assert texto.startswith("Juanita ya no atiende en Peluquería Sol. Tu turno del ")
    assert "ahora es con Pedro." in texto
    token = texto.split("https://agendemos.ar/lola/turno#")[1]
    assert m.huellas_de_enlace == [huella_de_clave_de_enlace(token)]  # se guarda la huella, nunca el token
    assert correo.enviados[0][1] == "Tu turno ahora es con otra persona · Peluquería Sol"


async def test_si_ya_no_esta_vigente_no_manda_nada():
    f = fila(TENANT, "turno_reasignado")
    m = _mundo((f, [telegram()]))
    m.reasignaciones[f["id"]] = {**DATOS, "vigente": False}
    proc, tg, correo = _procesador(m, origen_web="https://agendemos.ar")

    await _procesar(proc, f)

    assert tg.pedidos == [] and correo.enviados == []
    assert _cierre(m, f)[:2] == ("failed", "reasignacion_no_vigente")
