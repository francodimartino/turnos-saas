"""Errores de autenticación/autorización. Cada uno lleva el status HTTP que le corresponde.

Los mensajes son genéricos a propósito: no revelan por qué falló un token ni qué estado tiene el
tenant más allá de lo necesario para que el cliente sepa qué hacer.
"""


class ErrorAuth(Exception):
    status_code: int = 500
    codigo: str = "error_auth"
    mensaje: str = "Error de autenticación"

    def __init__(self, mensaje: str | None = None):
        super().__init__(mensaje or self.mensaje)
        if mensaje is not None:
            self.mensaje = mensaje


class NoAutenticado(ErrorAuth):
    """401: token ausente, malformado, expirado, de otra audiencia/emisor o sin identidad utilizable."""

    status_code = 401
    codigo = "no_autenticado"
    mensaje = "Sesión inválida o expirada"


class ClavesNoDisponibles(ErrorAuth):
    """503: todavía no se pudo descargar el JWKS (arranque con el proveedor caído); no es culpa del token."""

    status_code = 503
    codigo = "auth_no_disponible"
    mensaje = "Autenticación no disponible por el momento"


class Prohibido(ErrorAuth):
    """403: la identidad es válida pero no puede usar este endpoint."""

    status_code = 403
    codigo = "prohibido"
    mensaje = "Acceso denegado"


class MFARequerida(Prohibido):
    codigo = "mfa_requerida"
    mensaje = "Se requiere verificación en dos pasos (MFA)"


class NegocioNoDisponible(Prohibido):
    """403: el negocio pedido no se puede usar. Es la misma respuesta si no existe, si la cuenta no pertenece a él,
    si la pertenencia está desactivada o sin aceptar, o si el negocio no está activo: no revela cuál es el caso."""

    codigo = "negocio_no_disponible"
    mensaje = "No tenés acceso a ese negocio"


class NegocioNoElegido(ErrorAuth):
    """409: la cuenta pertenece a varios negocios y el pedido no dijo con cuál opera."""

    status_code = 409
    codigo = "negocio_no_elegido"
    mensaje = "Elegí con qué negocio querés trabajar"


class NegocioInvalido(ErrorAuth):
    """422: el header `X-Negocio-Id` no es un UUID."""

    status_code = 422
    codigo = "negocio_invalido"
    mensaje = "El negocio indicado no es válido"


class StaffInactivo(Prohibido):
    codigo = "staff_inactivo"
    mensaje = "El usuario no tiene acceso a este negocio"


class NoEsPlatformAdmin(Prohibido):
    codigo = "no_es_platform_admin"
    mensaje = "Se requiere ser administrador de la plataforma"


class PermisoDenegado(Prohibido):
    """403: el staff está activo pero no tiene el `permission_key` que pide el endpoint (§2.4)."""

    codigo = "permiso_denegado"
    mensaje = "No tenés permiso para esta acción"


class NoEsOwner(Prohibido):
    """403: la acción es solo de un owner (escalación de privilegios, §2.9) y en la base no lo es."""

    codigo = "no_es_owner"
    mensaje = "Esta acción es solo para el owner del negocio"


class ConfigJWTInvalida(ValueError):
    """La configuración de verificación de JWT es inconsistente o insegura (falla al arrancar, no por request)."""
