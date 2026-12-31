"""Los eventos de seguridad del admin-backend (ARCHITECTURE.md §6.3), sin FastAPI.

Cada función emite un evento del catálogo de `turnos_observabilidad` con los datos de este servicio. Nunca llevan email,
teléfono, IP ni nombres.

El `actor_id` es siempre el seudónimo del **id de usuario de Supabase Auth** del administrador (`SesionAdmin.user_id`,
el mismo id que `platform_admins`): el mismo que usan el login, el segundo factor y los accesos denegados de
`turnos_sesion.eventos`. La única excepción es el `login_fallido` por credenciales incorrectas, que todavía no tiene
usuario (ver `turnos_sesion.eventos`).

  login_ok / login_fallido / mfa_fallido   las rutas `/auth/*` (`turnos_sesion.rutas_auth`)
  acceso_denegado      el 401 y el 403 con código de error propio (los emite el manejador de errores de `app.py`); el
                       404 no cuenta: un administrador de la plataforma ve todos los negocios, y que no exista uno es
                       un dato inexistente, no un acceso ajeno
  acceso_admin_negocio quien administra la plataforma ve los datos de un negocio: la impersonación de solo lectura y su
                       registro de auditoría (recurso `negocio`, motivo la vista)
  cambio_credenciales  la contraseña de quien administra: el cambio hecho y cada rechazo (`rutas_cuenta`, con
                       `turnos_sesion.eventos.cambio_credenciales`)
  fallo_integracion    Supabase Auth, la Auth Admin API, Turnstile y la base: lo que no respondió

`cambio_permisos`, `baja_staff`, `borrado_datos` y `ejecucion_job` no ocurren en este servicio: el alta, la
suspensión y la baja de un negocio quedan en `audit_log`, y el borrado lo hace el job de purga.
"""

import uuid
from typing import Any

from turnos_observabilidad import (
    ActorEvento,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    emitir_evento_seguridad,
)

RECURSO_NEGOCIO = "negocio"


def acceso_admin_negocio(admin: Any, tenant_id: uuid.UUID, vista: str) -> None:
    """`vista`: qué se miró (`bookings`, `clientes`, `audit_log`...), un código corto y estable."""
    emitir_evento_seguridad(
        TipoEvento.ACCESO_ADMIN_NEGOCIO,
        resultado=Resultado.OK,
        recurso=RECURSO_NEGOCIO,
        recurso_id=tenant_id,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, admin.user_id),
        tenant_id=tenant_id,
        motivo=vista,
    )


def fallo_integracion(integracion: str, motivo: str, tenant_id: Any = None) -> None:
    """`integracion`: `base_de_datos`, `supabase_auth` o `auth_admin`."""
    emitir_evento_seguridad(
        TipoEvento.FALLO_INTEGRACION,
        resultado=Resultado.FALLIDO,
        recurso=integracion,
        tenant_id=tenant_id,
        motivo=motivo,
    )
