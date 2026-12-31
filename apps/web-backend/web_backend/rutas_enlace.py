"""El enlace privado de un turno (ARCHITECTURE.md §2.12). Sin sesión: el token del cuerpo es la credencial.

  POST /negocios/{slug}/enlace-turno            los datos de ese turno, sin escribir nada
  POST /negocios/{slug}/enlace-turno/confirmar  "Confirmo": anota que va a asistir
  POST /negocios/{slug}/enlace-turno/cancelar   cancela el turno
  POST /negocios/{slug}/enlace-turno/horarios   los horarios libres para moverlo (`desde` y `hasta`), sin escribir nada
  POST /negocios/{slug}/enlace-turno/mover      lo mueve a `inicio`

Todas son `POST`, también las que solo leen, para que el token viaje en el cuerpo y no quede en ningún log, y exigen el
`Origin` propio (`MiddlewareOrigen`). Un enlace que no sirve es siempre el mismo 404 `enlace_no_disponible`, con tope
por IP sobre esos intentos (429 `demasiados_intentos`). Además hay un máximo de pedidos en curso por IP, antes de tomar
una conexión, con el mismo 429 (`dependencias.lugar_por_ip`). Pasado el plazo del negocio es 409 `fuera_de_plazo` con
`horas_plazo` y `contacto`.

Este módulo solo traduce HTTP: las reglas están en `enlace_turno`.
"""

from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, Depends, Request
from turnos_proteccion_login import ip_real

from web_backend import cambios_turno, enlace_turno, huecos, reservas
from web_backend.dependencias import (
    abrir_negocio,
    config_actual,
    fijar_tenant_para_logs,
    lugar_por_ip,
    pool_actual,
    reloj_actual,
)
from web_backend.esquemas_enlace import EnlaceTurnoIn, HorariosDelEnlaceIn, MoverDelEnlaceIn
from web_backend.respuestas_enlace import EnlaceTurnoOut, ErrorFueraDePlazoEnlaceOut
from web_backend.respuestas_error import errores
from web_backend.respuestas_negocio import HuecosMoverOut
from web_backend.respuestas_reservas import CancelacionOut, MovimientoOut
from web_backend.rutas_cambios import cancelacion_out, http_de_cambio, huecos_mover_out, movimiento_out
from web_backend.rutas_negocio import Slug, resolver_negocio

router = APIRouter(tags=["enlace del turno"])

CON_LUGAR_POR_IP = [Depends(lugar_por_ip)]  # máximo de pedidos en curso por IP
Pool = Annotated[Any, Depends(pool_actual)]
Configuracion = Annotated[Any, Depends(config_actual)]
Reloj = Annotated[Any, Depends(reloj_actual)]

_T = TypeVar("_T")


def _errores(
    *, conflicto: bool = False, con_plazo: bool = False, horario_ocupado: bool = False
) -> dict[int | str, dict[str, Any]]:
    """Los errores de una ruta del enlace; `conflicto` agrega el 409 y `con_plazo`, además, la forma del fuera de
    plazo."""
    propios = (409, 429) if conflicto or con_plazo else (429,)
    declarados = errores(*propios, escribe=True, horario_ocupado=horario_ocupado)
    if con_plazo:
        declarados[409]["model"] = declarados[409]["model"] | ErrorFueraDePlazoEnlaceOut
    return declarados


async def _con_enlace(
    slug: str,
    token: str,
    request: Request,
    pool: Any,
    config: Any,
    reloj: Any,
    abrir: Callable[..., Awaitable[Any]],
    operacion: Callable[..., Awaitable[_T]],
) -> tuple[str, _T]:
    """Resuelve el negocio, abre el enlace con `abrir` y corre `operacion` en la misma transacción.

    Devuelve el nombre del negocio y el resultado. El intento con un enlace que no sirve queda anotado: la transacción
    se confirma antes de responder el 404.
    """
    resuelto = await resolver_negocio(pool, slug)
    with fijar_tenant_para_logs(request, resuelto.tenant_id):
        ahora = reloj()
        try:
            async with abrir_negocio(pool, resuelto.tenant_id) as conn:
                enlace = await abrir(
                    conn,
                    tenant_id=resuelto.tenant_id,
                    token=token,
                    ip=ip_real(request, config.ip),
                    clave=config.clave_hmac,
                    ahora=ahora,
                )
                if enlace is not None:
                    resultado = await operacion(conn, tenant_id=resuelto.tenant_id, enlace=enlace, ahora=ahora)
            if enlace is None:
                raise enlace_turno.EnlaceNoDisponible
        except (cambios_turno.ErrorCambio, reservas.ErrorReserva, huecos.ErrorHuecos) as error:
            raise http_de_cambio(error) from None
    return resuelto.nombre, resultado


@router.post(
    "/negocios/{slug}/enlace-turno", dependencies=CON_LUGAR_POR_IP, response_model=EnlaceTurnoOut, responses=_errores()
)
async def ver_enlace(
    slug: Slug, datos: EnlaceTurnoIn, request: Request, pool: Pool, config: Configuracion, reloj: Reloj
):
    negocio, turno = await _con_enlace(
        slug, datos.token, request, pool, config, reloj, enlace_turno.abrir, enlace_turno.ver
    )
    return EnlaceTurnoOut(negocio=negocio, **asdict(turno))


@router.post(
    "/negocios/{slug}/enlace-turno/confirmar",
    dependencies=CON_LUGAR_POR_IP,
    response_model=EnlaceTurnoOut,
    responses=_errores(conflicto=True),
)
async def confirmar_asistencia(
    slug: Slug, datos: EnlaceTurnoIn, request: Request, pool: Pool, config: Configuracion, reloj: Reloj
):
    negocio, turno = await _con_enlace(
        slug, datos.token, request, pool, config, reloj, enlace_turno.tomar, enlace_turno.confirmar
    )
    return EnlaceTurnoOut(negocio=negocio, **asdict(turno))


@router.post(
    "/negocios/{slug}/enlace-turno/cancelar",
    dependencies=CON_LUGAR_POR_IP,
    response_model=CancelacionOut,
    responses=_errores(con_plazo=True),
)
async def cancelar_por_enlace(
    slug: Slug, datos: EnlaceTurnoIn, request: Request, pool: Pool, config: Configuracion, reloj: Reloj
):
    _, cancelado = await _con_enlace(
        slug, datos.token, request, pool, config, reloj, enlace_turno.tomar, enlace_turno.cancelar
    )
    return cancelacion_out(cancelado)


@router.post(
    "/negocios/{slug}/enlace-turno/horarios",
    dependencies=CON_LUGAR_POR_IP,
    response_model=HuecosMoverOut,
    responses=_errores(con_plazo=True),
)
async def horarios_por_enlace(
    slug: Slug, datos: HorariosDelEnlaceIn, request: Request, pool: Pool, config: Configuracion, reloj: Reloj
):
    async def horarios(conn: Any, **comunes: Any) -> Any:
        desde, hasta = huecos.parsear_fecha(datos.desde), huecos.parsear_fecha(datos.hasta)
        return await enlace_turno.ventana_para_mover(conn, desde=desde, hasta=hasta, **comunes)

    _, (libres, acotado) = await _con_enlace(
        slug, datos.token, request, pool, config, reloj, enlace_turno.abrir, horarios
    )
    return huecos_mover_out(libres, acotado)


@router.post(
    "/negocios/{slug}/enlace-turno/mover",
    dependencies=CON_LUGAR_POR_IP,
    response_model=MovimientoOut,
    responses=_errores(con_plazo=True, horario_ocupado=True),
)
async def mover_por_enlace(
    slug: Slug, datos: MoverDelEnlaceIn, request: Request, pool: Pool, config: Configuracion, reloj: Reloj
):
    async def mover(conn: Any, **comunes: Any) -> Any:
        return await enlace_turno.mover(conn, nuevo_inicio=reservas.parsear_inicio(datos.inicio), **comunes)

    _, movido = await _con_enlace(slug, datos.token, request, pool, config, reloj, enlace_turno.tomar, mover)
    return movimiento_out(movido)
