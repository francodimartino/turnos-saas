"""Endpoints del panel: tenants (alta, ficha, ciclo de vida, invitación), `platform_settings` y facturación manual.

Todo exige un platform admin con `aal2` (`deps.sesion`). Las acciones críticas (dar de baja, reactivar, reenviar la
invitación, que puede cambiar el email del owner, cambiar el slug, editar los settings de la plataforma y resetear el
TOTP del owner) exigen además un código TOTP verificado
hace poco (`totp_reciente`, `turnos_sesion/reautenticacion.py`): si no, 403 `reautenticacion_requerida`.
El `actor_id` de la auditoría es siempre el `user_id` del JWT verificado, nunca algo del body.
Las operaciones viven en `platform_admin` y corren con el rol Postgres
`platform_admin` (`admin_tx`); acá solo se traduce HTTP <-> dominio. Es un router de módulo (`router`, registrado con
`include_router`): la sesión, el pool y el cliente de la Auth Admin API se toman con `Depends` de `app.state`
(`dependencias`). Los errores de dominio se convierten a 404/409/422
(`errores.py`); una transición inválida es 409.

  GET  /tenants?status=                         lista
  POST /tenants                                 alta (name, slug, settings?, owner_email, owner_nombre) + invitación,
                                                o, si la cuenta del email ya está confirmada, el aviso de que se le
                                                sumó un negocio
  GET  /tenants/{id}                            ficha (con owner_nombre y owner_email)
  GET  /tenants/{id}/owners                     los owners del negocio (usuario_id, nombre, email, tiene_cuenta)
  POST /tenants/{id}/suspender                  active -> suspended
  POST /tenants/{id}/levantar-suspension        suspended -> active
  POST /tenants/{id}/dar-de-baja                active|suspended -> inactive (arranca el período de gracia)
  POST /tenants/{id}/reactivar                  inactive -> active
  POST /tenants/{id}/reenviar-invitacion        reintenta la invitación del owner (email guardado o corregido;
                                                owner_nombre opcional: la base no guarda el de una pendiente)
  POST /tenants/{id}/slug                       cambia el slug (body: slug) con `cambiar_slug_tenant`; el viejo queda
                                                redirigiendo 180 días y la base deja `audit_log` con el actor
  POST /tenants/{id}/owner/reset-totp           borra el factor TOTP del owner y cierra todas sus sesiones (body:
                                                motivo, usuario_id?); queda en `audit_log`; el owner vuelve a
                                                ingresar y a enrolar en su próximo login
  GET  /tenants/{id}/facturacion                paid_until y billing_notes
  PUT  /tenants/{id}/facturacion                edita lo que venga en el body (null borra)
  GET  /settings                                platform_settings
  PUT  /settings/{clave}                        edita una clave conocida (body: valor, confirmar_reduccion?)

Nombre y email del owner se ven siempre en la lista y la ficha de tenants (`owner_nombre`, `owner_email`; los lee
`platform_admin` con `public.get_tenant_staff_identity`: con cuenta vinculada, el email de la cuenta y el
`display_name` de la persona en ese negocio o, si falta, el nombre de la cuenta; con invitación pendiente, los guardados
con la invitación). Las respuestas de alta y reenvío no los repiten, y ninguno va a logs ni a `audit_log`.
"""

import logging
import uuid
from collections.abc import Callable
from typing import Annotated, Any

import platform_admin as pa
from fastapi import APIRouter, Depends, Request, Response
from platform_admin import ClienteAuthAdmin
from platform_auth import SesionAdmin
from pydantic import BaseModel, ConfigDict, Field
from turnos_dominio.settings_tenant import SettingInvalido, validar_ajustes_del_alta
from turnos_http import error_http
from turnos_http.fechas import Dia
from turnos_sesion import avisos

from admin_backend.dependencias import cliente_auth_admin_de, pool_admin, sesion_admin, totp_reciente
from admin_backend.esquemas_salida import (
    CambioSlugOut,
    InvitacionOut,
    OwnerOut,
    ResetTotpOut,
    SettingEditadoOut,
    SettingsPlataformaOut,
)


class AltaTenantIn(BaseModel):
    # extra="ignore": status/plan/etc. del body no llegan al dominio (el alta siempre nace 'active' y 'pilot').
    model_config = ConfigDict(extra="ignore")

    name: str = Field(max_length=200)
    slug: str = Field(max_length=100)
    # Mismas reglas que el PATCH de settings del dashboard (`turnos_dominio.settings_tenant`): `platform_admin` no puede
    # importar `apps/shared`, así que se validan en la ruta, antes de llamarlo (422 `settings_invalidos` que nombra la
    # clave, nunca el valor, sin tocar la base).
    settings: dict[str, Any] | None = None
    owner_email: str = Field(max_length=254)
    # `Any` a propósito: la validación (obligatorio, 1 a 120 caracteres) la hace `platform_admin` y responde 422
    # sin repetir el valor (la validación de pydantic lo devolvería en el error).
    owner_nombre: Any = None


class ReenviarInvitacionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    owner_email: str | None = Field(default=None, max_length=254)
    owner_nombre: Any = None


class CambioSlugIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # `Any` a propósito: formato, largo y reservados los valida `platform_admin` y responden 422 con su código propio
    # (`slug_invalido`, `slug_reservado`); con `str`, un valor de otro tipo saldría como un 422 genérico de pydantic.
    slug: Any


class ResetTotpIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # `Any` a propósito: la validación (obligatorio, no vacío, hasta 500 caracteres) la hace `platform_admin` y responde
    # 422 con su código propio (`motivo_invalido`) sin repetir el valor.
    motivo: Any = None
    # Opcional: el `tenant_users.id` del owner. Sin él, el owner del negocio; con él, debe ser ese owner.
    usuario_id: uuid.UUID | None = None


class SettingIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    valor: Any
    # Debe ser true para bajar un valor vigente (p. ej. acortar el período de gracia); sin él, 409.
    confirmar_reduccion: bool = False


class FacturacionIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    paid_until: Dia | None = None
    billing_notes: str | None = None


_log = logging.getLogger("admin_backend.panel")

router = APIRouter(tags=["panel"], dependencies=[Depends(sesion_admin)])

Admin = Annotated[SesionAdmin, Depends(sesion_admin)]
Pool = Annotated[Callable[[], Any], Depends(pool_admin)]
ClienteAuth = Annotated[ClienteAuthAdmin, Depends(cliente_auth_admin_de)]
ClienteFactores = Annotated[pa.ClienteFactoresAuth, Depends(cliente_auth_admin_de)]


@router.get("/tenants")
async def listar(admin: Admin, obtener_pool: Pool, status: str | None = None) -> list[pa.TenantAdmin]:
    return await pa.listar_tenants(obtener_pool(), actor_id=admin.user_id, status=status)


@router.post("/tenants", status_code=201, response_model=InvitacionOut)
async def alta(
    request: Request, datos: AltaTenantIn, admin: Admin, obtener_pool: Pool, cliente_auth_admin: ClienteAuth
) -> InvitacionOut:
    tenant_data: dict[str, Any] = {"name": datos.name, "slug": datos.slug}
    if datos.settings is not None:
        try:
            validar_ajustes_del_alta(datos.settings)
        except ValueError as e:
            codigo = e.codigo if isinstance(e, SettingInvalido) else "settings_invalidos"
            raise error_http(422, codigo, str(e)) from None
        tenant_data["settings"] = datos.settings
    res = await pa.create_tenant(
        obtener_pool(),
        cliente_auth_admin,
        tenant_data,
        datos.owner_email,
        owner_nombre=datos.owner_nombre,
        actor_id=admin.user_id,
    )
    return await _responder_invitacion(request, res)


@router.get("/tenants/{tenant_id}")
async def ficha(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> pa.TenantAdmin:
    return await pa.obtener_tenant(obtener_pool(), tenant_id, actor_id=admin.user_id)


@router.get("/tenants/{tenant_id}/owners", response_model=list[OwnerOut])
async def owners(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> list[OwnerOut]:
    lista = await pa.listar_owners(obtener_pool(), tenant_id, actor_id=admin.user_id)
    return [
        OwnerOut(usuario_id=str(o.usuario_id), nombre=o.nombre, email=o.email, tiene_cuenta=o.tiene_cuenta)
        for o in lista
    ]


@router.post("/tenants/{tenant_id}/suspender", status_code=204)
async def suspender(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> Response:
    await pa.suspender(obtener_pool(), tenant_id, actor_id=admin.user_id)
    return Response(status_code=204)


@router.post("/tenants/{tenant_id}/levantar-suspension", status_code=204)
async def levantar_suspension(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> Response:
    await pa.levantar_suspension(obtener_pool(), tenant_id, actor_id=admin.user_id)
    return Response(status_code=204)


@router.post("/tenants/{tenant_id}/dar-de-baja", status_code=204, dependencies=[Depends(totp_reciente)])
async def dar_de_baja(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> Response:
    await pa.dar_de_baja(obtener_pool(), tenant_id, actor_id=admin.user_id)
    return Response(status_code=204)


@router.post("/tenants/{tenant_id}/reactivar", status_code=204, dependencies=[Depends(totp_reciente)])
async def reactivar(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> Response:
    await pa.reactivar(obtener_pool(), tenant_id, actor_id=admin.user_id)
    return Response(status_code=204)


@router.post(
    "/tenants/{tenant_id}/reenviar-invitacion", response_model=InvitacionOut, dependencies=[Depends(totp_reciente)]
)
async def reenviar(
    request: Request,
    tenant_id: uuid.UUID,
    admin: Admin,
    obtener_pool: Pool,
    cliente_auth_admin: ClienteAuth,
    datos: ReenviarInvitacionIn | None = None,
) -> InvitacionOut:
    email = datos.owner_email if datos is not None else None
    nombre = datos.owner_nombre if datos is not None else None
    res = await pa.reenviar_invitacion(
        obtener_pool(), cliente_auth_admin, tenant_id, email, owner_nombre=nombre, actor_id=admin.user_id
    )
    return await _responder_invitacion(request, res)


async def _responder_invitacion(request: Request, res: pa.ResultadoAlta | pa.ResultadoInvitacion) -> InvitacionOut:
    """Con la cuenta ya confirmada, avisa que se le sumó un negocio (de mejor esfuerzo: el alta ya está hecha)."""
    if res.avisar_a is not None:
        correo = getattr(request.app.state, "cliente_email", None)
        if correo is None:
            _log.warning("aviso_sumado_a_negocio_omitido_sin_cliente_de_email")
        else:
            await avisos.enviar_aviso(correo, res.avisar_a, avisos.SUMADO_A_NEGOCIO)
    return InvitacionOut(
        tenant_id=str(res.tenant_id), estado_invitacion=res.estado, cuenta_existente=res.avisar_a is not None
    )


@router.post("/tenants/{tenant_id}/slug", response_model=CambioSlugOut, dependencies=[Depends(totp_reciente)])
async def cambiar_slug(tenant_id: uuid.UUID, datos: CambioSlugIn, admin: Admin, obtener_pool: Pool) -> CambioSlugOut:
    res = await pa.cambiar_slug(obtener_pool(), tenant_id, datos.slug, actor_id=admin.user_id)
    return CambioSlugOut(tenant_id=str(res.tenant_id), slug_anterior=res.slug_anterior, slug_nuevo=res.slug_nuevo)


@router.post(
    "/tenants/{tenant_id}/owner/reset-totp", response_model=ResetTotpOut, dependencies=[Depends(totp_reciente)]
)
async def reset_totp_owner(
    request: Request,
    tenant_id: uuid.UUID,
    admin: Admin,
    obtener_pool: Pool,
    cliente_auth_admin: ClienteFactores,
    datos: ResetTotpIn | None = None,
) -> ResetTotpOut:
    # Sin cuerpo es lo mismo que sin motivo: `motivo_invalido` (422), no un error genérico de validación.
    datos = datos or ResetTotpIn()
    try:
        res = await pa.resetear_totp_owner(
            obtener_pool(),
            cliente_auth_admin,
            tenant_id,
            datos.motivo,
            usuario_id=datos.usuario_id,
            actor_id=admin.user_id,
        )
    except Exception as e:
        # El reset falló a medias (también al registrar el resultado) pero ya se borró algún factor: el owner tiene que
        # enterarse igual.
        if getattr(e, "factores_borrados", 0) > 0:
            await _avisar_baja_de_factor(request, cliente_auth_admin, getattr(e, "auth_user_id", None))
        raise
    await _avisar_baja_de_factor(request, cliente_auth_admin, res.auth_user_id)
    return ResetTotpOut(
        tenant_id=str(res.tenant_id),
        usuario_id=str(res.usuario_id),
        factores_eliminados=res.factores_eliminados,
        sesiones_cerradas=res.sesiones_cerradas,
        otros_negocios=res.otros_negocios,
    )


async def _avisar_baja_de_factor(request: Request, cliente_auth_admin: Any, auth_user_id: uuid.UUID | None) -> None:
    """Avisa por email al owner de que se le quitó su factor. De mejor esfuerzo: el reset ya está hecho y auditado."""
    correo = getattr(request.app.state, "cliente_email", None)
    buscar = getattr(cliente_auth_admin, "email_de_usuario", None)
    if correo is None:
        _log.warning("aviso_baja_factor_omitido_sin_cliente_de_email")
        return
    if auth_user_id is None or buscar is None:
        return
    try:
        destino = await buscar(auth_user_id)
    except Exception as e:  # noqa: BLE001 - el aviso nunca debe romper un reset ya hecho
        _log.warning("aviso_baja_factor_sin_direccion", extra={"error_tipo": type(e).__name__})
        return
    if destino is None:
        _log.warning("aviso_baja_factor_omitido_sin_direccion")
        return
    await avisos.enviar_aviso(correo, destino, avisos.FACTOR_ELIMINADO)


@router.get("/tenants/{tenant_id}/facturacion")
async def leer_facturacion(tenant_id: uuid.UUID, admin: Admin, obtener_pool: Pool) -> pa.Facturacion:
    return await pa.obtener_facturacion(obtener_pool(), tenant_id, actor_id=admin.user_id)


@router.put("/tenants/{tenant_id}/facturacion")
async def editar_facturacion(
    tenant_id: uuid.UUID, datos: FacturacionIn, admin: Admin, obtener_pool: Pool
) -> pa.Facturacion:
    # Solo lo que vino en el body se modifica; `null` borra el valor.
    campos = {c: getattr(datos, c) for c in datos.model_fields_set & {"paid_until", "billing_notes"}}
    if not campos:
        raise pa.DatosInvalidos("hay que indicar paid_until y/o billing_notes")
    return await pa.editar_facturacion(obtener_pool(), tenant_id, actor_id=admin.user_id, **campos)


@router.get("/settings")
async def leer_settings(admin: Admin, obtener_pool: Pool) -> SettingsPlataformaOut:
    return SettingsPlataformaOut(await pa.listar_settings(obtener_pool(), actor_id=admin.user_id))


@router.put("/settings/{clave}", dependencies=[Depends(totp_reciente)])
async def editar_setting(clave: str, datos: SettingIn, admin: Admin, obtener_pool: Pool) -> SettingEditadoOut:
    return SettingEditadoOut(
        **await pa.editar_setting(
            obtener_pool(), clave, datos.valor, actor_id=admin.user_id, confirmar_reduccion=datos.confirmar_reduccion
        )
    )
