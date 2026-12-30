"""Ver y borrar los propios datos (ARCHITECTURE.md §2.12, "Datos personales").

  GET    /negocios/{slug}/mis-datos  nombre, teléfono, email, canales, política aceptada y pedidos de
                                     la lista de espera de la propia ficha
  DELETE /negocios/{slug}/mis-datos  anonimiza la propia ficha, cierra todas sus sesiones y borra la cookie (204)

Los dos exigen una sesión vigente de este negocio (401 `sesion_invalida`, que borra la cookie) y, además, un código
verificado hace menos de 10 minutos: el del ingreso o el de `POST /negocios/{slug}/sesion/reautenticar`. Sin esa
verificación reciente responden 403 `requiere_codigo_reciente`; la sesión sigue valiendo. La ficha es siempre la de la
sesión: ningún dato del pedido elige de quién se leen o se borran los datos. El borrado repetido, también
si es simultáneo, es un 401, porque la sesión desapareció con la ficha. Si la base no puede
pseudonimizar el canal de chat de la ficha, 503 `borrado_no_disponible` y no se toca nada.
`DELETE` exige `Origin` propio como cualquier método que escribe (`MiddlewareOrigen`).
"""

import logging
import uuid
from dataclasses import asdict
from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from turnos_http import error_http, no_encontrado

from web_backend import acceso, cookie_sesion, datos_propios, eventos
from web_backend.dependencias import abrir_negocio, fijar_tenant_para_logs, pool_actual
from web_backend.peticion import sin_sesion
from web_backend.respuestas_acceso import CanalOut, MisDatosOut, PoliticaOut
from web_backend.respuestas_error import COOKIE_BORRADA, errores
from web_backend.respuestas_espera import PedidoEsperaOut
from web_backend.rutas_negocio import Slug, resolver_negocio

router = APIRouter(tags=["datos propios"])
_log = logging.getLogger("web_backend")

Pool = Annotated[Any, Depends(pool_actual)]


def _sin_verificacion_reciente() -> HTTPException:
    return error_http(
        403,
        "requiere_codigo_reciente",
        "Para ver o borrar tus datos, pedí un código nuevo y confirmalo.",
    )


async def _sesion_con_verificacion_reciente(conn: Any, request: Request, tenant_id: uuid.UUID) -> acceso.SesionVigente:
    """La sesión de la cookie, siempre que haya verificado un código hace menos de 10 minutos."""
    token = request.cookies.get(cookie_sesion.nombre(tenant_id))
    sesion = await acceso.sesion_vigente(conn, tenant_id, token)
    if sesion is None:
        raise sin_sesion(tenant_id)
    request.scope[eventos.CLAVE_ACTOR_EN_SCOPE] = sesion.end_customer_id
    if not acceso.verificacion_reciente(sesion):
        raise _sin_verificacion_reciente()
    return sesion


@router.get("/negocios/{slug}/mis-datos", response_model=MisDatosOut, responses=errores(401, 403))
async def ver_mis_datos(slug: Slug, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        async with abrir_negocio(pool, resuelto.tenant_id) as conn:
            sesion = await _sesion_con_verificacion_reciente(conn, request, resuelto.tenant_id)
            datos = await datos_propios.leer(conn, resuelto.tenant_id, sesion.end_customer_id)
    if datos is None:
        raise no_encontrado("La ficha")
    return MisDatosOut(
        nombre=datos.nombre,
        telefono=datos.telefono,
        email=datos.email,
        canales=[
            CanalOut(canal=c.canal, identificador=c.identificador, verificado=c.verificado) for c in datos.canales
        ],
        politica=None
        if datos.politica is None
        else PoliticaOut(version=datos.politica.version, aceptada_at=datos.politica.aceptada_at),
        lista_espera=[PedidoEsperaOut(**asdict(p)) for p in datos.lista_espera],
    )


@router.delete(
    "/negocios/{slug}/mis-datos",
    status_code=204,
    response_class=Response,
    responses={**errores(401, escribe=True), 204: {"headers": COOKIE_BORRADA}},
)
async def borrar_mis_datos(slug: Slug, request: Request, pool: Pool):
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                sesion = await _sesion_con_verificacion_reciente(conn, request, resuelto.tenant_id)
                if not await datos_propios.borrar(conn, resuelto.tenant_id, sesion.id, sesion.end_customer_id):
                    # Otro borrado con esta misma sesión terminó primero: la sesión ya no existe.
                    raise sin_sesion(resuelto.tenant_id)
        except asyncpg.CheckViolationError as error:
            eventos.borrado_datos(resuelto.tenant_id, sesion.end_customer_id, hecho=False)
            # Sin la clave de Vault la función no puede pseudonimizar el canal de chat y falla cerrada: la transacción
            # se deshace, la ficha queda entera y la sesión sigue. Nada de lo recibido ni de la persona va al log.
            _log.warning(
                "borrado_no_disponible", extra={"error_tipo": type(error).__name__, "sqlstate": error.sqlstate}
            )
            raise error_http(
                503,
                "borrado_no_disponible",
                "No pudimos borrar tus datos ahora. Probá de nuevo en unos minutos.",
            ) from None
    eventos.borrado_datos(resuelto.tenant_id, sesion.end_customer_id, hecho=True)
    respuesta = Response(status_code=204)
    cookie_sesion.borrar(respuesta, resuelto.tenant_id)
    return respuesta
