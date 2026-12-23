"""Slugs que un negocio no puede tomar (ARCHITECTURE.md §2.12).

`agendemos.ar/<slug>` comparte la raíz con la landing y los servicios propios: estos nombres quedan fuera. Es el
único lugar del código con la lista; la base la repite en `public.slug_reservado` (migración de slugs) y un test
las compara. Agregar un nombre exige una migración nueva que redefina esa función.

Además de los nombres propios de la web, reserva los que sirven para hacerse pasar por un tercero de confianza (bancos,
entidades públicas, billeteras virtuales, soporte y seguridad): una página de reservas con esos nombres sería un
señuelo para el fraude.
"""

SLUGS_RESERVADOS: frozenset[str] = frozenset(
    {
        "admin",
        "admin-api",
        "afip",
        "agendemos",
        "anses",
        "api",
        "app",
        "arca",
        "argentina",
        "assets",
        "ayuda",
        "banco",
        "banco-ciudad",
        "banco-credicoop",
        "banco-galicia",
        "banco-macro",
        "banco-nacion",
        "banco-patagonia",
        "banco-provincia",
        "banco-santander",
        "bancos",
        "bbva",
        "belo",
        "blog",
        "bot",
        "brubank",
        "contacto",
        "cuenta",
        "cuenta-dni",
        "cuentadni",
        "dashboard",
        "docs",
        "galicia",
        "gobierno",
        "health",
        "hsbc",
        "icbc",
        "lemon",
        "login",
        "logout",
        "mercado-pago",
        "mercadolibre",
        "mercadopago",
        "mi-argentina",
        "miargentina",
        "modo",
        "naranja-x",
        "naranjax",
        "pago",
        "pagos",
        "pami",
        "panel",
        "personal-pay",
        "precios",
        "prex",
        "privacidad",
        "registro",
        "renaper",
        "reservas",
        "reservas-api",
        "santander",
        "seguridad",
        "soporte",
        "static",
        "status",
        "supervielle",
        "terminos",
        "uala",
        "verificacion",
        "verificar",
        "webhook",
        "webhooks",
        "www",
    }
)


def es_slug_reservado(slug: str) -> bool:
    return slug in SLUGS_RESERVADOS
