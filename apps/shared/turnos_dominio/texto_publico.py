"""Texto público de un negocio (la dirección que muestra la web de reservas): sin HTML, sin links ni direcciones.

Un texto que el negocio escribe y la web muestra a clientes no puede llevar enlaces: serviría para derivar a un sitio
ajeno o para phishing con la marca del negocio. Se rechaza lo que parece un link, escrito como sea:

- HTML: una etiqueta (`<b>`, `</a>`, `<!--`) o una entidad (`&lt;`, `&#60;`).
- Un esquema (`http:`, `https:`, `ftp:`, `mailto:`, `javascript:`, `data:`, `file:`, `tel:`, `sms:`, `ws:`, `wss:`).
- `www.` y direcciones sin esquema (`ejemplo.com`, `ejemplo.com.ar`, `bit.ly/x`, un correo, una IP).

Antes de buscar, el texto se normaliza para que las variantes comunes no pasen: NFKC (ancho completo `ｈｔｔｐ`,
`ｗｗｗ．`), mayúsculas, caracteres invisibles (ancho cero, soft hyphen), puntos de otros alfabetos (`。`) y letras
cirílicas o griegas que se parecen a las latinas (`аpp.com`). La búsqueda nunca levanta una excepción distinta de la de
validación: un texto de más de `MAX_LARGO_EVALUADO` caracteres se considera no válido sin evaluarlo.

Los textos que ya estaban guardados con un link no se tocan ni se ocultan: la web los muestra como texto plano, sin
enlazar (React escapa el texto y la dirección nunca se arma como `href`). La regla rige al guardar.

`DOMINIOS_PERMITIDOS` es la lista blanca de dominios que se podrán enlazar si el producto alguna vez los admite. Hoy
está vacía: ningún dominio pasa. Un dominio de la lista permite escribir ese host (o un subdominio suyo) sin esquema o
con `http(s)`, nunca HTML, `mailto:`, `javascript:` ni otro esquema.
"""

import re
import unicodedata
from typing import Any

# Claves de `tenants.settings` cuyo valor ve el público.
CLAVES_TEXTO_PUBLICO = ("local_direccion",)

# Largo máximo que se evalúa. Un texto público real mide a lo sumo 500 caracteres (lo exige `settings_tenant`); más
# que esto se trata como no válido sin evaluarlo, para que una entrada enorme no cueste tiempo de CPU.
MAX_LARGO_EVALUADO = 2000

# Dominios que se pueden escribir en un texto público. Vacía a propósito.
DOMINIOS_PERMITIDOS: tuple[str, ...] = ()

# Esquemas que nunca se admiten, ni con un dominio de la lista blanca.
ESQUEMAS_PROHIBIDOS = ("mailto", "javascript", "data", "file", "tel", "sms", "ftp", "ws", "wss", "vbscript", "blob")
ESQUEMAS_WEB = ("http", "https")

_TLDS = (
    "com|net|org|edu|gov|mil|int|info|biz|name|pro|app|dev|io|me|ly|co|tv|cc|xyz|online|site|shop|store|link|click|"
    "page|top|club|live|tech|cloud|ar|br|cl|uy|py|bo|pe|ec|ve|mx|us|uk|es|fr|de|it|pt|ru|cn|jp|gl|gd|vu|to|ws|sh|gg"
)

_CONFUNDIBLES = str.maketrans(
    {
        # cirílico
        "а": "a", "в": "b", "с": "c", "е": "e", "н": "h", "к": "k", "м": "m", "о": "o", "р": "p", "т": "t",
        "х": "x", "у": "y", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ɡ": "g", "ӏ": "l",
        # griego
        "α": "a", "ο": "o", "ρ": "p", "ν": "v", "τ": "t", "ι": "i", "κ": "k", "χ": "x", "υ": "u", "ε": "e",
        # puntos y barras de otros alfabetos que NFKC no unifica
        "。": ".", "｡": ".", "۔": ".", "։": ":", "∕": "/", "⁄": "/", "⧸": "/",
    }
)  # fmt: skip

_ETIQUETA = re.compile(r"<\s*[/!?a-z]")
_ENTIDAD = re.compile(r"&(?:#x?[0-9a-f]{1,8}|[a-z][a-z0-9]{1,31});")
_ESQUEMA = re.compile(r"(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,15}):(//|[a-z0-9])")
_WWW = re.compile(r"(?<![a-z0-9])www\d{0,3}\s*\.")
_HOST = re.compile(
    rf"(?<![a-z0-9@.-])((?:[a-z0-9](?:[a-z0-9-]{{0,61}}[a-z0-9])?\.)+(?:{_TLDS}|xn--[a-z0-9-]+))(?![a-z0-9-])"
)
_CORREO = re.compile(r"[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_IP = re.compile(r"(?<!\d)\d{1,3}(?:\.\d{1,3}){3}(?!\d)")


class ErrorTextoPublico(ValueError):
    """El texto parece HTML o un link. El mensaje nombra la clave y nunca el valor."""


def _normalizar(texto: str) -> str:
    sin_invisibles = "".join(c for c in texto if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFKC", sin_invisibles).casefold().translate(_CONFUNDIBLES)


def _host_permitido(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in (x.casefold() for x in DOMINIOS_PERMITIDOS))


def contiene_enlace(texto: str) -> bool:
    """`True` si el texto lleva HTML, un esquema, `www.` o una dirección sin esquema que no esté en la lista blanca."""
    if len(texto) > MAX_LARGO_EVALUADO:
        return True
    t = _normalizar(texto)
    if _ETIQUETA.search(t) or _ENTIDAD.search(t) or _CORREO.search(t) or _IP.search(t):
        return True
    esquemas = [(m.group(1), m.group(2)) for m in _ESQUEMA.finditer(t)]
    for nombre, siguiente in esquemas:
        # Un esquema de los prohibidos cuenta siempre; cualquier otro ("piso:2") solo si lleva `//` (`foo://`).
        if nombre in ESQUEMAS_PROHIBIDOS or (nombre not in ESQUEMAS_WEB and siguiente == "//"):
            return True
    hosts = [m.group(1) for m in _HOST.finditer(t)]
    if any(not _host_permitido(h) for h in hosts):
        return True
    # `www.` o `http:` sin ningún dominio reconocible detrás (o con la lista vacía) es un link igual.
    sin_dominio_valido = not hosts
    return sin_dominio_valido and (bool(_WWW.search(t)) or any(n in ESQUEMAS_WEB for n, _ in esquemas))


def validar_texto_publico(clave: str, valor: Any) -> None:
    """Levanta `ErrorTextoPublico` si `valor` (un texto) lleva HTML o un link; lo que no es texto no es de la regla."""
    if isinstance(valor, str) and contiene_enlace(valor):
        raise ErrorTextoPublico(f"{clave} no puede llevar links, direcciones web ni HTML")


def validar_textos_publicos(settings: dict[str, Any]) -> None:
    """Aplica `validar_texto_publico` a las claves de `CLAVES_TEXTO_PUBLICO` presentes en `settings`."""
    for clave in CLAVES_TEXTO_PUBLICO:
        if clave in settings:
            validar_texto_publico(clave, settings[clave])
