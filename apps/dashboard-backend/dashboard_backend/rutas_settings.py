"""Settings del local (`tenants.settings`, ARCHITECTURE.md §2.10, §3.2, §7.1).

  GET   /local/settings    cualquier staff activo del tenant (con `logo_url`, la URL pública del logo guardado)
  PATCH /local/settings    manage_schedule; `booking_max_advance_days` (también con null) exige owner vivo (403)
                           (no admite `logo_ruta`, ni con null: 422 `logo_no_editable`)
  `booking_max_advance_days` (1 a 365) sale siempre en las respuestas: el valor del negocio o 90 si no lo configuró;
  fuera de rango o no entero: 422 `anticipacion_maxima_invalida`.
  Una dirección (`local_direccion`) con HTML, links o direcciones web: 422 `texto_publico_invalido`.

Body del PATCH: `{"settings": {...}}`, una mezcla de primer nivel: cada clave enviada reemplaza a la existente y
`null` la elimina; lo que no se menciona queda como está. Guarda datos del local para el bot (dirección, horarios,
contacto), campos accesorios de `end_customers` y los límites de reserva. Cada clave conocida se valida por tipo y
largo (422 que nombra la clave); el rango final de los enteros lo vuelve a hacer cumplir el trigger de la base.

Este módulo solo traduce HTTP: las reglas y el SQL están en `settings_local`, que no conoce FastAPI. Es el modelo de
router de módulo del dashboard-backend: `router` a nivel de módulo, registrado con `include_router`, y la transacción
(pool, sesión, permiso) tomada con `Depends` de `request.app.state` (ver `dependencias`).

La escritura es solo `UPDATE tenants SET settings` sobre la fila del tenant de la sesión: es el único permiso de
escritura que `dashboard_service` tiene sobre `tenants` (grant por columna, §3.2). `status`, `plan`, `paid_until` y
demás son de Franco y no se pueden tocar desde acá aunque vengan en el body.
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from platform_auth import ErrorAuth, Permiso, verificar_owner_vivo
from turnos_dominio.settings_tenant import CLAVE_ANTICIPACION_MAXIMA, CLAVE_LOGO, MAX_BYTES_SETTINGS
from turnos_http import error_http, http_desde_error_auth, no_encontrado

from dashboard_backend import settings_local
from dashboard_backend.dependencias import Transaccion, con_transaccion, transaccion, transaccion_con_permiso
from dashboard_backend.errores_db import traducir_errores_db
from dashboard_backend.esquemas_catalogo import SettingsParche
from dashboard_backend.respuestas_settings import SettingsOut
from dashboard_backend.url_logo import salida_con_logo

router = APIRouter(tags=["local"])

# Con nombre para poder reemplazarla en `app.dependency_overrides` (cada llamada a la fábrica crea otra función).
tx_gestiona_agenda = transaccion_con_permiso(Permiso.GESTIONAR_AGENDA)

Lectura = Annotated[Transaccion, con_transaccion(transaccion)]
GestionaAgenda = Annotated[Transaccion, con_transaccion(tx_gestiona_agenda)]


@router.get("/local/settings", response_model=SettingsOut, response_model_exclude_unset=True)
async def leer_settings(request: Request, tx: Lectura) -> Any:
    try:
        settings = await settings_local.leer_settings(tx.conn, tx.sesion.tenant_id)
    except settings_local.ErrorLocalInexistente:
        raise no_encontrado("El local") from None
    return salida_con_logo(request, tx.sesion.tenant_id, settings_local.con_anticipacion_efectiva(settings))


@router.patch("/local/settings", response_model=SettingsOut, response_model_exclude_unset=True)
async def modificar_settings(datos: SettingsParche, tx: GestionaAgenda) -> Any:
    if CLAVE_LOGO in datos.settings:
        # El logo lo escriben solo `POST` y `DELETE /local/logo`: ahí se sube o se borra el objeto de Storage junto con
        # la clave. Desde acá (con valor o con null) la base apuntaría a un objeto inexistente o dejaría uno sin borrar.
        raise error_http(
            422, "logo_no_editable", "logo_ruta no se cambia con los settings del local: usá POST y DELETE /local/logo."
        )
    if CLAVE_ANTICIPACION_MAXIMA in datos.settings:
        # Cuánto se adelanta un cliente a reservar es una decisión del dueño del negocio: `manage_schedule` no alcanza.
        try:
            await verificar_owner_vivo(tx.conn, tx.sesion)
        except ErrorAuth as e:
            raise http_desde_error_auth(e) from None
    try:
        with traducir_errores_db():
            nuevos = await settings_local.modificar_settings(tx.conn, tx.sesion.tenant_id, datos.settings)
    except settings_local.ErrorLocalInexistente:
        raise no_encontrado("El local") from None
    except settings_local.ErrorSettingInvalido as e:
        raise HTTPException(status_code=422, detail={"codigo": e.codigo, "mensaje": str(e)}) from None
    except settings_local.ErrorTextoPublicoInvalido as e:
        raise error_http(422, "texto_publico_invalido", str(e)) from None
    except settings_local.ErrorSettingsDemasiadoGrandes:
        raise HTTPException(
            status_code=422,
            detail={
                "codigo": "settings_demasiado_grandes",
                "mensaje": f"los settings del local superarían el máximo de {MAX_BYTES_SETTINGS // 1000} KB",
            },
        ) from None
    return {"settings": settings_local.con_anticipacion_efectiva(nuevos)}
