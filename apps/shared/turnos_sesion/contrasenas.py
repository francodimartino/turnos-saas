"""Política de contraseñas del panel, la misma que aplica Supabase Auth (`minimum_password_length` y
`password_requirements` de su configuración): al menos 12 caracteres, con minúsculas, mayúsculas, dígitos y símbolos,
con los mismos conjuntos ASCII de Supabase (una letra con tilde o un espacio no cuentan como ninguna clase).

Se comprueba acá antes de llamar a Supabase para responder con un error de dominio y sin gastar un pedido; si Supabase
la rechaza igual (porque endureció la política), el cliente lanza `ContrasenaDebil`.
"""

LARGO_MINIMO_CONTRASENA = 12
LARGO_MAXIMO_BYTES = 72  # el límite de bcrypt que usa Supabase Auth: más largo se corta en silencio


MINUSCULAS = frozenset("abcdefghijklmnopqrstuvwxyz")
MAYUSCULAS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
DIGITOS = frozenset("0123456789")
# Los símbolos que reconoce Supabase Auth (`password_requirements`): no cuentan el espacio ni las letras con tilde.
SIMBOLOS = frozenset("!@#$%^&*()_+-=[]{};'\\:\"|<>?,./`~")


def cumple_la_politica(contrasena: str) -> bool:
    """`True` si la contraseña cumple el largo y las cuatro clases, con los mismos conjuntos que Supabase."""
    if len(contrasena) < LARGO_MINIMO_CONTRASENA or len(contrasena.encode()) > LARGO_MAXIMO_BYTES:
        return False
    letras = set(contrasena)
    return all(letras & clase for clase in (MINUSCULAS, MAYUSCULAS, DIGITOS, SIMBOLOS))
