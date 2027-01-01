"""Los textos de los mensajes de WhatsApp que el negocio manda a mano y su enlace `wa.me` (ARCHITECTURE.md §7.1).

Sin FastAPI ni base. Lo que viene de la base (nombres de la persona, del negocio, del servicio y del profesional) se
limpia antes de entrar al texto: sin caracteres de control ni de formato y en una sola línea. Las notas internas de la
ficha no llegan acá: ninguna función de este módulo las recibe.

El nombre de la persona lo escribe quien reserva y WhatsApp vuelve clickeable lo que parezca una dirección: si tiene
forma de enlace o de dominio, una arroba, barras o dos puntos, el texto saluda sin nombre. También saluda sin nombre si
el campo trae un teléfono (seis o más cifras en total, aunque haya además un nombre) o si la primera palabra, sin los
signos de sus bordes, es un rótulo suelto ("Cel", "Tel", "Wa", "Nro") o lleva algo que no sea letras, apóstrofos,
guiones o puntos. Los puntos repetidos o que se ven igual cuentan como uno. Es solo para el saludo: la ficha y lo que
muestra el panel no cambian.
"""

import re
import unicodedata
from datetime import datetime
from urllib.parse import quote

from turnos_negocio import ZONA_HORARIA

_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

# Barras, arroba y dos puntos; un punto entre una letra o número y dos letras (la forma de un dominio); una IP. Un punto
# seguido de espacio o de una sola letra ("Ma. Eugenia", "J.P. López") no entra.
_PARECE_DIRECCION = re.compile(r"[/\\@:]|[^\W_]\.[^\W\d_]{2}|\d+(?:\.\d+){3}")
# Lo que se lee como esos signos y la normalización NFKC no convierte: el punto ideográfico (vale como punto en un
# dominio), las barras de fracción y de división y los dos puntos de proporción y modificador.
_SIGNOS_PARECIDOS = str.maketrans("\u3002\u2044\u2215\u29f8\u2236\ua789", ".///::")
# Letras y símbolos que no se ven (rellenos hangul y patrón braille vacío). Las marcas combinantes se descartan aparte.
_INVISIBLES = frozenset("\u115f\u1160\u2800\u3164\uffa0")
# Marcas que no cambian lo que se ve: el unidor de grafemas y los selectores de variación.
_MARCAS_INVISIBLES = re.compile("[\u034f\u180b-\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
# Lo que se ve como uno o varios puntos: guía de uno y de dos, suspensivos y los puntos de otro ancho.
_PUNTOS_PARECIDOS = str.maketrans(dict.fromkeys("\u2024\u2025\u2026\u3002\ufe52\uff0e\uff61", "."))
_PUNTOS_REPETIDOS = re.compile(r"\.{2,}")
# Lo que puede acompañar a las letras de un nombre ("D'Angelo", "O’Connor", "Pérez-Gómez", "J.P.", "Gal·la").
_SIGNOS_DE_UN_NOMBRE = frozenset("'\u2019-.\u00b7")
# Con seis cifras o más, en total y con o sin separadores, el campo trae un teléfono.
_CIFRAS_DE_UN_TELEFONO = 6
# Los signos que se quitan de los dos bordes de la primera palabra.
_SIGNOS_DE_BORDE = ".-'\u2019\u00b7,;:"
# Rótulos de teléfono que quedaron sin el número ("Cel").
_ROTULOS_DE_TELEFONO = frozenset(
    [
        "cel",
        "celu",
        "celular",
        "tel",
        "telefono",
        "teléfono",
        "fono",
        "movil",
        "móvil",
        "wsp",
        "wpp",
        "wapp",
        "whatsapp",
        "tlf",
        "tfno",
        "wa",
        "wp",
        "wasap",
        "nro",
        "numero",
        "número",
    ]
)


def limpio(valor: str | None) -> str:
    """`valor` en una sola línea y sin caracteres de control ni invisibles (cadena vacía si no hay nada)."""
    visibles = "".join(
        " " if c.isspace() else c for c in valor or "" if c.isspace() or not unicodedata.category(c).startswith("C")
    )
    return " ".join(visibles.split())


def _parece_direccion(nombre: str) -> bool:
    """Si el nombre tiene forma de enlace, dominio o correo, aun escrito con signos de otro ancho o con invisibles."""
    normalizado = limpio(unicodedata.normalize("NFKC", nombre)).translate(_SIGNOS_PARECIDOS)
    visible = "".join(c for c in normalizado if c not in _INVISIBLES and unicodedata.category(c) not in ("Mn", "Me"))
    return _PARECE_DIRECCION.search(_PUNTOS_REPETIDOS.sub(".", visible)) is not None


def _es_un_nombre(palabra: str) -> bool:
    """Letras, con sus tildes, y a lo sumo apóstrofos, guiones o puntos; al menos una letra."""
    tras_una_letra = False
    for c in palabra:
        if c.isalpha():
            tras_una_letra = True
        elif not (tras_una_letra and unicodedata.category(c) in ("Mn", "Mc")):
            if c not in _SIGNOS_DE_UN_NOMBRE:
                return False
            tras_una_letra = False
    return any(c.isalpha() for c in palabra)


def _nombre_de_pila(nombre: str | None) -> str:
    """La primera palabra del nombre, sin invisibles, con los puntos repetidos en uno y sin signos en los bordes (el
    saludo pone su punto). Vacía si el campo trae un teléfono o parece una dirección, o si esa palabra no sirve para
    saludar."""
    cifras = sum(c.isdigit() for c in unicodedata.normalize("NFKC", nombre or ""))
    if cifras >= _CIFRAS_DE_UN_TELEFONO or _parece_direccion(nombre or ""):
        return ""
    visible = _MARCAS_INVISIBLES.sub("", "".join(c for c in limpio(nombre) if c not in _INVISIBLES))
    partes = _PUNTOS_REPETIDOS.sub(".", visible.translate(_PUNTOS_PARECIDOS)).split()
    if not partes:
        return ""
    palabra = partes[0].strip(_SIGNOS_DE_BORDE)
    if unicodedata.normalize("NFKC", palabra).casefold() in _ROTULOS_DE_TELEFONO:
        return ""
    return palabra if _es_un_nombre(palabra) else ""


def _saludo(nombre: str | None) -> str:
    de_pila = _nombre_de_pila(nombre)
    return f"Hola {de_pila}." if de_pila else "Hola."


def _cuando(inicio: datetime) -> str:
    local = inicio.astimezone(ZONA_HORARIA)
    return f"{_DIAS[local.weekday()]} {local.day}/{local.month} a las {local:%H:%M}"


def recordatorio(
    nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str
) -> str:
    return (
        f"{_saludo(nombre)} Te recordamos tu turno en {limpio(negocio)}: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. Confirmalo, cambialo o cancelalo acá: {enlace}"
    )


def cambio(nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str) -> str:
    return (
        f"{_saludo(nombre)} Tu turno en {limpio(negocio)} quedó así: {limpio(servicio)} con "
        f"{limpio(profesional)}, el {_cuando(inicio)}. Podés confirmarlo, cambiarlo o cancelarlo acá: {enlace}"
    )


def aviso_hueco(
    nombre: str | None, negocio: str, servicio: str, profesional: str, inicio: datetime, enlace: str
) -> str:
    return (
        f"{_saludo(nombre)} Se liberó un lugar en {limpio(negocio)}: {limpio(servicio)} con "
        f"{limpio(profesional)}, {_cuando(inicio)}. Tomalo acá: {enlace}. Es para el primero que lo pida."
    )


def recuperacion(nombre: str | None, negocio: str, enlace: str) -> str:
    return (
        f"{_saludo(nombre)} Hace un tiempo que no te vemos en {limpio(negocio)}. "
        f"Cuando quieras, reservá tu turno acá: {enlace}"
    )


def url_de_whatsapp(telefono_e164: str, texto: str) -> str:
    """El enlace que abre el chat de ese teléfono con el texto escrito (no lo manda)."""
    return f"https://wa.me/{telefono_e164.lstrip('+')}?text={quote(texto, safe='')}"
