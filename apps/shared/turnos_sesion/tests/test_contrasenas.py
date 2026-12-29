"""La política de contraseñas del panel: largo mínimo, sin reglas de composición, sin contraseñas comunes."""

import pytest

from turnos_sesion.contrasenas import LARGO_MAXIMO_CARACTERES, LARGO_MINIMO_CONTRASENA, cumple_la_politica
from turnos_sesion.contrasenas_comunes import COMUNES


def _de_largo(n: int) -> str:
    return "correcto caballo bateria grapa luna"[:n].ljust(n, "x")


def test_la_lista_de_comunes_tiene_al_menos_3000_entradas():
    assert len(COMUNES) >= 3000


def test_el_borde_del_largo_minimo():
    assert cumple_la_politica("frase de paso 12")
    assert cumple_la_politica(_de_largo(LARGO_MINIMO_CONTRASENA))
    assert not cumple_la_politica(_de_largo(LARGO_MINIMO_CONTRASENA - 1))


def test_no_hay_reglas_de_composicion():
    # Solo minúsculas, sin dígitos ni símbolos: vale si es larga y no es común.
    assert cumple_la_politica("zorro marino violeta")
    assert cumple_la_politica("zorromarinovioleta")
    assert cumple_la_politica("1357246800129")


def test_una_frase_larga_con_enie_y_acentos_se_acepta_contando_caracteres_no_bytes():
    frase = "ñandú-pingüino-águila-cigüeña-murciélago-mañana-ñoño-ñu-camión-"
    assert len(frase) < 64 and len(frase.encode()) > 72
    assert cumple_la_politica(frase)
    assert cumple_la_politica("ñandú pingüino cigüeña ñoño")  # 44 caracteres con muchas ñ
    assert cumple_la_politica("ñ" * 4 + "á" * 4 + "é" * 4 + "í" * 2 + "o" * 50)  # 64 caracteres, 4 distintos


def test_el_borde_del_largo_maximo_cuenta_caracteres():
    assert cumple_la_politica(_de_largo(LARGO_MAXIMO_CARACTERES))
    assert not cumple_la_politica(_de_largo(LARGO_MAXIMO_CARACTERES + 1))
    assert LARGO_MAXIMO_CARACTERES >= 64


@pytest.mark.parametrize(
    "contrasena",
    [
        "",
        " " * 20,
        "Password123!",
        "password1234",
        "Qwerty123456",
        "123456789012",
        "iloveyou2026",
        "Contraseña2026!",
        "P@ssw0rd2026",
        "q w e r t y u i o p 1 2 3",
        "mi-contrasena-123",
        "agendemos2026!!",
        "Turnos-Turnos",
        "password2019",
        "iloveyou1999",
        "Contraseña2019!",
        "Password9999",
        "Qwerty-8472615",
        "passwordpassword",
        "contraseñacontraseña",
        "qwertyqwerty",
        "iloveyouiloveyou",
        "Password-Password-Password",
        "1234567890123456",
        "123456789123",
        "9876543210987654",
        "qwertyuiopasdfghjkl",
        "qweasdzxc123",
        "abcdefghijklmnop",
        "aaaaaaaaaaaaaaaa",
        "abababababababab",
    ],
)
def test_se_rechazan_las_comunes_las_del_producto_y_las_repetitivas(contrasena):
    assert not cumple_la_politica(contrasena)


def test_se_rechaza_una_palabra_del_contexto_del_usuario():
    assert not cumple_la_politica("Peluqueria Lola 2026", contexto=("Peluqueria Lola",))
    assert not cumple_la_politica("ana.perez.2026", contexto=("ana.perez",))
    assert cumple_la_politica("un mate amargo al atardecer", contexto=("Peluqueria Lola",))


def test_el_contexto_vacio_o_corto_no_rechaza_nada():
    assert cumple_la_politica("un mate amargo al atardecer", contexto=("", " ", "a"))


def test_una_cola_numerica_o_de_simbolos_no_salva_a_una_comun_pero_una_frase_con_numero_si_vale():
    assert not cumple_la_politica("password" + "7" * 6)
    assert cumple_la_politica("un mate amargo 2026")
    assert cumple_la_politica("1357246800129")  # solo números: no queda nada contra qué comparar


def test_repetir_una_palabra_comun_no_la_vuelve_buena_pero_dos_palabras_distintas_si_valen():
    assert not cumple_la_politica("password" * 3)
    assert cumple_la_politica("mate amargo con sol")
    assert cumple_la_politica("sol luna mar estrella")


def test_una_frase_con_algun_tramo_de_teclado_o_numeros_pero_con_mas_cosas_vale():
    assert cumple_la_politica("abc mi perro come pan 123")
    assert cumple_la_politica("el qwerty de mi abuela 2026")
