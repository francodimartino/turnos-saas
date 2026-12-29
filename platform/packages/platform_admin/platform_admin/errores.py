"""Errores de dominio de platform_admin.

El admin-backend los traduce a 4xx (404/409/422); un error que no sea de esta jerarquía es un fallo real (500).
Los mensajes no incluyen emails ni credenciales.
"""

from typing import Any

# Los errores de la Auth Admin API los define su único cliente; acá se reexportan para el resto de platform_admin.
from platform_auth.auth_admin import ErrorEliminacionCuenta as ErrorEliminacionCuenta
from platform_auth.auth_admin import ErrorFactoresMfa as ErrorFactoresMfa
from platform_auth.auth_admin import ErrorInvitacion as ErrorInvitacion


class ErrorDominioAdmin(Exception):
    """Base de los errores de dominio de platform_admin."""


class DatosTenantInvalidos(ErrorDominioAdmin, ValueError):
    """Los datos de alta (tenant_data o email) no son válidos. No se tocó la base ni la Auth Admin API."""


class SlugEnUso(ErrorDominioAdmin):
    """Ya existe un tenant con ese slug."""


class SlugInvalido(DatosTenantInvalidos):
    """El slug nuevo no cumple el formato (minúsculas, números y guiones) o el largo (3 a 40 caracteres)."""


class SlugReservado(DatosTenantInvalidos):
    """El slug nuevo es un nombre reservado de la plataforma (`slugs_reservados`)."""


class SlugSinCambio(ErrorDominioAdmin):
    """El slug nuevo ya es el vigente del tenant: no hay nada que cambiar."""


class CambioSlugConcurrente(ErrorDominioAdmin):
    """Otro cambio de slug en curso chocó con este (bloqueo mutuo o conflicto de serialización). Se puede reintentar."""


class OwnerNoDisponible(ErrorDominioAdmin):
    """El email del owner ya tiene cuenta vinculada o invitación pendiente en un negocio.

    El mensaje es neutro: no dice en qué negocio ni distingue los dos casos. El alta se revierte entera.
    """

    def __init__(self) -> None:
        super().__init__("No se pudo dar de alta al owner con ese email")


class TenantNoEncontrado(ErrorDominioAdmin):
    """El tenant no existe (o no tiene owner, para la invitación)."""


class TransicionInvalida(ErrorDominioAdmin):
    """La acción no es válida para el estado actual del tenant (ARCHITECTURE.md §2.2)."""

    def __init__(self, accion: str, desde: str | None):
        self.accion = accion
        self.desde = desde
        super().__init__(f"No se puede {accion} un tenant en estado {desde!r}")


class PurgaEnCurso(TransicionInvalida):
    """El tenant está en `purging`: la purga ya empezó y no se puede reactivar, suspender ni dar de baja."""

    def __init__(self, accion: str):
        super().__init__(accion, "purging")

    def __str__(self) -> str:
        return f"No se puede {self.accion} el tenant: la purga ya está en curso"


class LimpiezaNoPendiente(ErrorDominioAdmin):
    """La limpieza de Calendar no existe para ese tenant y evento, o ya está resuelta o descartada."""


class BotYaConectado(ErrorDominioAdmin):
    """El bot de Telegram (por su id numérico) ya está conectado a otro negocio. No identifica a cuál."""


class InvitacionNoPendiente(ErrorDominioAdmin):
    """El owner ya tiene cuenta vinculada: no hay invitación que reenviar."""


class DatosInvalidos(ErrorDominioAdmin, ValueError):
    """Parámetros inválidos de una operación del panel (filtros, facturación, config de integración).

    No se tocó la base. El mensaje nombra el campo o la clave, nunca el valor.
    """


class SettingInvalido(ErrorDominioAdmin, ValueError):
    """La clave de `platform_settings` no se puede editar o el valor no es válido para esa clave."""


class ReduccionSinConfirmar(ErrorDominioAdmin):
    """Se intentó bajar un setting sensible (p. ej. el período de gracia) sin la confirmación explícita."""

    def __init__(self, clave: str, desde: Any, hasta: Any):
        self.clave = clave
        self.desde = desde
        self.hasta = hasta
        super().__init__(
            f"{clave}: bajar el valor de {desde} a {hasta} acorta el plazo para recuperar un negocio dado de baja; "
            "reenviá con confirmar_reduccion=true para confirmarlo"
        )


class IntegracionNoSoportada(ErrorDominioAdmin, ValueError):
    """El tipo de integración no se carga desde el panel (por-profesional o fuera del piloto)."""


class MotivoInvalido(DatosInvalidos):
    """El motivo del reset de TOTP falta, está vacío o es demasiado largo. No se tocó nada."""


class UsuarioNoEsOwner(ErrorDominioAdmin):
    """El usuario indicado no es el owner de ese negocio (o no pertenece a él). No distingue ambos casos."""


class OwnerSinCuenta(ErrorDominioAdmin):
    """El owner todavía no vinculó su cuenta (invitación pendiente) o ya no la tiene: no hay factor que borrar."""


class FactoresNoDisponibles(ErrorDominioAdmin):
    """La Auth Admin API falló al leer o borrar los factores. Se puede reintentar: el reset es idempotente.

    Si ya había borrado alguno, `factores_borrados` lo dice y `auth_user_id` es la cuenta afectada (para avisarle)."""

    auth_user_id: Any = None
    factores_borrados: int = 0


class SesionesNoCerradas(ErrorDominioAdmin):
    """La base falló al cerrar las sesiones del owner antes de borrar nada: el factor sigue ahí; se puede reintentar."""


class SesionesNoCerradasTrasBorrar(SesionesNoCerradas):
    """El factor ya se borró pero falló el cierre final de sesiones: el reset quedó a medias; reintentar lo completa.

    `auth_user_id` es la cuenta afectada y `factores_borrados` cuántos se borraron (para avisarle)."""

    auth_user_id: Any = None
    factores_borrados: int = 0
