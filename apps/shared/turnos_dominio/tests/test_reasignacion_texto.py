"""El asunto y los textos del aviso de cambio de persona, palabra por palabra."""

from datetime import datetime

import pytest
from turnos_negocio import ZONA_HORARIA, asunto_reasignacion, email_reasignacion, mensaje_reasignacion

INICIO = datetime(2027, 1, 5, 15, tzinfo=ZONA_HORARIA)
DATOS = {
    "inicio": INICIO,
    "profesional": "Pedro",
    "servicio": "Corte",
    "cliente": "Ana Pérez",
    "anterior": "Juanita",
    "anterior_activo": False,
    "negocio": "Lola",
    "enlace": "https://x/t",
}


def test_el_email_en_plazo():
    assert email_reasignacion(**DATOS) == (
        "Hola Ana.\n"
        "Juanita ya no atiende en Lola. Tu turno del martes 5 de enero a las 15:00 ahora es con Pedro. "
        "El servicio (Corte), el día y la hora no cambian.\n"
        "Si preferís otra cosa, podés cambiarlo o cancelarlo.\n"
        "Ver mi turno: https://x/t"
    )


def test_telegram_en_plazo():
    assert mensaje_reasignacion(**DATOS) == (
        "Hola Ana. Juanita ya no atiende en Lola. Tu turno del martes 5 a las 15:00 (Corte) ahora es con Pedro. "
        "Si preferís otra cosa, podés cambiarlo o cancelarlo acá: https://x/t"
    )


def test_fuera_del_plazo_cambia_la_ultima_oracion_y_el_enlace_queda_para_verlo():
    email = email_reasignacion(**DATOS, en_plazo=False)
    telegram = mensaje_reasignacion(**DATOS, en_plazo=False)

    assert email.endswith("no cambian.\nSi no te sirve, escribile al local.\nVer mi turno: https://x/t")
    assert telegram.endswith("ahora es con Pedro. Si no te sirve, escribile al local.\nVer mi turno: https://x/t")
    assert "cancelarlo" not in email + telegram


@pytest.mark.parametrize("armar", [email_reasignacion, mensaje_reasignacion])
def test_si_quien_lo_atendia_sigue_activo_no_dice_que_ya_no_atiende(armar):
    texto = armar(**{**DATOS, "anterior_activo": True})

    assert "ya no atiende" not in texto and "Juanita" not in texto
    assert texto.replace("\n", " ").startswith("Hola Ana. Tu turno del martes 5")


def test_con_minutos_sin_enlace_y_sin_nombres():
    texto = mensaje_reasignacion(inicio=INICIO.replace(minute=5), profesional=None)

    assert texto == (
        "Hola. Tu turno del martes 5 a las 15:05 ahora es con otra persona. "
        "Si preferís otra cosa, comunicate con el local."
    )


def test_el_asunto():
    assert asunto_reasignacion(inicio=INICIO, profesional="Pedro", negocio="Lola") == (
        "Lola: tu turno del martes 5 ahora es con Pedro"
    )
    assert asunto_reasignacion(inicio=INICIO, profesional="Pedro") == "Tu turno del martes 5 ahora es con Pedro"


def test_el_asunto_no_admite_saltos_de_linea_y_acota_los_nombres():
    asunto = asunto_reasignacion(
        inicio=INICIO, profesional="Pedro\r\nBcc: x@y.com" + "a" * 500, negocio="Lola\nSubject: otro\u2028" + "b" * 500
    )

    assert not {"\r", "\n", "\u2028"} & set(asunto)
    assert len(asunto) < 180


@pytest.mark.parametrize("armar", [email_reasignacion, mensaje_reasignacion])
@pytest.mark.parametrize(
    "nombre",
    [
        "www.premio.com",
        "ana@x.com",
        "http://premio",
        "Entrá/acá",
        "1155554444",
        "evil..com",
        "evil-.com",
        "हिः.com",
        "premio'.भारत",
    ],
)
def test_un_nombre_con_forma_de_direccion_no_entra_al_saludo(armar, nombre):
    texto = armar(**{**DATOS, "cliente": nombre})

    assert texto.startswith("Hola.") and nombre not in texto


@pytest.mark.parametrize("armar", [email_reasignacion, mensaje_reasignacion])
@pytest.mark.parametrize(
    ("nombre", "de_pila"),
    [
        ("J.", "J"),
        ("J.P. López", "J.P"),
        ("Ma. José", "Ma"),
        ("Mª", "Mª"),
        ("M.ª José", "M.ª"),
        ("Ana-María", "Ana-María"),
    ],
)
def test_un_nombre_abreviado_o_compuesto_se_saluda_como_siempre(armar, nombre, de_pila):
    assert armar(**{**DATOS, "cliente": nombre}).startswith(f"Hola {de_pila}.")


@pytest.mark.parametrize("armar", [email_reasignacion, mensaje_reasignacion])
def test_los_nombres_largos_o_con_saltos_de_linea_entran_acotados_y_en_una_linea(armar):
    texto = armar(**{**DATOS, "cliente": "A" * 500, "profesional": "Pe\ndro" + "o" * 500, "servicio": "C" * 500})

    assert "Pe dro" in texto and len(texto) < 500
