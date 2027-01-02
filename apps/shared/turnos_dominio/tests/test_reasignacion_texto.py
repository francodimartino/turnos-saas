"""El texto del aviso de cambio de persona."""

from datetime import datetime

from turnos_negocio import ZONA_HORARIA, mensaje_reasignacion

INICIO = datetime(2027, 1, 5, 15, tzinfo=ZONA_HORARIA)
DATOS = {"inicio": INICIO, "profesional": "Pedro", "anterior": "Juanita", "negocio": "Lola", "enlace": "https://x/t"}
FINAL = (
    "Tu turno del martes 5 a las 15 ahora es con Pedro. "
    "Si preferís otra cosa, podés cambiarlo o cancelarlo acá: https://x/t"
)


def test_dice_que_ya_no_atiende_solo_si_dejo_de_atender():
    assert mensaje_reasignacion(**DATOS, anterior_activo=False) == f"Juanita ya no atiende en Lola. {FINAL}"
    assert mensaje_reasignacion(**DATOS, anterior_activo=True) == FINAL


def test_con_minutos_y_sin_enlace():
    texto = mensaje_reasignacion(inicio=INICIO.replace(minute=5), profesional="Pedro")

    assert texto == (
        "Tu turno del martes 5 a las 15:05 ahora es con Pedro. Si preferís otra cosa, comunicate con el local."
    )
