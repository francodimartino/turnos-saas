"""Staff del local y sus permisos (ARCHITECTURE.md §2.4, §2.9, §3.2).

  GET  /staff                          manage_staff     lista del tenant con `nombre`, `email` y `permission_key`
  POST /staff/invitaciones             owner vivo       invita por email (y nombre completo) con un set de permisos
  PUT  /staff/{id}/permisos            owner vivo       reemplaza el set de permisos de otro (o propio)
  PUT  /staff/{id}/owner               owner vivo       da o quita `is_owner`
  POST /staff/{id}/desactivar          manage_staff     `is_active = false` (si el objetivo es owner: owner vivo)
  POST /staff/{id}/reactivar           manage_staff     `is_active = true`  (si el objetivo es owner: owner vivo);
                                                        queda como invitación pendiente hasta que la persona acepte

Escalación de privilegios: `manage_staff` NO alcanza para dar permisos ni `is_owner` (un empleado con ese permiso
podría auto-promoverse); el chequeo es de owner vivo, en la misma transacción que la escritura. Tampoco alcanza para
desactivar o reactivar a un owner. Un staff desactivado pierde el acceso en su próximo request (el estado se lee en
vivo) y la baja nunca borra la fila: `dashboard_service` no tiene DELETE sobre `tenant_users` (§3.2).

Reactivar no devuelve el acceso: la base deja la pertenencia sin aceptar y, después de confirmar, se avisa a la persona
como en una invitación nueva. Cada reactivación consume los topes de invitaciones (429 `demasiadas_invitaciones`, sin
cambiar nada); volver a enviarla es invitar de nuevo ese email (owner).

Escalada con TOTP reciente (§3.6): invitar, cambiar permisos, dar o quitar `is_owner` y desactivar a un owner exigen
un código TOTP verificado hace poco (403 `reautenticacion_requerida`), además de `aal2`: un panel abierto en una PC
compartida no alcanza para escalar. Invitar, permisos y owners lo deciden con la dependencia `totp_reciente`, solo con
los claims y antes de tocar la base; desactivar a un owner lo decide dentro de su transacción, cuando ve que el
objetivo es owner, y al fallar la deshace.

El último owner activo lo protege un trigger de la base; acá solo se traduce su rechazo a 409 `ultimo_owner`.
Si el cambio dejaría al local sin destinatario de avisos por email, la base lo rechaza y acá es 409
`sin_destinatario_de_avisos`.

Identidad: nombre y email se ven siempre (decisión de producto). La respuesta nunca trae el `auth_user_id`.

Invitaciones: quien pide tiene que ser owner vivo (403 `no_es_owner`, que no gasta cupo) y recién después se cuenta
el pedido contra tres topes en memoria: 10 por persona y hora, 20 por negocio y hora y 100 por negocio y día
(`staff`); agotado alguno, 429 `demasiadas_invitaciones` con `Retry-After`, sin llamar a la Auth Admin API. Toda
persona invitada queda como invitación pendiente, tenga o no cuenta el email, y nada de lo que ve quien invita
distingue los dos casos: un email sin cuenta (o con una que nunca confirmó) recibe la invitación de Supabase, y al
confirmar queda aceptado solo si es lo único que tiene la cuenta (si no, la acepta con su sesión); uno
con cuenta confirmada recibe, después de la respuesta, un email con el nombre de este negocio y el enlace para
aceptar. La respuesta es la misma en los dos casos (201 `creado: true`) y tarda al menos
`staff.DURACION_MINIMA_INVITACION_SEG`; nada de ella habla de otros negocios. Reinvitar a quien está pendiente es
200 `creado: false`, y también a quien aceptó sin haber confirmado su cuenta. Un email que el equipo muestra en una
fila desactivada, o de quien aceptó con la cuenta confirmada, es 409 `staff_ya_en_este_negocio`. Un email que el
negocio no conoce, de alguien que ya tiene una fila con otro, crea una invitación sin cuenta: responde y se lista
igual, y la acepta la cuenta de ese email (la anterior queda como invitación al email que ya se veía), salvo que tenga
en el negocio una fila de owner: vuelve por esa. Un rechazo
definitivo de la API es 502
`invitacion_rechazada`; una falla transitoria, 503 `invitacion_no_enviada`.

Este módulo solo traduce HTTP: las reglas (incluidos el chequeo de owner y los topes de la
invitación), el SQL y la auditoría están en `staff`, que no conoce FastAPI. Cada
endpoint usa una única transacción (la dependencia `transaccion*`) para la sesión viva, el permiso y la escritura.
Las excepciones son la invitación, que no retiene una conexión mientras espera a la Auth Admin API (ver `staff`), y los
cambios de permisos, de owner y la baja, que retiran el Google Calendar que la persona ya no puede tener conectado y
pueden cruzarse con otra operación sobre ese calendario. Esas tres rutas comprueban quién pide antes de validar el
cuerpo, en una transacción corta, y después abren la del cambio, que repiten entera si la base la corta
(`repetir_si_la_base_corta`); si no alcanza, 409 `conflicto_concurrente`.
El cliente de Auth Admin lo entrega `Depends(cliente_admin)` desde `app.state.cliente_admin`.
"""

import json
import logging
import math
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from platform_auth import (
    ClienteAuthAdmin,
    EmailInvalido,
    ErrorAuth,
    ErrorInvitacion,
    IdentidadDashboard,
    NombreInvalido,
    Permiso,
    PermisoDesconocido,
    SesionDashboard,
    verificar_owner_vivo,
)
from platform_tenancy import tenant_tx
from turnos_http import error_http, http_desde_error_auth, no_encontrado

from dashboard_backend import eventos, idempotencia, staff
from dashboard_backend.baja_de_atencion import dejar_de_atender
from dashboard_backend.dependencias import (
    Transaccion,
    con_transaccion,
    dependencias_de,
    exigir_owner_antes,
    exigir_permiso_antes,
    identidad_actual,
    pool_actual,
    sesion_actual,
    transaccion_con_permiso,
)
from dashboard_backend.errores_db import repetir_si_la_base_corta, traducir_errores_db
from dashboard_backend.esquemas_staff import BajaStaff, Invitacion, OwnerCuerpo, PermisosCuerpo
from dashboard_backend.idempotencia_http import ClaveIdempotencia, respuesta_repetida
from dashboard_backend.reautenticacion import exigir_totp_de_la_identidad, requiere_totp, totp_reciente
from dashboard_backend.respuestas_staff import (
    EstadoStaffOut,
    InvitacionOut,
    ListaStaffOut,
    PermisosStaffOut,
)
from dashboard_backend.staff import (
    ErrorInvitacionPendiente,
    ErrorPermisoDesconocido,
    ErrorSinDestinatarioDeAvisos,
    ErrorStaffInactivo,
    ErrorStaffInexistente,
    ErrorUltimoOwner,
)

_log = logging.getLogger("dashboard_backend.staff")

router = APIRouter(tags=["staff"])

# Con nombre para poder reemplazarla en `app.dependency_overrides`.
tx_gestiona_personal = transaccion_con_permiso(Permiso.GESTIONAR_PERSONAL)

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
Identidad = Annotated[IdentidadDashboard, Depends(identidad_actual)]
Sesion = Annotated[SesionDashboard, Depends(sesion_actual)]
ClienteAdmin = Annotated[ClienteAuthAdmin, Depends(cliente_admin)]
Pool = Annotated[Any, Depends(pool_actual)]


@router.get("/staff", response_model=ListaStaffOut)
async def listar(tx: GestionaPersonal) -> Any:
    return await staff.listar_staff(tx.conn, tx.sesion)


@router.post("/staff/invitaciones", response_model=InvitacionOut, dependencies=[Depends(totp_reciente)])
async def invitar(
    datos: Invitacion,
    request: Request,
    tareas: BackgroundTasks,
    sesion: Sesion,
    cliente: ClienteAdmin,
    pool: Pool,
    clave: ClaveIdempotencia,
) -> Any:
    if clave is None:
        return await _invitar(datos, request, tareas, sesion, cliente, pool)

    async def accion() -> tuple[int, Any]:
        respuesta = await _invitar(datos, request, tareas, sesion, cliente, pool)
        return respuesta.status_code, json.loads(bytes(respuesta.body))

    try:
        resultado = await idempotencia.ejecutar_aparte(
            lambda: tenant_tx(pool, sesion.tenant_id, sesion.user_id),
            sesion,
            clave,
            idempotencia.OPERACION_INVITACION,
            datos.model_dump(mode="json", exclude_unset=True),
            accion,
            verificar=verificar_owner_vivo,
        )
    except ErrorAuth as e:
        raise http_desde_error_auth(e) from None
    if resultado.repetida is not None:
        return respuesta_repetida(resultado.repetida)
    estado, cuerpo = resultado.valor
    respuesta = JSONResponse(status_code=estado, content=cuerpo)
    respuesta.background = tareas  # el aviso de invitación pendiente sale después de responder
    return respuesta


def _demasiadas_invitaciones(error: staff.ErrorTopeInvitaciones) -> Any:
    _log.warning("invitaciones_tope_excedido")
    exc = error_http(
        429, "demasiadas_invitaciones", "Enviaste demasiadas invitaciones. Esperá un rato antes de volver a probar."
    )
    exc.headers = {"Retry-After": str(max(1, math.ceil(error.espera_seg)))}
    return exc


async def _invitar(
    datos: Invitacion,
    request: Request,
    tareas: BackgroundTasks,
    sesion: SesionDashboard,
    cliente: ClienteAuthAdmin,
    pool: Any,
) -> JSONResponse:
    try:
        r = await staff.invitar(
            datos.email,
            datos.permission_keys,
            datos.nombre,
            sesion=sesion,
            pool=pool,
            cliente=cliente,
            limites=request.app.state.limites_invitacion,
        )
    except staff.ErrorTopeInvitaciones as e:
        raise _demasiadas_invitaciones(e) from None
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
    if r.avisar_por_email:
        # Después de responder: el envío no puede afectar la respuesta ni su tiempo.
        tareas.add_task(
            staff.avisar_invitacion_pendiente,
            request.app.state.cliente_email,
            pool,
            sesion,
            datos.email,
            r.tenant_user_id,
            request.app.state.config.dashboard_origin,
        )
    respuesta = JSONResponse(
        status_code=201 if r.creado else 200,
        content={"tenant_user_id": str(r.tenant_user_id), "creado": r.creado},
    )
    respuesta.background = tareas
    return respuesta


def _evento_del_cambio(tx: Transaccion, staff_id: uuid.UUID) -> Any:
    """El gancho de `staff`: deja el evento para cuando la transacción se confirme."""

    def al_cambiar(motivo: str) -> None:
        sesion = tx.sesion
        if motivo == eventos.MOTIVO_DESACTIVADO:
            tx.tras_confirmar(lambda: eventos.baja_staff(sesion, staff_id))
        else:
            tx.tras_confirmar(lambda: eventos.cambio_permisos(sesion, staff_id, motivo))

    return al_cambiar


def _abrir_de_owner(request: Request, identidad: IdentidadDashboard) -> Callable[[], Any]:
    return lambda: dependencias_de(request).abrir_solo_owner(identidad)


@router.put(
    "/staff/{staff_id}/permisos",
    response_model=PermisosStaffOut,
    dependencies=[Depends(totp_reciente), Depends(exigir_owner_antes)],
)
async def cambiar_permisos(staff_id: uuid.UUID, datos: PermisosCuerpo, request: Request, identidad: Identidad) -> Any:
    async def cambiar(tx: Transaccion) -> Any:
        return await staff.cambiar_permisos(
            tx.conn, tx.sesion, staff_id, datos.permission_keys, _evento_del_cambio(tx, staff_id)
        )

    try:
        return await repetir_si_la_base_corta(_abrir_de_owner(request, identidad), cambiar)
    except ErrorStaffInexistente:
        raise no_encontrado("La persona del equipo") from None
    except ErrorPermisoDesconocido as e:
        raise error_http(422, "permiso_desconocido", f"Permisos inexistentes: {', '.join(e.claves)}.") from None
    except ErrorSinDestinatarioDeAvisos:
        raise error_http(409, "sin_destinatario_de_avisos", _MENSAJE_SIN_DESTINATARIO) from None


@router.put(
    "/staff/{staff_id}/owner",
    response_model=EstadoStaffOut,
    dependencies=[Depends(totp_reciente), Depends(exigir_owner_antes)],
)
async def cambiar_owner(staff_id: uuid.UUID, datos: OwnerCuerpo, request: Request, identidad: Identidad) -> Any:
    async def cambiar(tx: Transaccion) -> Any:
        return await staff.cambiar_owner(tx.conn, tx.sesion, staff_id, datos.is_owner, _evento_del_cambio(tx, staff_id))

    try:
        return await repetir_si_la_base_corta(_abrir_de_owner(request, identidad), cambiar)
    except ErrorStaffInexistente:
        raise no_encontrado("La persona del equipo") from None
    except ErrorStaffInactivo:
        raise error_http(409, "staff_inactivo", "Primero reactivá a esa persona para hacerla owner.") from None
    except ErrorInvitacionPendiente:
        raise error_http(
            409, "invitacion_pendiente", "Esa persona todavía no aceptó la invitación: no se la puede hacer owner."
        ) from None
    except ErrorUltimoOwner:
        raise error_http(409, "ultimo_owner", _MENSAJE_ULTIMO_OWNER) from None
    except ErrorSinDestinatarioDeAvisos:
        raise error_http(409, "sin_destinatario_de_avisos", _MENSAJE_SIN_DESTINATARIO) from None


async def _cambiar_activo(
    request: Request,
    tx: Transaccion,
    staff_id: uuid.UUID,
    activo: bool,
    al_reactivar: Callable[[], None] = lambda: None,
) -> Any:
    def exigir_totp() -> None:
        # Dar de baja a un owner es una escalada: pide un código reciente aunque la sesión sea `aal2` de hace horas.
        exigir_totp_de_la_identidad(request, tx.sesion.identidad, requiere=requiere_totp(tx.sesion))

    try:
        return await staff.cambiar_activo(
            tx.conn, tx.sesion, staff_id, activo, _evento_del_cambio(tx, staff_id), exigir_totp, al_reactivar
        )
    except staff.ErrorTopeInvitaciones as e:
        raise _demasiadas_invitaciones(e) from None
    except ErrorStaffInexistente:
        raise no_encontrado("La persona del equipo") from None
    except ErrorAuth as e:
        raise http_desde_error_auth(e) from None
    except ErrorUltimoOwner:
        raise error_http(409, "ultimo_owner", _MENSAJE_ULTIMO_OWNER) from None
    except ErrorSinDestinatarioDeAvisos:
        raise error_http(409, "sin_destinatario_de_avisos", _MENSAJE_SIN_DESTINATARIO) from None


@router.post(
    "/staff/{staff_id}/desactivar",
    response_model=EstadoStaffOut,
    dependencies=[Depends(exigir_permiso_antes(Permiso.GESTIONAR_PERSONAL))],
)
async def desactivar(
    staff_id: uuid.UUID, request: Request, identidad: Identidad, datos: BajaStaff | None = None
) -> Any:
    def abrir() -> Any:
        return dependencias_de(request).abrir_con_permiso(identidad, Permiso.GESTIONAR_PERSONAL)

    async def dar_de_baja(tx: Transaccion) -> Any:
        with traducir_errores_db():
            estado = await _cambiar_activo(request, tx, staff_id, False)
            if datos is not None and datos.deja_de_atender:  # misma transacción que la baja
                await dejar_de_atender(tx.conn, tx.sesion.tenant_id, staff_id)
        return estado

    return await repetir_si_la_base_corta(abrir, dar_de_baja)


@router.post("/staff/{staff_id}/reactivar", response_model=EstadoStaffOut)
async def reactivar(
    staff_id: uuid.UUID, request: Request, tareas: BackgroundTasks, tx: GestionaPersonal, pool: Pool
) -> Any:
    def al_reactivar() -> None:
        request.app.state.limites_invitacion.consumir(tx.sesion)
        # Recién con el cambio confirmado, y después de responder: el envío no afecta la respuesta ni su tiempo.
        tx.tras_confirmar(
            lambda: tareas.add_task(
                staff.invitar_de_nuevo,
                pool,
                tx.sesion,
                staff_id,
                cliente=request.app.state.cliente_admin,
                correo=request.app.state.cliente_email,
                origen_panel=request.app.state.config.dashboard_origin,
            )
        )

    return await _cambiar_activo(request, tx, staff_id, True, al_reactivar)
