"""Política de contraseñas del panel, la misma que aplica Supabase Auth (`minimum_password_length` y
`password_requirements` de su configuración): al menos 12 caracteres, con minúsculas, mayúsculas, dígitos y símbolos.

Se comprueba acá antes de llamar a Supabase para responder con un error de dominio y sin gastar un pedido; si Supabase
la rechaza igual (porque endureció la política), el cliente lanza `ContrasenaDebil`.
"""

LARGO_MINIMO_CONTRASENA = 12
LARGO_MAXIMO_BYTES = 72  # el límite de bcrypt que usa Supabase Auth: más largo se corta en silencio


def cumple_la_politica(contrasena: str) -> bool:
    """`True` si la contraseña cumple el largo y las cuatro clases de caracteres."""
    if len(contrasena) < LARGO_MINIMO_CONTRASENA or len(contrasena.encode()) > LARGO_MAXIMO_BYTES:
        return False
    return (
        any(c.islower() for c in contrasena)
        and any(c.isupper() for c in contrasena)
        and any(c.isdigit() for c in contrasena)
        and any(not c.isalnum() for c in contrasena)
    )
