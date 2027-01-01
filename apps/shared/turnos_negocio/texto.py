"""Cómo entra a un mensaje lo que escribió una persona: nombres del cliente, del negocio, del servicio y de quien
atiende.

El nombre del cliente lo escribe quien reserva y los canales vuelven clickeable lo que parezca una dirección: si tiene
forma de enlace o de dominio, una arroba, barras o dos puntos, se saluda sin nombre. También se saluda sin nombre si el
campo trae un teléfono (seis o más cifras en total, aunque haya además un nombre) o si la primera palabra, sin los
signos de sus bordes, es un rótulo suelto ("Cel", "Tel", "Wa", "Nro") o lleva algo que no sea letras, apóstrofos,
guiones o puntos. Los puntos repetidos o que se ven igual cuentan como uno. Es solo para el saludo: la ficha y lo que
muestra el panel no cambian. La misma regla vale para los mensajes a mano del panel y para los que manda el enviador,
por WhatsApp, Telegram o email.
"""

import re
import unicodedata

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
# Un punto seguido de dos letras dentro de la primera palabra es la forma de un dominio aunque antes del punto haya un
# guion u otro signo. Se mira sin las marcas que acompañan a las letras, que en otros alfabetos van entre ellas.
_TERMINA_COMO_DOMINIO = re.compile(r"\.[^\W\d_]{2}")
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
    return palabra if _es_un_nombre(palabra) and not _termina_como_dominio(palabra) else ""


def _termina_como_dominio(palabra: str) -> bool:
    letras = "".join(c for c in unicodedata.normalize("NFKC", palabra) if not unicodedata.category(c).startswith("M"))
    return _TERMINA_COMO_DOMINIO.search(letras) is not None


def saludo(nombre: str | None, largo: int | None = None) -> str:
    """El saludo con el nombre de pila (o "Hola." a secas). Con `largo`, un nombre de pila más largo se corta."""
    pila = _nombre_de_pila(nombre)
    if not pila:
        return "Hola."
    if largo is not None and len(pila) > largo:
        pila = pila[: largo - 1] + "…"
    return f"Hola {pila}."


# Largo máximo del nombre del negocio en el asunto (puntos suspensivos incluidos): un nombre enorme no puede inflar el
# encabezado del email ni llevarlo más allá de lo que admite el proveedor.
MAX_NOMBRE_NEGOCIO_ASUNTO = 60


def nombre_negocio_para_asunto(nombre: str | None) -> str:
    """El nombre del negocio listo para el asunto de un email, o "" si no queda nada útil.

    El asunto es un encabezado: un salto de línea permitiría inyectar otros encabezados (p. ej. un `Bcc`). Los saltos
    y demás caracteres de control (categoría `C` de Unicode, y los separadores de línea y de párrafo) se vuelven un
    espacio, salvo los de formato (ancho cero, reordenamiento bidireccional), que se quitan: no se ven y sirven para
    disfrazar un nombre. Los espacios repetidos se unen, y un nombre largo se corta con "…". Los emails de aviso
    son de texto plano (sin HTML), así que `<`, `&` y las comillas no se interpretan y se dejan como están.
    """
    if not nombre:
        return ""
    visibles = []
    for caracter in nombre:
        categoria = unicodedata.category(caracter)
        if categoria == "Cf":
            continue
        visibles.append(" " if categoria in ("Cc", "Zl", "Zp", "Cs", "Co", "Cn") else caracter)
    compacto = " ".join("".join(visibles).split())
    if len(compacto) <= MAX_NOMBRE_NEGOCIO_ASUNTO:
        return compacto
    return compacto[: MAX_NOMBRE_NEGOCIO_ASUNTO - 1].rstrip() + "…"
