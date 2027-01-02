"""Retiro de conexiones de Google Calendar (ARCHITECTURE.md §7.1).

Al dar de baja la cuenta o el perfil, o al cambiar o quitar la cuenta de un perfil, la base saca la conexión de
`tenant_integrations` en la misma transacción (ninguna sincronización vuelve a encontrarla) y la deja en
`calendar_retiros` con los eventos futuros que hay que borrar. Acá se atiende un retiro por vez: borrar los eventos (un
evento que Google ya no tiene cuenta como borrado), revocar el permiso si la cuenta no tiene otra conexión y cerrar, que
borra el secret.

Desconectar el calendario a mano o borrar a un profesional deja en la misma cola un retiro sin eventos
(`sin_eventos`): se revoca el permiso, con la misma regla, y los eventos quedan en el calendario.

El reclamo tiene arriendo: si el proceso muere, otra pasada retoma lo que falta. Con el reclamo agotado (tope de
intentos o plazo) o sin permiso de Google, se cierra igual y queda cuántos eventos pudieron quedar; si el permiso no se
pudo revocar, el retiro queda `sin_revocar`, auditado y reportado. Ninguna llamada a Google ocurre dentro de una
transacción y los logs solo llevan ids internos, motivos y cantidades.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
from platform_calendar import (
    ConfigGoogle,
    ErrorApiCalendar,
    ErrorTokenVencido,
    ServicioCalendario,
    crear_calendario,
)
from platform_secrets import Secreto
from platform_tenancy import tenant_tx

from enviador_app.config import PLAZO_CALENDARIO_SEG

log = logging.getLogger("enviador_app.retiro_calendario")

ARRIENDO_SEG = 600
INTERVALO_SEG = 30.0
_SQL_RECLAMAR = "select * from public.reclamar_retiro_calendar($1)"
_SQL_EVENTOS = "select * from public.eventos_retiro_calendar($1, $2) as evento_id"
_SQL_MARCAR = "select public.marcar_evento_retirado($1, $2, $3)"
_SQL_EN_USO = "select public.retiro_calendar_permiso_en_uso($1, $2)"
_SQL_REPROGRAMAR = "select public.reprogramar_retiro_calendar($1, $2)"
_SQL_CERRAR = "select public.cerrar_retiro_calendar($1, $2, $3)"


class _CredencialDelRetiro:
    """Lo único que el servicio de Calendar le pide al almacén para hablar con Google: el secret del retiro."""

    def __init__(self, secreto: str) -> None:
        self._secreto = Secreto(secreto)

    async def obtener(self, integration_id: uuid.UUID) -> Secreto:
        return self._secreto


def _refresh(secreto: str | None) -> Secreto | None:
    try:
        valor = json.loads(secreto or "")["refresh_token"]
    except Exception:  # noqa: BLE001 - credencial ilegible: no hay con qué borrar
        return None
    return Secreto(valor) if isinstance(valor, str) and valor else None


def _google_caido(error: Exception) -> bool:
    """Fallas que afectan a todos los eventos: no tiene sentido seguir con los demás en esta pasada."""
    if isinstance(error, ErrorApiCalendar):
        return error.status in (401, 408, 429) or error.status >= 500
    return True


class RetiradorCalendario:
    def __init__(
        self,
        pool: Any,
        *,
        google: ConfigGoogle | None,
        cliente_http: httpx.AsyncClient,
        plazo_llamada_seg: float = PLAZO_CALENDARIO_SEG,
        arriendo_seg: int = ARRIENDO_SEG,
        intervalo_seg: float = INTERVALO_SEG,
        reloj: Callable[[], float] = time.monotonic,
        reportar: Callable[..., None] = lambda descripcion, **etiquetas: None,
    ) -> None:
        self._pool = pool
        self._google = google
        self._http = cliente_http
        self._plazo_llamada = plazo_llamada_seg
        self._arriendo = arriendo_seg
        self._intervalo = intervalo_seg
        self._reloj = reloj
        self._reportar = reportar

    async def correr(self, detener: asyncio.Event) -> None:
        """Atiende retiros hasta que se pida detener. No lanza: lo que falla se retoma al vencer el arriendo."""
        while not detener.is_set():
            try:
                await asyncio.wait_for(detener.wait(), self._intervalo)
                return
            except asyncio.TimeoutError:  # noqa: UP041 - en 3.10 no es el mismo tipo que TimeoutError
                pass
            try:
                while not detener.is_set() and await self.atender_uno():
                    pass
            except Exception as error:  # noqa: BLE001 - base caída o falla inesperada
                log.error("retiro_fallido", extra={"motivo": type(error).__name__})

    async def _en_tenant(self, tenant: Any, sql: str, *args: Any) -> Any:
        async with tenant_tx(self._pool, tenant) as conn:
            return await conn.fetchval(sql, *args)

    async def atender_uno(self) -> bool:
        """Reclama y atiende un retiro. `False` si no había ninguno para atender."""
        async with self._pool.acquire() as conn:
            retiro = await conn.fetchrow(_SQL_RECLAMAR, self._arriendo)
        if retiro is None:
            return False
        tenant, clave = retiro["tenant_id"], (retiro["id"], retiro["intentos"])
        refresh = _refresh(retiro["secreto"])
        servicio: ServicioCalendario | None = None
        if refresh is not None and self._google is not None:
            almacen: Any = _CredencialDelRetiro(retiro["secreto"])
            servicio = crear_calendario(self._google, almacen, self._http, time.time, {})

        # Sin credencial legible o con el permiso vencido, reintentar no cambia nada.
        definitivo = refresh is None
        completo = vencido = False
        revocado: bool | None = None  # None: todavía no se intentó
        if servicio is not None:
            completo, vencido = await self._borrar_eventos(servicio, tenant, clave)
            definitivo = definitivo or vencido
        if completo and servicio is not None and refresh is not None:
            completo = revocado = await self._revocar(servicio, refresh, tenant, clave)
        if not completo and not definitivo and not retiro["agotado"]:
            await self._en_tenant(tenant, _SQL_REPROGRAMAR, *clave)
            log.warning("retiro_reprogramado", extra={"retiro_id": str(clave[0]), "intento": clave[1]})
            return True
        if vencido:  # Google ya no acepta el permiso: no queda nada que revocar
            revocado = True
        elif revocado is None:  # antes de borrar la credencial
            if servicio is not None and refresh is not None:
                revocado = await self._revocar(servicio, refresh, tenant, clave)
            else:  # no hay con qué pedirlo; con otra conexión de la cuenta tampoco se habría revocado
                revocado = await self._en_tenant(tenant, _SQL_EN_USO, *clave) is not False
        quedan = await self._en_tenant(tenant, _SQL_CERRAR, *clave, not revocado)
        nivel = logging.WARNING if quedan or not revocado else logging.INFO
        log.log(nivel, "retiro_cerrado", extra={"retiro_id": str(clave[0]), "eventos_sin_borrar": quedan})
        if quedan:  # la credencial ya se borró: que alguien se entere de lo que quedó en Google
            self._reportar("quedaron eventos de Calendar sin borrar tras un retiro", tenant_id=tenant)
        if not revocado:
            self._reportar("no se pudo revocar el permiso de Google Calendar tras un retiro", tenant_id=tenant)
        return True

    async def _borrar_eventos(
        self, servicio: ServicioCalendario, tenant: Any, clave: tuple[Any, int]
    ) -> tuple[bool, bool]:
        """Borra lo que entra en el arriendo. Devuelve `(no queda ninguno, el permiso ya no vale)`."""
        limite = self._reloj() + self._arriendo / 2
        async with tenant_tx(self._pool, tenant) as conn:
            eventos = [f["evento_id"] for f in await conn.fetch(_SQL_EVENTOS, *clave)]
        for evento in eventos:
            if self._reloj() >= limite:
                return False, False
            try:
                await asyncio.wait_for(servicio.borrar_evento(clave[0], evento), self._plazo_llamada)
            except ErrorTokenVencido:
                return False, True
            except Exception as error:  # noqa: BLE001 - Google o la red: queda para el reintento
                log.warning(
                    "retiro_evento_sin_borrar", extra={"retiro_id": str(clave[0]), "error": type(error).__name__}
                )
                if _google_caido(error):
                    break
                continue
            await self._en_tenant(tenant, _SQL_MARCAR, *clave, evento)
        # lo que falló sigue ahí; además, pudo sumarse un evento en vuelo o haber más de una tanda
        async with tenant_tx(self._pool, tenant) as conn:
            return not await conn.fetch(_SQL_EVENTOS, *clave), False

    async def _revocar(
        self, servicio: ServicioCalendario, refresh: Secreto, tenant: Any, clave: tuple[Any, int]
    ) -> bool:
        """Revoca el permiso salvo que otra conexión de la cuenta lo use. `False` si hay que reintentar."""
        if await self._en_tenant(tenant, _SQL_EN_USO, *clave) is not False:
            return True
        try:
            await asyncio.wait_for(servicio.revocar_credencial(refresh), self._plazo_llamada)
        except ErrorApiCalendar as error:
            if error.status == 400:  # ya estaba revocado
                return True
            log.warning("retiro_sin_revocar", extra={"retiro_id": str(clave[0]), "motivo": f"http_{error.status}"})
            return False
        except Exception as error:  # noqa: BLE001 - red o plazo
            log.warning("retiro_sin_revocar", extra={"retiro_id": str(clave[0]), "motivo": type(error).__name__})
            return False
        return True
