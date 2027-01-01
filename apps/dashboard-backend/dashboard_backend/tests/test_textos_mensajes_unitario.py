"""El saludo de los textos de WhatsApp: un nombre que parece un enlace o una dirección no entra al mensaje.

El nombre de la ficha lo escribe quien reserva, y WhatsApp vuelve clickeable lo que tenga forma de dirección. Cada caso
se prueba en los cuatro textos que arma el módulo.
"""

import unicodedata
from datetime import datetime, timezone

import pytest

from dashboard_backend import textos_mensajes as textos

INICIO = datetime(2030, 3, 4, 13, 0, tzinfo=timezone.utc)  # noqa: UP017 (10:00 en Buenos Aires)
ENLACE = "https://agendemos.ar/estetica-inventada"

ARMADORES = {
    "recordatorio": lambda n: textos.recordatorio(n, "Local", "Corte", "Profesional", INICIO, ENLACE),
    "cambio": lambda n: textos.cambio(n, "Local", "Corte", "Profesional", INICIO, ENLACE),
    "aviso_hueco": lambda n: textos.aviso_hueco(n, "Local", "Corte", "Profesional", INICIO, ENLACE),
    "recuperacion": lambda n: textos.recuperacion(n, "Local", ENLACE),
}


def test_el_aviso_de_hueco_nombra_al_local_y_es_para_el_primero_que_lo_pida():
    texto = ARMADORES["aviso_hueco"]("Juana")

    cuando = textos._cuando(INICIO)
    assert texto == (
        f"Hola Juana. Se liberó un lugar en Local: Corte con Profesional, {cuando}. "
        f"Tomalo acá: {ENLACE}. Es para el primero que lo pida."
    )


CON_DIRECCION = {
    "enlace_https": "https://premio-falso.example/x",
    "enlace_http": "http://premio-falso.example",
    "dominio_sin_esquema": "premio-falso.example",
    "dominio_con_ruta": "premio-falso.example/x",
    "dominio_corto": "bit.ly",
    "www": "www.premio-falso.example",
    "mayusculas": "PREMIO-FALSO.EXAMPLE",
    "dominio_despues_del_nombre": "Juana premio-falso.example",
    "dominio_internacional": "premio.рф",
    "punycode": "premio.xn--p1ai",
    "direccion_ip": "192.0.2.10",
    "arroba": "juana@premio",
    "arroba_suelta": "Juana @premio",
    "barra": "Juana/premio",
    "barra_invertida": "Juana\\premio",
    "dos_puntos": "tel:12345",
    "nombre_con_punto_entre_palabras": "Ana.Maria",
    "punto_ideografico": "premio-falso。example",
    "punto_de_ancho_completo": "premio-falso．example",
    "punto_ideografico_angosto": "premio-falso｡example",
    "punto_guia": "premio-falso․example",
    "letras_de_ancho_completo": "ｐｒｅｍｉｏ．ｃｏｍ",
    "barra_de_ancho_completo": "premio／x",
    "barra_de_fraccion": "premio⁄x",
    "barra_de_division": "premio∕x",
    "arroba_de_ancho_completo": "juana＠premio",
    "dos_puntos_de_ancho_completo": "tel：12345",
    "dos_puntos_de_proporcion": "tel∶12345",
    "espacio_de_ancho_cero": "premio-falso.\u200bexample",
    "guion_blando": "premio-falso\u00ad.ex\u00adample",
    "marca_invisible_combinante": "premio-falso.\u034fexample",
    "selector_de_variacion": "premio-falso.\ufe0fexample",
    "relleno_hangul": "premio-falso.\u3164example",
    "control": "premio-falso.\x00example",
}

NOMBRES_REALES = {
    "María José": "María",
    "D'Angelo": "D'Angelo",
    "O’Connor": "O’Connor",
    "Pérez-Gómez": "Pérez-Gómez",
    "J. P. López": "J.",
    "J.P. López": "J.P.",
    "Ma. Eugenia": "Ma.",
    "M.ª José": "M.ª",
    "Juana.": "Juana.",
    "Agustín Núñez Jr.": "Agustín",
    "Zoë": "Zoë",
    "Jose\u0301": "Jose\u0301",
    "Gal·la": "Gal·la",
    "Ana 💅": "Ana",
}


@pytest.mark.parametrize("armar", ARMADORES.values(), ids=ARMADORES)
@pytest.mark.parametrize("nombre", CON_DIRECCION.values(), ids=CON_DIRECCION)
def test_un_nombre_con_forma_de_direccion_no_entra_al_texto(armar, nombre):
    texto = armar(nombre)
    assert texto.startswith("Hola. ")
    assert texto == armar(None)


@pytest.mark.parametrize("armar", ARMADORES.values(), ids=ARMADORES)
@pytest.mark.parametrize(("nombre", "de_pila"), NOMBRES_REALES.items(), ids=NOMBRES_REALES)
def test_un_nombre_real_se_conserva_en_el_saludo(armar, nombre, de_pila):
    esperado = de_pila.rstrip(".")
    assert armar(nombre).startswith(f"Hola {esperado}. ")


# Lo que no sirve para saludar: un teléfono cargado como nombre, o solo signos.
SIN_NOMBRE = {
    "telefono internacional": "+54 9 11 5550-0101",
    "telefono pegado": "+5491155500101",
    "telefono local": "(011) 15-5550-0101",
    "telefono con rotulo": "Cel.1155500101",
    "puntos": "..",
    "puntos suspensivos": "\u2026",
    "guion": "-",
    "signos": "?? !!",
    "emoji": "\U0001f485",
    "relleno invisible": "\u115f\u115f",
    "rotulo y telefono separados": "Cel 1155500101",
    "rotulo con punto y telefono": "Tel. 11 5550-0101",
    "otro rotulo": "WhatsApp 1155500101",
    "cifras en la palabra": "Juana2",
    "sin nombre 0": "Cel- 1155500101",
    "sin nombre 1": "Tel- 11 5550-0101",
    "sin nombre 2": "Cel· 1155500101",
    "sin nombre 3": "Tlf 1155500101",
    "sin nombre 4": "Wa 1155500101",
    "sin nombre 5": "Nro 1155500101",
    "sin nombre 6": "Renée 1155500101",
    "sin nombre 7": "Ana (11) 5550-01",
    "sin nombre 8": "tlf",
    "sin nombre 9": "Tfno.",
    "sin nombre 10": "wa",
    "sin nombre 11": "WP",
    "sin nombre 12": "Wasap",
    "sin nombre 13": "nro",
    "sin nombre 14": "Numero",
    "sin nombre 15": "Número",
    "sin nombre 16": "Cel-",
    "sin nombre 17": "-Tel:",
    "sin nombre 18": "·Cel·",
    "sin nombre 19": "- '",
}


@pytest.mark.parametrize("armar", ARMADORES.values(), ids=ARMADORES)
@pytest.mark.parametrize("nombre", SIN_NOMBRE.values(), ids=SIN_NOMBRE)
def test_un_telefono_o_solo_signos_no_se_usan_de_nombre(armar, nombre):
    assert armar(nombre) == armar(None)


@pytest.mark.parametrize("armar", ARMADORES.values(), ids=ARMADORES)
@pytest.mark.parametrize(
    ("nombre", "saludo"),
    [
        ("Ma..", "Hola Ma. "),
        ("J.", "Hola J. "),
        ("J..", "Hola J. "),
        ("Ana\u2026", "Hola Ana. "),
        ("\u00c1ngela.", "Hola \u00c1ngela. "),
        ("-Ana-", "Hola Ana. "),
        ("'Juana',", "Hola Juana. "),
        ("O'Connor", "Hola O'Connor. "),
        ("Ana-Mar\u00eda", "Hola Ana-Mar\u00eda. "),
        ("J.P.", "Hola J.P. "),
        ("Jos\u00e9", "Hola Jos\u00e9. "),
        ("Ren\u00e9e 12345", "Hola Ren\u00e9e. "),
        ("J..P", "Hola J.P. "),
        ("J\u2025P", "Hola J.P. "),
        ("Ma..Eugenia", "Hola. "),
        ("Ana\u2024", "Hola Ana. "),
        ("Ana\u2025", "Hola Ana. "),
        ("Ana\ufe52", "Hola Ana. "),
        ("Ana.\u2024", "Hola Ana. "),
        ("Ma.\ufe0f", "Hola Ma. "),
        ("Ma.\u034f.", "Hola Ma. "),
        ("Ana.\u3164", "Hola Ana. "),
        ("Ana.\u0301", "Hola. "),
    ],
    ids=[
        "dos puntos finales",
        "inicial",
        "inicial repetida",
        "suspensivos",
        "con acento",
        "signos en los bordes",
        "comillas en los bordes",
        "apostrofo",
        "compuesto con guion",
        "iniciales",
        "acento",
        "menos de seis cifras",
        "repetidos en medio",
        "de dos en medio",
        "queda como un dominio",
        "punto guia",
        "de dos puntos",
        "punto chico",
        "punto y punto guia",
        "selector invisible",
        "marca invisible",
        "relleno invisible",
        "marca suelta",
    ],
)
def test_el_saludo_nunca_sale_con_puntos_dobles(armar, nombre, saludo):
    texto = armar(nombre)
    assert texto.startswith(saludo), texto
    primera = unicodedata.normalize("NFKC", texto.split(" ", 3)[1])  # los puntos que se ven igual cuentan igual
    assert ".." not in primera
