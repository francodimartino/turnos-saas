"""Errores de platform_secrets. Ningún mensaje incluye valores de secrets ni detalle interno de la base."""


class ErrorSecretos(Exception):
    """Falla al leer o guardar un secret."""


class ErrorSecretosTransitorio(ErrorSecretos):
    """La base no pudo atender la lectura o escritura por un motivo pasajero (conexión cortada, base que arranca, sin
    conexiones libres, tiempo agotado, deadlock): reintentar más tarde puede funcionar. No dice nada sobre si la
    integración existe."""


class AccesoSecretoDenegado(ErrorSecretos):
    """El rol o el tenant de la conexión no puede hacer esa operación (o la integración no existe).

    Inexistente y de otro tenant son indistinguibles a propósito: no revela qué ids existen.
    """
