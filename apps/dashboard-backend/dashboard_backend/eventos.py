"""Los eventos de seguridad del dashboard-backend (ARCHITECTURE.md §6.3), sin FastAPI.

Cada función emite un evento del catálogo de `turnos_observabilidad` con los datos de este servicio: el negocio, quién
actuó y qué se tocó. Nunca llevan email, teléfono, IP ni nombres. Los emite el lugar que conoce el resultado, una sola
vez por hecho y, si el cambio vive en una transacción, recién cuando esta se confirmó (`Transaccion.tras_confirmar`).

El `actor_id` es siempre el seudónimo del **id de usuario de Supabase Auth** de quien actúa (`SesionDashboard.user_id`,
el `sub` del token): el mismo que usan el login, el segundo factor y los accesos denegados de `turnos_sesion.eventos`.
Una persona del equipo (objetivo de un cambio) se nombra por su id de `tenant_users`, que va como recurso. La única
excepción es el `login_fallido` por credenciales incorrectas, que todavía no tiene usuario
(ver `turnos_sesion.eventos`).

  login_ok / login_fallido / mfa_fallido   las rutas `/auth/*` (`turnos_sesion.rutas_auth`) y la aceptación de una
                                           invitación (recurso `invitacion`)
  acceso_denegado            el 401, el 403 y el 404 con código de error propio (un recurso de otro negocio no se
                             distingue de uno que no existe); los emite el manejador de errores de `app.py`
  cambio_permisos            los permisos o el rol de owner de una persona del equipo, su reactivación y su invitación
  baja_staff                 la desactivación de una persona del equipo
  cambio_credenciales        la contraseña o el email de acceso de quien actúa: el cambio hecho y cada rechazo
                             (contraseña actual incorrecta, límite de intentos, contraseña débil o igual a la actual,
                             sesiones que no se pudieron cerrar); el motivo dice cuál, nunca la contraseña ni el email
  borrado_datos              la anonimización de un cliente
  lectura_cliente            quien abre la ficha de un cliente o el detalle de uno de sus turnos, y cada ficha que
                             entrega una página del listado de clientes, la lista de espera o un borrador de mensaje
                             (alimenta la alerta de lectura masiva)
  fallo_integracion          Supabase Auth, la Auth Admin API, Google Calendar, el almacenamiento del logo, el email
                             (invitaciones, cambio de email y confirmaciones), Turnstile y la base: lo que no respondió

`acceso_admin_negocio` y `ejecucion_job` no ocurren en este servicio.
"""

import uuid
from collections.abc import Iterable
from typing import Any

from turnos_observabilidad import (
    ActorEvento,
    Resultado,
    TipoEvento,
    TipoIdentidad,
    emitir_evento_seguridad,
)

RECURSO_STAFF = "staff"
RECURSO_CLIENTE = "cliente"

MOTIVO_PERMISOS = "permisos_cambiados"
MOTIVO_OWNER_OTORGADO = "owner_otorgado"
MOTIVO_OWNER_REVOCADO = "owner_revocado"
MOTIVO_REACTIVADO = "staff_reactivado"
MOTIVO_INVITACION = "invitacion"
MOTIVO_REINVITACION = "reinvitacion"
MOTIVO_DESACTIVADO = "staff_desactivado"

RECURSO_CUENTA = "cuenta"
MOTIVO_CONTRASENA_CAMBIADA = "contrasena_cambiada"
MOTIVO_CONTRASENA_RECUPERADA = "contrasena_recuperada"
MOTIVO_CONTRASENA_INCORRECTA = "contrasena_actual_incorrecta"
MOTIVO_LIMITE_INTENTOS = "limite_intentos"
MOTIVO_CONTRASENA_DEBIL = "contrasena_debil"
MOTIVO_CONTRASENA_IGUAL = "contrasena_igual_a_la_actual"
MOTIVO_SESIONES_NO_CERRADAS = "sesiones_no_cerradas"
MOTIVO_EMAIL_CAMBIADO = "email_cambiado"
MOTIVO_EMAIL_INVALIDO = "email_invalido"
MOTIVO_EMAIL_IGUAL = "email_igual_al_actual"
MOTIVO_EMAIL_EN_USO = "email_en_uso"
MOTIVO_LIMITE_SOLICITUDES_EMAIL = "limite_solicitudes_email"
MOTIVO_SOLICITUD_EMAIL_INVALIDA = "solicitud_email_invalida"
MOTIVO_SOLICITUD_EMAIL_VENCIDA = "solicitud_email_vencida"
MOTIVO_SOLICITUD_EMAIL_USADA = "solicitud_email_usada"


def cambio_permisos(sesion: Any, staff_id: uuid.UUID, motivo: str) -> None:
    emitir_evento_seguridad(
        TipoEvento.CAMBIO_PERMISOS,
        resultado=Resultado.OK,
        recurso=RECURSO_STAFF,
        recurso_id=staff_id,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, sesion.user_id),
        tenant_id=sesion.tenant_id,
        motivo=motivo,
    )


def cambio_credenciales(sesion: Any, motivo: str, *, ok: bool = False, ip: str | None = None) -> None:
    """El cambio de contraseña (o de email) de quien actúa: `ok` si se hizo, fallido si se rechazó por `motivo`.

    `sesion` puede ser una sesión del panel o la identidad de la cuenta (recuperación): esta no tiene negocio."""
    emitir_evento_seguridad(
        TipoEvento.CAMBIO_CREDENCIALES,
        resultado=Resultado.OK if ok else Resultado.FALLIDO,
        recurso=RECURSO_CUENTA,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, sesion.user_id),
        tenant_id=getattr(sesion, "tenant_id", None),
        ip=ip,
        motivo=motivo,
    )


def baja_staff(sesion: Any, staff_id: uuid.UUID) -> None:
    emitir_evento_seguridad(
        TipoEvento.BAJA_STAFF,
        resultado=Resultado.OK,
        recurso=RECURSO_STAFF,
        recurso_id=staff_id,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, sesion.user_id),
        tenant_id=sesion.tenant_id,
        motivo=MOTIVO_DESACTIVADO,
    )


def lectura_cliente(sesion: Any, cliente_id: uuid.UUID | str) -> None:
    emitir_evento_seguridad(
        TipoEvento.LECTURA_CLIENTE,
        resultado=Resultado.OK,
        recurso=RECURSO_CLIENTE,
        recurso_id=cliente_id,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, sesion.user_id),
        tenant_id=sesion.tenant_id,
    )


def lectura_clientes(sesion: Any, cliente_ids: Iterable[Any]) -> None:
    """Una `lectura_cliente` por cada ficha entregada en una página del listado (las repetidas no suman dos veces)."""
    for cliente_id in dict.fromkeys(str(i) for i in cliente_ids):
        lectura_cliente(sesion, cliente_id)


def borrado_datos(sesion: Any, cliente_id: uuid.UUID) -> None:
    emitir_evento_seguridad(
        TipoEvento.BORRADO_DATOS,
        resultado=Resultado.OK,
        recurso=RECURSO_CLIENTE,
        recurso_id=cliente_id,
        actor=ActorEvento(TipoIdentidad.USUARIO_AUTH, sesion.user_id),
        tenant_id=sesion.tenant_id,
        motivo="anonimizacion",
    )


def fallo_integracion(tenant_id: Any, integracion: str, motivo: str) -> None:
    """`integracion`: `base_de_datos`, `supabase_auth`, `auth_admin`, `google_calendar`, `almacenamiento`..."""
    emitir_evento_seguridad(
        TipoEvento.FALLO_INTEGRACION,
        resultado=Resultado.FALLIDO,
        recurso=integracion,
        tenant_id=tenant_id,
        motivo=motivo,
    )
