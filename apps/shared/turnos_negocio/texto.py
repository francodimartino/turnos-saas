"""Cómo entra a un mensaje lo que escribió una persona: nombres del cliente, del negocio, del servicio y de quien
atiende.

El nombre del cliente lo escribe quien reserva y los canales vuelven clickeable lo que parezca una dirección: si tiene
forma de enlace o de dominio, una arroba, barras o dos puntos, se saluda sin nombre.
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
_INVISIBLES = frozenset("\u115f\u1160\u2800")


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
    return _PARECE_DIRECCION.search(visible) is not None


def saludo(nombre: str | None, largo: int | None = None) -> str:
    """El saludo con el primer nombre (o "Hola." a secas). Con `largo`, un primer nombre más largo se corta."""
    partes = [] if _parece_direccion(nombre or "") else limpio(nombre).split()
    if not partes:
        return "Hola."
    pila = partes[0]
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
