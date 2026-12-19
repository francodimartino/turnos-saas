"""Borrado del logo de un tenant en Supabase Storage durante la purga (ARCHITECTURE.md §2.2 y §2.12).

La cascada de `platform_admin` recibe un `borrar_logo(tenant_id, ruta)`; este módulo lo arma con el cliente de
`turnos_almacenamiento`:

- el cliente HTTP se crea una sola vez al arrancar el job, con la URL y la clave de servicio de la configuración y
  un timeout explícito; la clave no se loguea ni aparece en `repr` ni en los errores;
- un 404 del objeto dentro de un bucket que existe (ya no estaba: un reintento después de un borrado que sí se
  aplicó, o un logo borrado por el negocio) es éxito; el proveedor responde 404 también cuando falta el bucket, así
  que tras cada 404 se confirma que el bucket existe: si no existe lanza `BucketLogosInexistente` y el logo no se
  da por borrado. Cualquier otra falla (5xx, timeout, corte de red) lanza y la purga del tenant queda sin marcar
  como `purged`, así que la corrida siguiente vuelve a recibir la ruta de la base y reintenta;
- la ruta se valida contra la carpeta del tenant (`<tenant_id>/logo-<id>.<ext>`): una ruta con otra forma o de otra
  carpeta lanza sin pedirle nada a Storage;
- sin `SUPABASE_URL` o sin `SUPABASE_SERVICE_ROLE_KEY` el job no arranca (el error nombra la variable, nunca su
  valor): la Auth Admin API ya exige las dos para eliminar cuentas.
"""

import logging
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from turnos_almacenamiento import AlmacenamientoNoDisponible, ClienteAlmacenamiento, ObjetoNoEncontrado

log = logging.getLogger("jobs_purga.logos")

BUCKET_LOGOS = "logos"
TIMEOUT_STORAGE_SEG = 10.0


class BucketLogosInexistente(AlmacenamientoNoDisponible):
    """El bucket de logos no existe: nada se pudo borrar, así que la purga del negocio no debe darse por completa."""

    mensaje = "El bucket de logos no existe en el almacenamiento"


class BorradorLogos:
    """`borrar_logo` de la cascada de purga."""

    def __init__(self, cliente: ClienteAlmacenamiento):
        self._cliente = cliente

    def __repr__(self) -> str:
        return f"BorradorLogos(cliente={self._cliente!r})"

    async def __call__(self, tenant_id: UUID, ruta: str) -> None:
        try:
            await self._cliente.borrar_ruta(tenant_id, ruta)
        except ObjetoNoEncontrado:
            if not await self._cliente.existe_bucket():
                log.error("bucket_logos_inexistente")
                raise BucketLogosInexistente from None
            log.info("logo_ya_borrado", extra={"tenant_id": str(tenant_id)})  # 404 con bucket: ya no estaba, es éxito

    async def cerrar(self) -> None:
        await self._cliente.cerrar()


def borrador_desde_entorno(entorno: Mapping[str, str], *, http: Any = None) -> BorradorLogos:
    """Lee `SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY` de `entorno` (el del proceso, al arrancar) y arma el cliente.

    Sin la clave, sin la URL, o con una URL insegura o inválida, lanza al arrancar nombrando la variable (sin
    mostrar su valor). `http` permite inyectar el cliente HTTP.
    """
    url = (entorno.get("SUPABASE_URL") or "").strip()
    clave = (entorno.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not clave:
        raise ValueError("Falta la variable SUPABASE_SERVICE_ROLE_KEY para borrar logos en Storage")
    if not url:
        raise ValueError("Falta la variable SUPABASE_URL para borrar logos en Storage")
    kwargs: dict[str, Any] = {"bucket": BUCKET_LOGOS, "timeout": TIMEOUT_STORAGE_SEG}
    if http is not None:
        kwargs["http"] = http
    return BorradorLogos(ClienteAlmacenamiento(url, clave, **kwargs))
