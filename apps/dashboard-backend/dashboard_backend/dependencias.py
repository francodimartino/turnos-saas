"""Dependencias de FastAPI que combinan platform_auth + platform_tenancy (ARCHITECTURE.md §3.1.3, §3.1.5).

Cada endpoint pide una `Transaccion`: una transacción de `dashboard_service` ya con `app.current_tenant_id` y
`app.current_actor_id` seteados **desde el JWT verificado y el estado vivo de la base**, nunca desde el body ni el
query. El negocio activo lo declara el header `X-Negocio-Id` y solo vale si la base confirma en vivo que la cuenta
pertenece a él (`platform_auth.sesion_dashboard_en_vivo`). Variantes:

  - `deps.sesion`                    autentica (JWT + MFA + tenant activo + staff activo, todo en vivo).
  - `deps.sesion_enrollment`         igual, pero acepta `aal1` de owner/admin (solo para el segundo factor) y no exige
                                     elegir negocio: con varios y sin header, o sin ninguno todavía, entrega la
                                     cuenta (`SesionCuenta`).
  - `deps.tx`                        UNA transacción con tenant y actor: dentro de ella se lee el estado vivo de la
                                     sesión (tenant, staff, owner); el token inválido es 401 sin tomar conexión.
  - `deps.tx_con_permiso(clave)`     además exige el `permission_key` (el owner vivo siempre lo tiene); el chequeo
                                     corre dentro de la misma transacción que usará el endpoint.
  - `deps.tx_solo_owner`             exige owner vivo (escalación de privilegios, §2.9).

Con la pertenencia confirmada, el pedido cuenta para el tope por negocio (`tope_pedidos`): acá, que es el único
lugar donde se resuelve el negocio activo, así que una ruta nueva queda cubierta sola.

La transacción hace COMMIT al terminar el endpoint y ROLLBACK si este lanza cualquier excepción (incluido
`HTTPException`). Dentro del endpoint los logs llevan `tenant_id` y `actor_type`.
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import Depends, Request
from platform_auth import (
    ErrorAuth,
    IdentidadDashboard,
    NegocioNoElegido,
    Permiso,
    SesionDashboard,
    VerificadorJWT,
    dependencia_dashboard,
    dependencia_identidad_dashboard,
    sesion_dashboard_en_vivo,
    transaccion_de_sesion,
    verificar_owner_vivo,
    verificar_permiso,
)
from turnos_http import http_desde_error_auth
from turnos_sesion import DependenciasSesion, sesion_de_app
from turnos_sesion import dependencias_de as _dependencias_de

from dashboard_backend.errores_db import (
    ERRORES_BASE_NO_DISPONIBLE,
    ErrorResultadoIncierto,
    es_conflicto_de_concurrencia,
)
from dashboard_backend.sesion_cuenta import cuenta_de_identidad
from dashboard_backend.tope_pedidos import TopePedidos

ACTOR_TYPE = "tenant_user"
_log = logging.getLogger("dashboard_backend.dependencias")


@dataclass(frozen=True)
class Transaccion:
    """Lo que recibe un endpoint: la conexión (dentro de la transacción abierta) y la sesión que la originó."""

    conn: Any
    sesion: SesionDashboard
    # Lo que corre recién cuando la transacción se confirmó (los eventos de seguridad de un cambio): nunca antes, ni si
    # se revirtió.
    al_confirmar: list[Callable[[], None]] = field(default_factory=list, compare=False, repr=False)

    def tras_confirmar(self, accion: Callable[[], None]) -> None:
        self.al_confirmar.append(accion)


def _correr_tras_confirmar(accion: Callable[[], None]) -> None:
    try:
        accion()
    except Exception as error:  # noqa: BLE001 - el cambio ya está confirmado: un evento que falla no lo deshace
        _log.error("accion_tras_confirmar_fallida", extra={"error_tipo": type(error).__name__})


def _dependencia_segundo_factor(
    verificador: VerificadorJWT, obtener_pool: Callable[[], Any], contar_sesion: Callable[[IdentidadDashboard], None]
) -> Callable[..., Any]:
    """Para `/auth/mfa/*`: con un negocio resoluble valida su estado en vivo; si no hay uno elegido, la cuenta.

    El guardia global no pasa por estas rutas (se autentican acá), así que acá cuentan para el tope por sesión."""
    de_la_cuenta = dependencia_identidad_dashboard(verificador, enrollment=True, admite_sin_negocio=True)

    async def _dependencia(request: Request) -> Any:
        identidad = await de_la_cuenta(request)
        contar_sesion(identidad)
        if not identidad.tiene_negocio:
            return cuenta_de_identidad(identidad)
        try:
            async with transaccion_de_sesion(obtener_pool(), identidad) as conn:
                return await sesion_dashboard_en_vivo(conn, identidad, enrollment=True)
        except NegocioNoElegido:
            return cuenta_de_identidad(identidad)
        except ErrorAuth as e:
            raise http_desde_error_auth(e) from None

    return _dependencia


class DependenciasDashboard(DependenciasSesion):
    def __init__(
        self, verificador: VerificadorJWT, obtener_pool: Callable[[], Any], obtener_tope: Callable[[], TopePedidos]
    ):
        de_la_sesion = dependencia_dashboard(verificador, obtener_pool)

        async def sesion_con_tope(request: Request) -> SesionDashboard:
            s = await de_la_sesion(request)
            obtener_tope().contar_negocio(s.identidad.estado_pedido, s.tenant_id)
            return s

        super().__init__(
            sesion_con_tope,
            _dependencia_segundo_factor(verificador, obtener_pool, lambda i: obtener_tope().contar_sesion(i)),
            actor_type=ACTOR_TYPE,
            contexto_de=lambda s: {"tenant_id": str(s.tenant_id)} if hasattr(s, "tenant_id") else {},
        )
        self._obtener_pool = obtener_pool
        self.obtener_pool = obtener_pool

        # Las `tx*` NO dependen de `sesion`: una sola conexión y una sola transacción por request. El token se valida
        # antes de tomar la conexión (401 sin acquire) y el estado vivo (tenant, staff, owner, permiso) se lee dentro
        # de la transacción que usa el endpoint, ya con tenant y actor fijados.
        identidad_dep = dependencia_identidad_dashboard(verificador)

        @asynccontextmanager
        async def _abrir(identidad: IdentidadDashboard, verificaciones) -> AsyncIterator[Transaccion]:
            # El COMMIT lo hace `tenant_tx` al salir del `async with`: si el cuerpo ya terminó bien y falla ahí, no se
            # sabe si el cambio quedó guardado (salvo un deadlock o conflicto de serialización, que lo deshacen).
            cuerpo_terminado = False
            pendientes: list[Callable[[], None]] = []
            try:
                async with transaccion_de_sesion(obtener_pool(), identidad) as conn:
                    try:
                        s = await sesion_dashboard_en_vivo(conn, identidad)
                        obtener_tope().contar_negocio(identidad.estado_pedido, s.tenant_id)
                        await verificaciones(conn, s)
                    except ErrorAuth as e:
                        raise http_desde_error_auth(e) from None
                    with self.contexto(s):
                        yield Transaccion(conn, s, pendientes)
                    cuerpo_terminado = True
                for accion in pendientes:
                    _correr_tras_confirmar(accion)
            except ERRORES_BASE_NO_DISPONIBLE as e:
                if cuerpo_terminado and not es_conflicto_de_concurrencia(e):
                    raise ErrorResultadoIncierto from e
                raise

        async def _sin_extra(conn: Any, s: SesionDashboard) -> None:
            return None

        async def tx(identidad: Annotated[IdentidadDashboard, Depends(identidad_dep)]) -> AsyncIterator[Transaccion]:
            async with _abrir(identidad, _sin_extra) as t:
                yield t

        async def tx_solo_owner(
            identidad: Annotated[IdentidadDashboard, Depends(identidad_dep)],
        ) -> AsyncIterator[Transaccion]:
            async with _abrir(identidad, verificar_owner_vivo) as t:
                yield t

        self._identidad_dep = identidad_dep
        # Cualquier cuenta con sesión, tenga o no un negocio: para aceptar la primera invitación.
        self.identidad_de_cuenta = dependencia_identidad_dashboard(verificador, admite_cualquier_cuenta=True)
        self._abrir = _abrir
        # Para los endpoints que abren sus propias transacciones cortas (no retienen la conexión mientras esperan a
        # una API externa): la dependencia que solo valida el token y la apertura de una transacción con sesión viva.
        self.identidad = identidad_dep

        def abrir_sesion(identidad: IdentidadDashboard) -> Any:
            return _abrir(identidad, _sin_extra)

        self.abrir_sesion = abrir_sesion
        self.tx = tx
        self.tx_solo_owner = tx_solo_owner

    def abrir_con_permiso(self, identidad: IdentidadDashboard, clave: Permiso, *otras: Permiso) -> Any:
        """Transacción con sesión viva que además exige `clave` y cada una de `otras` (el owner vivo siempre los
        tiene)."""

        async def permiso(conn: Any, s: SesionDashboard) -> None:
            for requerida in (clave, *otras):
                await verificar_permiso(conn, s, requerida)

        return self._abrir(identidad, permiso)

    def abrir_solo_owner(self, identidad: IdentidadDashboard) -> Any:
        """Transacción con sesión viva que además exige owner vivo (escalación de privilegios, §2.9)."""
        return self._abrir(identidad, verificar_owner_vivo)

    def tx_con_permiso(self, clave: Permiso) -> Callable[..., AsyncIterator[Transaccion]]:
        clave = Permiso(clave)

        async def _tx(
            identidad: Annotated[IdentidadDashboard, Depends(self._identidad_dep)],
        ) -> AsyncIterator[Transaccion]:
            async with self.abrir_con_permiso(identidad, clave) as t:
                yield t

        return _tx


# --- Dependencias de módulo -----------------------------------------------------------------------------------
# Las toman los routers de módulo (`router = APIRouter()` a nivel de módulo): en vez de recibir `deps` por parámetro
# desde una fábrica, resuelven en cada request la `DependenciasDashboard` que `crear_app` dejó en `app.state`. Una
# prueba puede reemplazar `app.state.dependencias` o cada una de estas funciones en `app.dependency_overrides`.


def dependencias_de(request: Request) -> DependenciasDashboard:
    return _dependencias_de(request)


async def identidad_actual(request: Request) -> IdentidadDashboard:
    """Valida el token (cookie o Bearer) sin tocar la base; el 401 sale antes de tomar una conexión."""
    return await dependencias_de(request).identidad(request)


async def cuenta_actual(request: Request) -> IdentidadDashboard:
    """Como `identidad_actual`, pero admite una cuenta que todavía no tiene ningún negocio (MFA por claims igual)."""
    return await dependencias_de(request).identidad_de_cuenta(request)


async def transaccion(
    request: Request, identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)]
) -> AsyncIterator[Transaccion]:
    """Equivalente de `deps.tx`: una transacción con tenant y actor, para cualquier staff activo."""
    async with dependencias_de(request).abrir_sesion(identidad) as t:
        yield t


async def sesion_actual(request: Request) -> AsyncIterator[SesionDashboard]:
    """Equivalente de `deps.sesion`: la sesión viva, para los endpoints que abren sus propias transacciones cortas."""
    async for s in sesion_de_app(request):
        yield s


def pool_actual(request: Request) -> Any:
    """El pool de `dashboard_service` de esta app."""
    return dependencias_de(request).obtener_pool()


async def transaccion_solo_owner(
    request: Request, identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)]
) -> AsyncIterator[Transaccion]:
    """Equivalente de `deps.tx_solo_owner`: una transacción que exige owner vivo."""
    async with dependencias_de(request).abrir_solo_owner(identidad) as t:
        yield t


# Para las rutas que abren su transacción dentro del endpoint, porque la repiten si la base la corta: como dependencia
# corre antes de validar el cuerpo (quien no puede recibe 403, no 422) y suelta la conexión antes del endpoint, que
# vuelve a comprobar lo mismo dentro de la transacción del cambio.
async def exigir_owner_antes(
    request: Request, identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)]
) -> None:
    async with dependencias_de(request).abrir_solo_owner(identidad):
        pass


def exigir_permiso_antes(clave: Permiso) -> Callable[..., Any]:
    async def _exigir(request: Request, identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)]) -> None:
        async with dependencias_de(request).abrir_con_permiso(identidad, clave):
            pass

    return _exigir


def con_transaccion(dependencia: Callable[..., Any]) -> Any:
    """`Depends` de una dependencia que abre una transacción (`Transaccion`): se confirma ANTES de enviar la respuesta.

    Una dependencia con `yield` cierra, por defecto, después de enviar la respuesta: el COMMIT ocurriría ya con el 200
    en camino y, si fallara, el panel vería un éxito que no se guardó. Con `scope="function"` cierra apenas termina el
    endpoint: un COMMIT fallido responde 503 `resultado_incierto` y nunca un 200.
    """
    return Depends(dependencia, scope="function")


def transaccion_con_permiso(clave: Permiso, *otras: Permiso) -> Callable[..., AsyncIterator[Transaccion]]:
    """Equivalente de `deps.tx_con_permiso(clave)`; con `otras`, exige además cada una. Se llama a nivel de módulo."""
    if any(not isinstance(c, str) or not c.strip() for c in (clave, *otras)):
        raise ValueError("la clave de permiso debe ser un texto no vacío")

    async def _tx(
        request: Request, identidad: Annotated[IdentidadDashboard, Depends(identidad_actual)]
    ) -> AsyncIterator[Transaccion]:
        async with dependencias_de(request).abrir_con_permiso(identidad, clave, *otras) as t:
            yield t

    return _tx
