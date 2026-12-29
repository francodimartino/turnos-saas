"""Política de contraseñas del panel, alineada con lo que recomienda NIST SP 800-63B: largo y lista de comunes, sin
reglas de composición.

  - Al menos 12 caracteres y, como mucho, 128 (se cuentan caracteres, no bytes: una frase con `ñ` o acentos vale igual).
  - Sin exigir mayúsculas, dígitos ni símbolos: una frase larga en minúsculas es válida.
  - Se rechaza lo que está en la lista de contraseñas comunes (`contrasenas_comunes.COMUNES`), también con los
    cambios típicos (mayúsculas, espacios y separadores, `@` por `a`, `0` por `o`, un número o símbolos al final), las
    palabras del producto, las del contexto de la persona (su email, el nombre de su negocio), las repetitivas, las que
    repiten una contraseña común (`passwordpassword`) y las secuencias triviales
    (`1234567890123456`, `qwertyuiopasdfghjkl`).

El límite de 72 bytes de bcrypt (el hash de Supabase Auth) no se le muestra a nadie: una contraseña más larga se
reduce de forma determinista antes de llegar a Supabase (`turnos_supabase_proxy.para_gotrue`).

Se comprueba acá antes de llamar a Supabase para responder con un error de dominio y sin gastar un pedido; si Supabase
la rechaza igual (porque endureció la política), el cliente lanza `ContrasenaDebil`.
"""

import re
import unicodedata
from collections.abc import Iterable

from .contrasenas_comunes import COMUNES

LARGO_MINIMO_CONTRASENA = 12
LARGO_MAXIMO_CARACTERES = 128
CARACTERES_DISTINTOS_MINIMOS = 5
# Palabras del producto: "Agendemos2026!!" cumpliría cualquier regla de composición y es la primera que se prueba.
PALABRAS_DEL_PRODUCTO = ("agendemos", "turnos", "turno", "agenda", "admin")
_SIMBOLOS_A_LETRAS = str.maketrans({"@": "a", "$": "s", "€": "e"})
_NUMEROS_A_LETRAS = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t"})
_ENTRE_LETRAS = re.compile(r"(?<=[^\W\d_])[013457](?=[^\W\d_])")
_SEPARADORES = re.compile(r"[\s._\-]+")
_NO_ALFANUMERICO = re.compile(r"[\W_]+")
MIN_TRAMO_SECUENCIA = 3
_BASES_DE_SECUENCIA = (
    "0123456789" * 3,
    "qwertyuiopasdfghjklñzxcvbnm",
    "qwertzuiopasdfghjklyxcvbnm",
    "abcdefghijklmnopqrstuvwxyz",
)
_SECUENCIAS = tuple(b for base in _BASES_DE_SECUENCIA for b in (base, base[::-1]))
_COLA = re.compile(r"[\d\W_]+$")


def _sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))


def _normalizada(texto: str) -> str:
    return _SEPARADORES.sub("", unicodedata.normalize("NFKC", texto).casefold())


def _variantes(contrasena: str) -> set[str]:
    """La contraseña en las formas con que se la compara contra la lista: tal cual, sin acentos, sin símbolos y con
    las sustituciones típicas deshechas, cada una también sin la cola de números y símbolos que tenga al final
    (`password2019`, `Qwerty-8472615!`): la lista guarda la palabra base, no cada número que se le pueda pegar."""
    base = _normalizada(contrasena)
    formas = {base, _sin_acentos(base)}
    for forma in tuple(formas):
        formas.add(_NO_ALFANUMERICO.sub("", forma))
        formas.add(
            _ENTRE_LETRAS.sub(lambda m: m.group().translate(_NUMEROS_A_LETRAS), forma.translate(_SIMBOLOS_A_LETRAS))
        )
    resultado: set[str] = set()
    for forma in formas:
        resultado.add(forma)
        resultado.add(_COLA.sub("", forma))
        resultado.add(_NO_ALFANUMERICO.sub("", forma))
        resultado.add(forma.rstrip("!?.,;:*#$%&/=+-_ ").rstrip())
        resultado.add(_NO_ALFANUMERICO.sub("", forma).rstrip("!?.,;:*#$%&/=+-_ "))
    return {v for v in resultado if v}


def _es_repeticion_de_comun(forma: str) -> bool:
    """`passwordpassword`: una palabra común repetida entera (2 veces o más) no es otra contraseña."""
    largo = len(forma)
    for tramo in range(1, largo // 2 + 1):
        if largo % tramo == 0 and forma[:tramo] * (largo // tramo) == forma and forma[:tramo] in COMUNES:
            return True
    return False


def _es_secuencia_trivial(forma: str) -> bool:
    """Toda la contraseña son tramos de al menos 3 caracteres de una secuencia obvia: dígitos seguidos (también
    cíclicos y al revés), filas del teclado o el abecedario (`1234567890123456`, `qwertyuiopasdfghjkl`)."""
    solo = _NO_ALFANUMERICO.sub("", forma)
    if not solo:
        return False
    alcanzable = [False] * (len(solo) + 1)
    alcanzable[0] = True
    for i in range(len(solo)):
        if not alcanzable[i]:
            continue
        for fin in range(i + MIN_TRAMO_SECUENCIA, len(solo) + 1):
            if any(solo[i:fin] in s for s in _SECUENCIAS):
                alcanzable[fin] = True
    return alcanzable[len(solo)]


def _solo_letras(forma: str) -> str:
    return re.sub(r"[\d\W_]+", "", forma)


def _es_del_contexto(variantes: set[str], palabras: Iterable[str]) -> bool:
    """Una palabra del contexto, sola o acompañada solo de números y símbolos, no es una contraseña."""
    letras = {_solo_letras(v) for v in variantes}
    for palabra in palabras:
        p = _solo_letras(_sin_acentos(_normalizada(palabra)))
        if len(p) < 4:
            continue
        if p in letras or any(v.startswith(p) and not _solo_letras(v[len(p) :]) for v in variantes):
            return True
        # Repetida ("TurnosTurnos"): la contraseña son solo copias de la palabra.
        if any(v and not v.replace(p, "") for v in letras):
            return True
    return False


def contexto_de_email(email: str | None) -> tuple[str, ...]:
    """Las palabras de un email que no pueden ser la contraseña: la parte local entera y sus partes."""
    if not email:
        return ()
    local = email.partition("@")[0]
    return (local, *[p for p in re.split(r"[._\-+]+", local) if len(p) >= 4])


def cumple_la_politica(contrasena: str, contexto: Iterable[str] = ()) -> bool:
    """`True` si la contraseña cumple el largo, no es común ni repetitiva y no sale del contexto de la persona.

    `contexto` son palabras propias de la cuenta (la parte local del email, el nombre del negocio...)."""
    if not LARGO_MINIMO_CONTRASENA <= len(contrasena) <= LARGO_MAXIMO_CARACTERES:
        return False
    if len(set(contrasena.casefold())) < CARACTERES_DISTINTOS_MINIMOS:
        return False
    variantes = _variantes(contrasena)
    if not variantes.isdisjoint(COMUNES):
        return False
    if any(_es_repeticion_de_comun(v) or _es_secuencia_trivial(v) for v in variantes):
        return False
    palabras = (*PALABRAS_DEL_PRODUCTO, *(c for c in contexto if isinstance(c, str)))
    return not _es_del_contexto(variantes, palabras)
