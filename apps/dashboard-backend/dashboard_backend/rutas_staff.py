"""Staff del local y sus permisos (ARCHITECTURE.md §2.4, §2.9, §3.2).

  GET  /staff                          manage_staff     lista del tenant con `nombre`, `email` y `permission_key`
  POST /staff/invitaciones             owner vivo       invita por email (y nombre completo) con un set de permisos
  PUT  /staff/{id}/permisos            owner vivo       reemplaza el set de permisos de otro (o propio)
  PUT  /staff/{id}/owner               owner vivo       da o quita `is_owner`
  POST /staff/{id}/desactivar          manage_staff     `is_active = false` (si el objetivo es owner: owner vivo)
  POST /staff/{id}/reactivar           manage_staff     `is_active = true`  (si el objetivo es owner: owner vivo)

Escalación de privilegios: `manage_staff` NO alcanza para dar permisos ni `is_owner` (un empleado con ese permiso
podría auto-promoverse); el chequeo es de owner vivo, en la misma transacción que la escritura. Tampoco alcanza para
desactivar o reactivar a un owner. Un staff desactivado pierde el acceso en su próximo request (el estado se lee en
vivo) y la baja nunca borra la fila: `dashboard_service` no tiene DELETE sobre `tenant_users` (§3.2).

El último owner activo lo protege un trigger de la base; acá solo se traduce su rechazo a 409 `ultimo_owner`.
Si el cambio dejaría al local sin destinatario de avisos por email, la base lo rechaza y acá es 409
`sin_destinatario_de_avisos`.

Identidad: nombre y email se ven siempre (decisión de producto). La respuesta nunca trae el `auth_user_id`.

Invitaciones: quien pide tiene que ser owner vivo (403 `no_es_owner`, que no gasta cupo) y recién después se cuenta el
pedido contra tres topes en memoria: 10 por persona y hora, 20 por negocio y hora y 100 por negocio y día (`staff`);
agotado alguno, 429 `demasiadas_invitaciones` con `Retry-After`, sin llamar a la Auth Admin API. Cada negocio ignora a
los demás: un email con una cuenta confirmada en otro negocio, o con una invitación pendiente en otro, recibe la misma
respuesta que uno nuevo (201 `creado: true`, con un id que no corresponde a nadie); a quien tiene la cuenta confirmada
se le avisa por email después de responder. Esta respuesta neutra es transitoria, hasta que una misma persona pueda ser
staff de varios negocios. Un email del propio equipo con la cuenta confirmada (activo o desactivado) es 409
`ya_es_parte_del_equipo`. Reinvitar a quien ya estaba invitado en este negocio es 200 `creado: false`. Un rechazo
definitivo de la API que no es "cuenta existente" es 502 `invitacion_rechazada`; una falla transitoria, 503
`invitacion_no_enviada`.

Este módulo solo traduce HTTP: las reglas, el SQL y la auditoría están en `staff`, que no conoce FastAPI. Cada
endpoint usa una única transacción (la dependencia `transaccion*`) para la sesión viva, el permiso y la escritura.
La excepción es la invitación, que no retiene una conexión mientras espera a la Auth Admin API (ver `staff`).
El cliente de Auth Admin lo entrega `Depends(cliente_admin)` desde `app.state.cliente_admin`.
"""

import logging
import math
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from platform_auth import (
    ClienteAuthAdmin,
    EmailInvalido,
    ErrorAuth,
    ErrorInvitacion,
    NoEsOwner,
    NombreInvalido,
    Permiso,
    PermisoDesconocido,
    SesionDashboard,
    StaffYaExiste,
)
from turnos_http import error_http, http_desde_error_auth, no_encontrado

from dashboard_backend import eventos, staff
from dashboard_backend.dependencias import (
    Transaccion,
    con_transaccion,
    identidad_actual,
    pool_actual,
    sesion_actual,
    transaccion_con_permiso,
    transaccion_solo_owner,
)
from dashboard_backend.esquemas_staff import Invitacion, OwnerCuerpo, PermisosCuerpo
from dashboard_backend.respuestas_staff import (
    EstadoStaffOut,
    InvitacionOut,
    ListaStaffOut,
    PermisosStaffOut,
)
from dashboard_backend.staff import (
    ErrorPermisoDesconocido,
    ErrorSinDestinatarioDeAvisos,
    ErrorStaffInactivo,
    ErrorStaffInexistente,
    ErrorUltimoOwner,
)

_log = logging.getLogger("dashboard_backend.staff")

router = APIRouter(tags=["staff"])

# Con nombre para poder reemplazarlas en `app.dependency_overrides`.
tx_gestiona_personal = transaccion_con_permiso(Permiso.GESTIONAR_PERSONAL)
tx_solo_owner = transaccion_solo_owner

_MENSAJE_ULTIMO_OWNER = (
    "No se puede desactivar ni quitar el rol de owner al último owner activo del local. "
    "Antes hacé owner a otra persona de tu equipo."
)
_MENSAJE_SIN_DESTINATARIO = (
    "Con este cambio el local se quedaría sin nadie que reciba los avisos por email. "
    "Antes elegí a otra persona para recibirlos."
)


def cliente_admin(request: Request, _identidad: Annotated[Any, Depends(identidad_actual)]) -> ClienteAuthAdmin:
    """Auth Admin API de la app (`app.state.cliente_admin`); 503 si la app no tiene cliente configurado."""
    cliente: ClienteAuthAdmin | None = request.app.state.cliente_admin
    if cliente is None:
        _log.error("invitaciones_sin_configurar")
        raise error_http(
            503, "invitaciones_no_configuradas", "No se pueden enviar invitaciones por ahora. Avisá a soporte."
        )
    return cliente


GestionaPersonal = Annotated[Transaccion, con_transaccion(tx_gestiona_personal)]
SoloOwner = Annotated[Transaccion, con_transaccion(tx_solo_owner)]
Sesion = Annotated[SesionDashboard, Depends(sesion_actual)]
ClienteAdmin = Annotated[ClienteAuthAdmin, Depends(cliente_admin)]
Pool = Annotated[Any, Depends(pool_actual)]


@router.get("/staff", response_model=ListaStaffOut)
async def listar(tx: GestionaPersonal) -> Any:
    return await staff.listar_staff(tx.conn, tx.sesion)


def _invitacion_neutra() -> JSONResponse:
    """La respuesta de una invitación a un email nuevo, con un id que no corresponde a nadie. Es la misma para un email
    que ya tiene cuenta (de otro negocio o pendiente en otro): cada negocio ignora a los demás."""
    return JSONResponse(status_code=201, content={"tenant_user_id": str(uuid.uuid4()), "creado": True})


@router.post("/staff/invitaciones", response_model=InvitacionOut)
async def invitar(
    datos: Invitacion,
    request: Request,
    tareas: BackgroundTasks,
    sesion: Sesion,
    cliente: ClienteAdmin,
    pool: Pool,
) -> Any:
    # Primero quién pide: un staff sin privilegios no gasta el cupo del negocio (el owner recibiría un 429 ajeno).
    if not sesion.is_owner:
        raise http_desde_error_auth(NoEsOwner())
    try:
        request.app.state.limites_invitacion.consumir(sesion)
    except staff.ErrorTopeInvitaciones as e:
        _log.warning("invitaciones_tope_excedido")
        exc = error_http(
            429, "demasiadas_invitaciones", "Enviaste demasiadas invitaciones. Esperá un rato antes de volver a probar."
        )
        exc.headers = {"Retry-After": str(max(1, math.ceil(e.espera_seg)))}
        raise exc from None
    try:
        r = await staff.invitar(
            datos.email, datos.permission_keys, datos.nombre, sesion=sesion, pool=pool, cliente=cliente
        )
    except StaffYaExiste:
        # La cuenta tiene una invitación pendiente en otro negocio: para este owner, una invitación más.
        return _invitacion_neutra()
    except ErrorAuth as e:
        raise http_desde_error_auth(e) from None
    except EmailInvalido:
        raise error_http(422, "email_invalido", "El email no tiene un formato válido.") from None
    except NombreInvalido as e:
        # el mensaje de `NombreInvalido` nunca repite el valor
        raise error_http(422, "nombre_invalido", f"Nombre inválido: {e}.") from None
    except PermisoDesconocido:
        raise error_http(422, "permiso_desconocido", "Alguno de los permisos indicados no existe.") from None
    except ErrorInvitacion as e:
        if e.cuenta_existente:
            # Alguien del propio equipo: el owner ya lo conoce, se le dice que ya es parte (o que lo reactive).
            if await staff.es_miembro_del_equipo(pool, sesion, datos.email):
                raise error_http(
                    409,
                    "ya_es_parte_del_equipo",
                    "Esa persona ya es parte de tu equipo. Si está desactivada, reactivala desde la lista.",
                ) from None
            # Si no, misma respuesta que un email nuevo; a la persona se le avisa (una cuenta, un negocio).
            # Después de responder: el tiempo de la respuesta no debe delatar que el email ya tiene cuenta.
            tareas.add_task(
                staff.avisar_cuenta_existente, request.app.state.cliente_email, datos.email, sesion.tenant_id
            )
            response = _invitacion_neutra()
            response.background = tareas
            return response
        _log.warning("invitacion_fallida", extra={"reintentable": e.reintentable})
        eventos.fallo_integracion(
            sesion.tenant_id, "auth_admin", "invitacion_no_enviada" if e.reintentable else "invitacion_rechazada"
        )
        if e.reintentable:
            raise error_http(
                503,
                "invitacion_no_enviada",
                "No pudimos enviar la invitación. Probá de nuevo en un rato.",
                reintentable=True,
            ) from None
        raise error_http(
            502, "invitacion_rechazada", "No pudimos enviar la invitación a ese email.", reintentable=False
        ) from None
    eventos.cambio_permisos(
        sesion, r.tenant_user_id, eventos.MOTIVO_INVITACION if r.creado else eventos.MOTIVO_REINVITACION
    )
    return JSONResponse(
        status_code=201 if r.creado else 200,
        content={"tenant_user_id": str(r.tenant_user_id), "creado": r.creado},
    )


def _evento_del_cambio(tx: Transaccion, staff_id: uuid.UUID) -> Any:
    """El gancho de `staff`: deja el evento para cuando la transacción se confirme."""

    def al_cambiar(motivo: str) -> None:
        sesion = tx.sesion
        if motivo == eventos.MOTIVO_DESACTIVADO:
            tx.tras_confirmar(lambda: eventos.baja_staff(sesion, staff_id))
        else:
            tx.tras_confirmar(lambda: eventos.cambio_permisos(sesion, staff_id, motivo))

    return al_cambiar


@router.put("/staff/{staff_id}/permisos", response_model=PermisosStaffOut)
async def cambiar_permisos(staff_id: uuid.UUID, datos: PermisosCuerpo, tx: SoloOwner) -> Any:
    try:
        return await staff.cambiar_permisos(
            tx.conn, tx.sesion, staff_id, datos.permission_keys, _evento_del_cambio(tx, staff_id)
        )
    except ErrorStaffInexistente:
        raise no_encontrado("La persona del equipo") from None
    except ErrorPermisoDesconocido as e:
        raise error_http(422, "permiso_desconocido", f"Permisos inexistentes: {', '.join(e.claves)}.") from None
    except ErrorSinDestinatarioDeAvisos:
        raise error_http(409, "sin_destinatario_de_avisos", _MENSAJE_SIN_DESTINATARIO) from None


@router.put("/staff/{staff_id}/owner", response_model=EstadoStaffOut)
async def cambiar_owner(staff_id: uuid.UUID, datos: OwnerCuerpo, tx: SoloOwner) -> Any:
    try:
        return await staff.cambiar_owner(tx.conn, tx.sesion, staff_id, datos.is_owner, _evento_del_cambio(tx, staff_id))
    except ErrorStaffInexistente:
        raise no_encontrado("La persona del equipo") from None
    except ErrorStaffInactivo:
        raise error_http(409, "staff_inactivo", "Primero reactivá a esa persona para hacerla owner.") from None
    except ErrorUltimoOwner:
        raise error_http(409, "ultimo_owner", _MENSAJE_ULTIMO_OWNER) from None
    except ErrorSinDestinatarioDeAvisos:
        raise error_http(409, "sin_destinatario_de_avisos", _MENSAJE_SIN_DESTINATARIO) from None


async def _cambiar_activo(tx: Transaccion, staff_id: uuid.UUID, activo: bool) -> Any:
    try:
        return await staff.cambiar_activo(tx.conn, tx.sesion, staff_id, activo, _evento_del_cambio(tx, staff_id))
    except ErrorStaffInexistente:
        raise no_encontrado("La persona del equipo") from None
    except ErrorAuth as e:
        raise http_desde_error_auth(e) from None
    except ErrorUltimoOwner:
        raise error_http(409, "ultimo_owner", _MENSAJE_ULTIMO_OWNER) from None
    except ErrorSinDestinatarioDeAvisos:
        raise error_http(409, "sin_destinatario_de_avisos", _MENSAJE_SIN_DESTINATARIO) from None


@router.post("/staff/{staff_id}/desactivar", response_model=EstadoStaffOut)
async def desactivar(staff_id: uuid.UUID, tx: GestionaPersonal) -> Any:
    return await _cambiar_activo(tx, staff_id, False)


@router.post("/staff/{staff_id}/reactivar", response_model=EstadoStaffOut)
async def reactivar(staff_id: uuid.UUID, tx: GestionaPersonal) -> Any:
    return await _cambiar_activo(tx, staff_id, True)
