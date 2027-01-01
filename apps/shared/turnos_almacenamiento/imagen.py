"""Validación de estructura y re-codificación del logo antes de publicarlo.

Un logo que llega al bucket público lo decodifica el navegador de cada visitante de la web del negocio. Por eso no se
publica lo que subió la persona sino una copia nueva:

- Se rechaza lo que declara más de `LADO_MAXIMO_PX` de ancho o de alto (se lee del encabezado, sin decodificar) y lo que
  trae datos después del fin de la imagen (`IEND` en PNG, `EOI` en JPG, el tamaño del contenedor RIFF en WebP).
- Se decodifica completa (una imagen truncada o corrupta falla acá) y se vuelve a codificar en el mismo formato, así que
  no sobrevive ningún bloque que no sea de píxeles: EXIF (con la ubicación GPS de una foto de celular), XMP,
  comentarios, perfil de color ni datos pegados al final. La orientación del EXIF se aplica antes de descartarlo.

La decodificación es CPU pura y bloqueante: `reencodificar_logo` es sincrónica y el cliente la corre en un hilo, de a
una por proceso porque una imagen grande ocupa mucha memoria al abrirla.
"""

import io
import struct
import warnings

from PIL import Image, ImageOps

LADO_MAXIMO_PX = 2048  # abrir la imagen cuesta memoria según sus píxeles; el panel achica antes lo que mide más
_FIRMA_PNG = b"\x89PNG\r\n\x1a\n"
# Marcadores JPEG SOFn (el encabezado con las dimensiones), sin DHT (C4), JPG (C8) ni DAC (CC).
_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


class ImagenInvalida(Exception):
    """La imagen no se puede publicar. El mensaje es fijo y no refleja nada de lo recibido."""

    mensaje = "No se pudo procesar el logo."

    def __init__(self, mensaje: str | None = None):
        super().__init__(mensaje or self.mensaje)


class ImagenDemasiadoGrande(ImagenInvalida):
    mensaje = f"El logo no puede superar {LADO_MAXIMO_PX} x {LADO_MAXIMO_PX} píxeles."


class ImagenNoEntra(ImagenInvalida):
    mensaje = (
        "No se pudo reducir el logo por debajo del tamaño máximo sin perder demasiada calidad. "
        "Probá con una imagen más simple."
    )


_CALIDAD_MINIMA = 50
_LADO_MINIMO_PX = 64


def _verificar_lado(ancho: int, alto: int) -> None:
    if ancho <= 0 or alto <= 0:
        raise ImagenInvalida
    if ancho > LADO_MAXIMO_PX or alto > LADO_MAXIMO_PX:
        raise ImagenDemasiadoGrande


def _revisar_png(datos: bytes) -> None:
    """Recorre los chunks: IHDR primero (con las dimensiones) e IEND al final, sin nada después."""
    pos = len(_FIRMA_PNG)
    primero = True
    while True:
        if pos + 8 > len(datos):
            raise ImagenInvalida
        largo, tipo = struct.unpack(">I4s", datos[pos : pos + 8])
        fin = pos + 8 + largo + 4
        if fin > len(datos):
            raise ImagenInvalida
        if primero:
            if tipo != b"IHDR" or largo != 13:
                raise ImagenInvalida
            _verificar_lado(*struct.unpack(">II", datos[pos + 8 : pos + 16]))
            primero = False
        if tipo == b"IEND":
            if fin != len(datos):
                raise ImagenInvalida
            return
        pos = fin


def _revisar_jpg(datos: bytes) -> None:
    """Recorre los segmentos hasta EOI: toma las dimensiones del SOF y exige que EOI sea el último byte."""
    n = len(datos)
    pos = 2  # tras SOI
    visto_sof = False
    while True:
        if pos + 2 > n or datos[pos] != 0xFF:
            raise ImagenInvalida
        marcador = datos[pos + 1]
        if marcador == 0xFF:  # relleno
            pos += 1
            continue
        if marcador == 0xD9:  # EOI
            if not visto_sof or pos + 2 != n:
                raise ImagenInvalida
            return
        if marcador in (0x01, *range(0xD0, 0xD8)):  # sin largo
            pos += 2
            continue
        if pos + 4 > n:
            raise ImagenInvalida
        largo = struct.unpack(">H", datos[pos + 2 : pos + 4])[0]
        if largo < 2 or pos + 2 + largo > n:
            raise ImagenInvalida
        if marcador in _SOF:
            if largo < 8:
                raise ImagenInvalida
            alto, ancho = struct.unpack(">HH", datos[pos + 5 : pos + 9])
            _verificar_lado(ancho, alto)
            visto_sof = True
        pos += 2 + largo
        if marcador == 0xDA:  # SOS: sigue la data de entropía hasta el próximo marcador que no sea 00 ni RSTn
            while True:
                pos = datos.find(b"\xff", pos)
                if pos == -1 or pos + 2 > n:
                    raise ImagenInvalida
                siguiente = datos[pos + 1]
                if siguiente == 0x00 or 0xD0 <= siguiente <= 0xD7 or siguiente == 0xFF:
                    pos += 1 if siguiente == 0xFF else 2
                    continue
                break


def _revisar_webp(datos: bytes) -> None:
    """El tamaño del contenedor RIFF tiene que cubrir exactamente el archivo (sin nada pegado al final)."""
    if len(datos) < 12:
        raise ImagenInvalida
    tamano = struct.unpack("<I", datos[4:8])[0]
    if tamano + 8 != len(datos):
        raise ImagenInvalida


def _codificar(imagen: Image.Image, formato: str, calidad: int) -> bytes:
    salida = io.BytesIO()
    if formato == "png":
        imagen.save(salida, format="PNG", optimize=True)
    elif formato == "jpg":
        if imagen.mode not in ("RGB", "L"):
            imagen = imagen.convert("RGB")
        imagen.save(salida, format="JPEG", quality=calidad, optimize=True)
    else:
        imagen.save(salida, format="WEBP", quality=calidad)
    return salida.getvalue()


def reencodificar_logo(contenido: bytes, formato: str, max_bytes: int | None = None) -> bytes:
    """Valida la estructura y devuelve la imagen re-codificada, sin metadatos, en el mismo formato.

    `formato` es `png`, `jpg` o `webp` (el que detectó `detectar_formato`). Si `max_bytes` está y la copia lo supera
    (re-codificar puede agrandar un archivo), baja la calidad (JPG y WebP) y después las dimensiones hasta que entre;
    si ni así entra, lanza `ImagenNoEntra`. Lanza `ImagenInvalida` (o `ImagenDemasiadoGrande`) si la imagen no se puede
    publicar.
    """
    revisar = {"png": _revisar_png, "jpg": _revisar_jpg, "webp": _revisar_webp}.get(formato)
    if revisar is None:
        raise ImagenInvalida
    revisar(contenido)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            imagen: Image.Image = Image.open(io.BytesIO(contenido))
            _verificar_lado(*imagen.size)
            imagen.load()
            # En el mismo objeto: si no, Pillow arma una segunda copia de los píxeles aunque no haya nada que girar.
            ImageOps.exif_transpose(imagen, in_place=True)
            if formato == "webp":
                # El decodificador de WebP retiene sus búferes mientras viva la imagen abierta: con una copia de los
                # píxeles se sueltan antes de codificar.
                imagen = imagen.copy()
        _verificar_lado(*imagen.size)
        if imagen.mode.startswith("I"):
            # Gris de 16 bits (`I;16`, `I`): convert("RGB") recortaría cada valor a 255 y la imagen quedaría casi
            # blanca; se escala a 8 bits (valor / 256) antes de seguir.
            transparencia = imagen.info.get("transparency")
            imagen = imagen.point(lambda v: v * (1 / 256)).convert("L")
            if isinstance(transparencia, int):
                imagen.info["transparency"] = min(255, transparencia // 256)
        if "transparency" in imagen.info:
            # La transparencia de un PNG (tRNS) vive en `info` y no en los píxeles: se pasa a un canal alfa antes de
            # vaciar `info`, en cualquier modo (P, L, RGB o 1).
            imagen = imagen.convert("RGBA")
        elif imagen.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            imagen = imagen.convert("RGBA" if "A" in imagen.getbands() else "RGB")
        imagen.info = {}  # nada de EXIF, XMP, comentarios ni perfil de color
        calidad = 90
        resultado = _codificar(imagen, formato, calidad)
        while max_bytes is not None and len(resultado) > max_bytes:
            if formato != "png" and calidad > _CALIDAD_MINIMA:
                calidad -= 15
            else:
                ancho, alto = imagen.size
                if min(ancho, alto) <= _LADO_MINIMO_PX:
                    raise ImagenNoEntra
                imagen = imagen.resize((max(1, ancho * 3 // 4), max(1, alto * 3 // 4)), Image.Resampling.LANCZOS)
            resultado = _codificar(imagen, formato, calidad)
    except ImagenInvalida:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImagenDemasiadoGrande from None
    except Exception:  # noqa: BLE001 - Pillow levanta OSError, SyntaxError, ValueError, Warning...: todas son "no sirve"
        raise ImagenInvalida from None
    return resultado
