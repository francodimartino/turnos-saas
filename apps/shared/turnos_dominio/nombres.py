"""Limpieza del nombre de una persona antes de guardarlo: la usan la web de reservas y el bot.

El nombre se muestra en el panel del negocio y en su calendario, así que no puede llevar caracteres que no se ven ni
que cambien cómo se lee.
"""

import unicodedata

# Categorías Unicode que nunca van en un nombre: controles (Cc), de formato (Cf: bidi, ancho cero, BOM), separadores de
# línea y de párrafo (Zl, Zp), sustitutos sueltos (Cs), uso privado (Co) y sin asignar (Cn).
_CATEGORIAS_PROHIBIDAS_EN_NOMBRE = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"})
MAX_MARCAS_SEGUIDAS_EN_NOMBRE = 3
# Caracteres que no se ven aunque no sean de formato (rellenos de hangul, uniones y selectores de variación, el
# braille en blanco): las propiedades «ignorable por defecto» de Unicode que la categoría general no alcanza. Rangos
# cerrados (desde, hasta).
_INVISIBLES_EN_NOMBRE = (
    (0x034F, 0x034F),  # combinante unión de grafemas
    (0x115F, 0x1160),  # rellenos de hangul (jamo)
    (0x17B4, 0x17B5),  # vocales inherentes del jemer
    (0x180B, 0x180F),  # selectores de variación mongoles
    (0x2800, 0x2800),  # braille en blanco
    (0x3164, 0x3164),  # relleno de hangul
    (0xFE00, 0xFE0F),  # selectores de variación
    (0xFFA0, 0xFFA0),  # relleno de hangul de ancho medio
    (0xE0100, 0xE01EF),  # selectores de variación suplementarios
)


class NombreNoValido(ValueError):
    """Nombre vacío, sin letras o con caracteres que no se ven. El mensaje nunca repite el valor."""


def limpiar_nombre(texto: str | None) -> str | None:
    """Normaliza (NFC) y recorta; rechaza un nombre vacío, sin ninguna letra o con caracteres que no se ven.

    Se rechazan los controles y los caracteres de formato Unicode (invertir el texto, ancho cero, saltos de línea
    «invisibles»), porque el nombre se muestra en el panel del negocio y en el calendario: con ellos, «Ana» puede
    leerse como otra cosa o quedar sin nombre visible. Hace falta al menos una letra y no más de
    `MAX_MARCAS_SEGUIDAS_EN_NOMBRE` marcas combinantes seguidas. `None` si no se mandó.
    """
    if texto is None:
        return None
    nombre = unicodedata.normalize("NFC", texto).strip()
    if not nombre:
        raise NombreNoValido
    marcas = 0
    hay_letra = False
    for caracter in nombre:
        categoria = unicodedata.category(caracter)
        if categoria in _CATEGORIAS_PROHIBIDAS_EN_NOMBRE or any(
            desde <= ord(caracter) <= hasta for desde, hasta in _INVISIBLES_EN_NOMBRE
        ):
            raise NombreNoValido
        marcas = marcas + 1 if categoria.startswith("M") else 0
        if marcas > MAX_MARCAS_SEGUIDAS_EN_NOMBRE:
            raise NombreNoValido
        hay_letra = hay_letra or categoria.startswith("L")
    if not hay_letra:
        raise NombreNoValido
    return nombre
