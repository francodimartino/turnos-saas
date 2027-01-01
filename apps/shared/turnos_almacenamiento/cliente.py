"""Cliente de Supabase Storage (REST) para subir, borrar y servir el logo de un negocio.

- Solo PNG, JPG o WebP, detectados por los bytes iniciales (nunca por la extensión ni el Content-Type que mande el
  cliente), hasta 1 MB. El SVG queda afuera porque puede llevar scripts.
- Lo que se publica no es lo que llegó sino una copia re-codificada (`imagen.py`): se rechaza más de 4096 x 4096 px o
  cualquier dato después del fin de la imagen, y se descartan EXIF (incluida la ubicación), XMP y comentarios.
- La ruta del objeto es `<tenant_id>/logo-<id>.<ext>`, con un id aleatorio por subida: el tenant se normaliza a UUID,
  la extensión sale del formato detectado y el id lo genera el cliente, así que ningún dato del usuario puede salir de
  la carpeta del negocio. Como cada subida tiene su propio nombre, ninguna operación pisa ni borra el objeto que otra
  acaba de guardar: el borrado es siempre de una ruta concreta (`borrar_ruta`) o de lo anterior y viejo
  (`borrar_anteriores`, que respeta una gracia para no tocar subidas en curso).
- El cliente HTTP se crea al construir el objeto (al arrancar el servicio), con timeout explícito por operación y un
  plazo total por pedido (`asyncio.wait_for`). No hay reintentos: en una subida duplicarían o dejarían estados raros.
- Los errores del proveedor se traducen a errores propios con mensaje fijo: su respuesta no se refleja ni se loguea,
  y la clave de servicio no aparece en `repr`, logs ni mensajes.
"""

import asyncio
import contextvars
import ipaddress
import logging
import re
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, TypeVar
from urllib.parse import quote, urlsplit

import httpx
from turnos_seguridad_http import transporte_seguro_para

from turnos_almacenamiento.imagen import ImagenDemasiadoGrande, ImagenInvalida, ImagenNoEntra, reencodificar_logo

_log = logging.getLogger("turnos_almacenamiento.cliente")

TAMANO_MAXIMO_BYTES = 1024 * 1024
EXTENSIONES = ("png", "jpg", "webp")
_MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
# `uuid4().hex`: 32 caracteres hexadecimales en minúscula. Es el mismo patrón que valida la base en `logo_ruta`.
LARGO_ID_OBJETO = 32
GRACIA_LIMPIEZA_SEG = 300  # una subida en curso dura como mucho el plazo del cliente: nada más nuevo se limpia
ESPERA_TURNO_SEG = 5.0  # cuánto espera una subida a que termine la conversión que está en curso
# Un solo hilo convierte en todo el proceso (ver `_convertir_de_a_una`). Es propio, y no el de asyncio, para que el
# límite no dependa de ningún event loop ni ocupe los hilos que usa el resto del servicio.
_convertidor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="convertir-logo")
_T = TypeVar("_T")
_PATRON_ID = re.compile(r"[0-9a-f]{32}\Z")
_PATRON_NOMBRE = re.compile(r"logo-[0-9a-f]{32}\.(?:png|jpg|webp)\Z")


class ErrorAlmacenamiento(Exception):
    """Base de los errores del paquete: el mensaje es fijo y apto para mostrar."""

    mensaje = "No se pudo completar la operación con el almacenamiento"

    def __init__(self, mensaje: str | None = None):
        super().__init__(mensaje or self.mensaje)


class TipoNoPermitido(ErrorAlmacenamiento):
    mensaje = "El archivo debe ser una imagen PNG, JPG o WebP"


class ArchivoDemasiadoGrande(ErrorAlmacenamiento):
    mensaje = "El archivo supera el máximo de 1 MB"


class LogoInvalido(ErrorAlmacenamiento):
    """El archivo tiene firma de imagen pero no se puede publicar (corrupto, con datos de más, no decodifica)."""

    mensaje = "No se pudo procesar el logo."


class LogoNoEntra(LogoInvalido):
    """La copia re-codificada supera el tope aunque se bajó la calidad y las dimensiones (no es el tamaño del archivo
    que subió la persona, que ya se validó)."""

    mensaje = ImagenNoEntra.mensaje


class LogoDemasiadoGrandeEnPixeles(LogoInvalido):
    mensaje = "El logo no puede superar 4096 x 4096 píxeles."


class LogoOcupado(ErrorAlmacenamiento):
    """Hay otro logo convirtiéndose y no se liberó a tiempo: no se abrió la imagen ni se guardó nada."""

    mensaje = "El servicio está ocupado. Reintentá en unos segundos."


class AlmacenamientoNoDisponible(ErrorAlmacenamiento):
    mensaje = "El servicio de almacenamiento no está disponible"


class ObjetoNoEncontrado(AlmacenamientoNoDisponible):
    """El proveedor respondió 404: el objeto (o el bucket) no existe. Al borrar significa que ya no está."""

    mensaje = "El objeto no existe en el almacenamiento"


class AlmacenamientoSinRespuesta(AlmacenamientoNoDisponible):
    """Se agotó el plazo o se cortó la conexión sin respuesta: la operación pudo haberse aplicado igual.

    `ruta` es el objeto de una subida que pudo quedar guardado (None en las demás operaciones).
    """

    def __init__(self, mensaje: str | None = None, ruta: str | None = None):
        super().__init__(mensaje)
        self.ruta = ruta


class ConfiguracionAlmacenamientoInvalida(ErrorAlmacenamiento):
    mensaje = "La configuración del almacenamiento es inválida"


async def _convertir_de_a_una(funcion: Callable[..., _T], *args: Any) -> _T:
    """Corre `funcion` en un hilo, de a una por proceso: abrir una imagen grande ocupa mucha memoria.

    Quien llega mientras hay otra en curso espera en fila hasta `ESPERA_TURNO_SEG` y, si no le toca, sale de la fila con
    `LogoOcupado` sin que su imagen se abra. Cancelar el pedido saca de la fila a quien espera; una conversión que ya
    empezó no se puede detener, y hasta que termina de verdad no empieza otra.
    """
    bucle = asyncio.get_running_loop()
    empezo: asyncio.Future[None] = bucle.create_future()

    def avisar() -> None:
        if not empezo.done():
            empezo.set_result(None)

    def convertir() -> _T:
        bucle.call_soon_threadsafe(avisar)
        return funcion(*args)

    trabajo = _convertidor.submit(contextvars.copy_context().run, convertir)
    try:
        await asyncio.wait({empezo}, timeout=ESPERA_TURNO_SEG)
        # `cancel` solo puede con lo que sigue en la fila: si justo empezó, se espera su resultado.
        if not empezo.done() and trabajo.cancel():
            raise LogoOcupado
        return await asyncio.wrap_future(trabajo)
    except asyncio.CancelledError:
        trabajo.cancel()
        raise


def detectar_formato(contenido: bytes) -> str | None:
    """Devuelve `png`, `jpg` o `webp` según la firma de los primeros bytes, o None."""
    if contenido.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if contenido.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(contenido) >= 12 and contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP":
        return "webp"
    return None


def _carpeta_tenant(tenant_id: Any) -> str:
    if isinstance(tenant_id, uuid.UUID):
        return str(tenant_id)
    if isinstance(tenant_id, str):
        try:
            return str(uuid.UUID(tenant_id))
        except ValueError:
            pass
    raise ErrorAlmacenamiento("Identificador de negocio inválido")


def ruta_logo(tenant_id: Any, extension: str, id_objeto: str) -> str:
    """`<tenant_id>/logo-<id>.<ext>`; falla si el tenant no es un UUID, la extensión no es de las permitidas o el id no
    son 32 hexadecimales en minúscula."""
    if extension not in EXTENSIONES:
        raise ErrorAlmacenamiento("Extensión no permitida")
    if not isinstance(id_objeto, str) or len(id_objeto) != LARGO_ID_OBJETO or not _PATRON_ID.match(id_objeto):
        raise ErrorAlmacenamiento("Identificador de objeto inválido")
    return f"{_carpeta_tenant(tenant_id)}/logo-{id_objeto}.{extension}"


def _validar_ruta(tenant_id: Any, ruta: Any) -> str:
    """La ruta tiene que ser un logo del propio tenant (`<tenant_id>/logo-<id>.<ext>`)."""
    carpeta = _carpeta_tenant(tenant_id)
    if (
        not isinstance(ruta, str)
        or not ruta.startswith(carpeta + "/")
        or not _PATRON_NOMBRE.match(ruta[len(carpeta) + 1 :])
    ):
        raise ErrorAlmacenamiento("Ruta de logo inválida")
    return ruta


def _validar_url(url: str) -> str:
    try:
        partes = urlsplit(url or "")
        host = partes.hostname
        _ = partes.port  # valida el puerto: lanza ValueError si no es un número válido
    except ValueError:
        raise ConfiguracionAlmacenamientoInvalida("La URL de almacenamiento es inválida") from None
    if not host or partes.scheme not in ("http", "https"):
        raise ConfiguracionAlmacenamientoInvalida("La URL de almacenamiento es inválida")
    if partes.scheme == "http":
        try:
            es_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            es_loopback = host == "localhost"
        if not es_loopback:
            raise ConfiguracionAlmacenamientoInvalida("La URL de almacenamiento debe ser https")
    return url.rstrip("/")


def _fecha(valor: Any) -> float | None:
    if not isinstance(valor, str):
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def url_publica_logo(url_base: str, tenant_id: Any, ruta: Any, *, bucket: str = "logos") -> str:
    """URL pública (bucket de solo lectura) de un logo, sin red: `<base>/storage/v1/object/public/<bucket>/<ruta>`.

    La ruta tiene que ser un logo del propio tenant (`<tenant_id>/logo-<id>.<ext>`): no puede salir de la carpeta del
    tenant ni llevar query, fragmento, `..` o caracteres de control. La base no puede llevar credenciales, query ni
    fragmento. Falla con `ErrorAlmacenamiento` si algo no cumple.
    """
    base = _validar_url(url_base)
    partes = urlsplit(base)
    if partes.username or partes.password or partes.query or partes.fragment:
        raise ConfiguracionAlmacenamientoInvalida("La URL de almacenamiento es inválida")
    if not bucket or not all(c.isalnum() or c in "-_" for c in bucket):
        raise ConfiguracionAlmacenamientoInvalida("El nombre del bucket es inválido")
    return "/".join([base, "storage", "v1", "object", "public", bucket, quote(_validar_ruta(tenant_id, ruta))])


class ClienteAlmacenamiento:
    def __init__(
        self,
        url_base: str,
        clave_servicio: str,
        *,
        bucket: str = "logos",
        publico: bool = False,
        timeout: float = 10.0,
        http: httpx.AsyncClient | None = None,
    ):
        self._base = _validar_url(url_base)
        if not clave_servicio or not clave_servicio.strip():
            raise ConfiguracionAlmacenamientoInvalida("Falta la clave de servicio de almacenamiento")
        if not bucket or not all(c.isalnum() or c in "-_" for c in bucket):
            raise ConfiguracionAlmacenamientoInvalida("El nombre del bucket es inválido")
        if timeout <= 0:
            raise ConfiguracionAlmacenamientoInvalida("El timeout debe ser positivo")
        self._bucket = bucket
        self._publico = publico
        self._plazo_total = timeout
        self._cabeceras = {"Authorization": f"Bearer {clave_servicio}", "apikey": clave_servicio}
        self._http = http or httpx.AsyncClient(timeout=timeout, transport=transporte_seguro_para(self._base))

    def __repr__(self) -> str:
        return f"ClienteAlmacenamiento(bucket={self._bucket!r})"

    async def cerrar(self) -> None:
        await self._http.aclose()

    def _url(self, *partes: str) -> str:
        return "/".join([self._base, "storage", "v1", *partes])

    async def _pedir(self, metodo: str, url: str, **kw: Any) -> httpx.Response:
        extra = kw.pop("headers", {})
        try:
            # httpx fija el plazo por operación, no el total: wait_for acota la duración completa del pedido.
            r = await asyncio.wait_for(
                self._http.request(metodo, url, headers={**self._cabeceras, **extra}, **kw), self._plazo_total
            )
        except asyncio.TimeoutError:  # noqa: UP041 - en Python 3.10 no es el TimeoutError builtin
            _log.warning("El almacenamiento superó el plazo total")
            raise AlmacenamientoSinRespuesta from None
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as e:
            _log.warning("Falla de red con el almacenamiento (%s)", type(e).__name__)
            raise AlmacenamientoSinRespuesta from None
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            _log.warning("Falla de red con el almacenamiento (%s)", type(e).__name__)
            raise AlmacenamientoNoDisponible from None
        if not r.is_success:
            _log.warning("El almacenamiento respondió %s", r.status_code)
            if r.status_code == 404:
                raise ObjetoNoEncontrado
            raise AlmacenamientoNoDisponible
        return r

    async def subir(
        self,
        tenant_id: Any,
        contenido: bytes,
        *,
        content_type_declarado: str | None = None,
        nombre_original: str | None = None,
    ) -> str:
        """Sube el logo con un nombre nuevo y devuelve su ruta. No borra nada: lo anterior se limpia aparte.

        Lo que se guarda es la imagen re-codificada, sin metadatos (`LogoInvalido` si no se puede procesar).
        Se convierte de a una por proceso: `LogoOcupado` si el turno no se libera a tiempo.

        `content_type_declarado` y `nombre_original` se ignoran a propósito. Si no hay respuesta (plazo agotado o
        conexión cortada) levanta `AlmacenamientoSinRespuesta` con la `ruta` que pudo quedar guardada.
        """
        del content_type_declarado, nombre_original
        carpeta = _carpeta_tenant(tenant_id)
        if len(contenido) > TAMANO_MAXIMO_BYTES:
            raise ArchivoDemasiadoGrande
        ext = detectar_formato(contenido)
        if ext is None:
            raise TipoNoPermitido
        try:
            contenido = await _convertir_de_a_una(reencodificar_logo, contenido, ext, TAMANO_MAXIMO_BYTES)
        except ImagenDemasiadoGrande:
            raise LogoDemasiadoGrandeEnPixeles from None
        except ImagenNoEntra:
            raise LogoNoEntra from None
        except ImagenInvalida:
            raise LogoInvalido from None
        ruta = ruta_logo(carpeta, ext, uuid.uuid4().hex)
        try:
            await self._pedir(
                "POST",
                self._url("object", self._bucket, quote(ruta)),
                content=contenido,
                headers={"Content-Type": _MIME[ext]},
            )
        except AlmacenamientoSinRespuesta as e:
            e.ruta = ruta
            raise
        return ruta

    async def _borrar_rutas(self, rutas: list[str]) -> None:
        if rutas:
            await self._pedir("DELETE", self._url("object", self._bucket), json={"prefixes": rutas})

    async def existe_bucket(self) -> bool:
        """True si el bucket configurado existe; False si el proveedor responde 404. Otra falla lanza."""
        try:
            await self._pedir("GET", self._url("bucket", self._bucket))
        except ObjetoNoEncontrado:
            return False
        return True

    async def borrar_ruta(self, tenant_id: Any, ruta: str) -> None:
        """Borra un objeto concreto del logo del negocio (su ruta tiene que ser de ese negocio)."""
        await self._borrar_rutas([_validar_ruta(tenant_id, ruta)])

    async def borrar_anteriores(
        self,
        tenant_id: Any,
        vigente: str | None,
        *,
        gracia_seg: float = GRACIA_LIMPIEZA_SEG,
        ahora: datetime | None = None,
    ) -> list[str]:
        """Borra los logos del negocio que no son `vigente` y tienen más de `gracia_seg` de antigüedad.

        La gracia protege a una subida en curso: su objeto ya está en Storage pero su ruta todavía no se guardó.
        Un objeto sin fecha legible se conserva. Devuelve las rutas borradas.
        """
        carpeta = _carpeta_tenant(tenant_id)
        if vigente is not None:
            _validar_ruta(carpeta, vigente)
        r = await self._pedir(
            "POST",
            self._url("object", "list", self._bucket),
            json={"prefix": carpeta, "limit": 100, "offset": 0},
        )
        try:
            objetos = r.json()
            if not isinstance(objetos, list):
                raise TypeError
        except (ValueError, TypeError):
            raise AlmacenamientoNoDisponible from None
        limite = (ahora or datetime.now(timezone.utc)).timestamp() - gracia_seg  # noqa: UP017 - Python 3.10
        a_borrar: list[str] = []
        for o in objetos:
            nombre = o.get("name") if isinstance(o, dict) else None
            if not isinstance(nombre, str) or not _PATRON_NOMBRE.match(nombre):
                continue
            ruta = f"{carpeta}/{nombre}"
            if ruta == vigente:
                continue
            creado = _fecha(o.get("created_at"))
            if creado is not None and creado <= limite:
                a_borrar.append(ruta)
        await self._borrar_rutas(a_borrar)
        return a_borrar

    async def url_publica_o_firmada(self, tenant_id: Any, ruta: str, *, expira_seg: int = 3600) -> str:
        ruta = _validar_ruta(tenant_id, ruta)
        if self._publico:
            return self._url("object", "public", self._bucket, quote(ruta))
        r = await self._pedir(
            "POST", self._url("object", "sign", self._bucket, quote(ruta)), json={"expiresIn": expira_seg}
        )
        try:
            firmada = r.json()["signedURL"]
        except (ValueError, KeyError, TypeError):
            raise AlmacenamientoNoDisponible from None
        if not isinstance(firmada, str) or not firmada.startswith("/"):
            raise AlmacenamientoNoDisponible
        return self._url() + firmada
