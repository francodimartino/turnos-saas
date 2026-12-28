"""Imágenes de prueba reales para los tests de quien sube un logo (solo para tests, no se importa en producción).

`subir` valida la estructura y re-codifica la imagen, así que un PNG de relleno ya no pasa: estas funciones arman
imágenes que Pillow decodifica de verdad.
"""

import io
import struct
import zlib

from PIL import Image


def imagen_png(ancho: int = 8, alto: int = 8, color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    salida = io.BytesIO()
    Image.new("RGB", (ancho, alto), color).save(salida, format="PNG")
    return salida.getvalue()


def imagen_jpg(ancho: int = 8, alto: int = 8, *, exif: bytes | None = None) -> bytes:
    salida = io.BytesIO()
    extra = {"exif": exif} if exif else {}
    Image.new("RGB", (ancho, alto), (30, 200, 30)).save(salida, format="JPEG", **extra)
    return salida.getvalue()


def imagen_webp(ancho: int = 8, alto: int = 8) -> bytes:
    salida = io.BytesIO()
    Image.new("RGB", (ancho, alto), (30, 30, 200)).save(salida, format="WEBP")
    return salida.getvalue()


def exif_con_gps() -> bytes:
    """Un bloque EXIF con marca del equipo y `GPSLatitude`, como el que deja un celular."""
    exif = Image.Exif()
    exif[0x010F] = "Celular de prueba"  # Make
    gps = exif.get_ifd(0x8825)
    gps[1] = "S"  # GPSLatitudeRef
    gps[2] = (34.0, 36.0, 12.0)  # GPSLatitude
    gps[3] = "W"
    gps[4] = (58.0, 22.0, 54.0)
    return exif.tobytes()


def png_que_declara(ancho: int, alto: int) -> bytes:
    """Un PNG mínimo cuyo encabezado declara estas dimensiones, sin los datos de píxeles que corresponderían."""

    def chunk(tipo: bytes, datos: bytes) -> bytes:
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))

    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00")) + chunk(b"IEND", b"")


def imagen_png_de_tamano(bytes_exactos: int) -> bytes:
    """PNG válido que mide exactamente `bytes_exactos`: un chunk auxiliar privado de relleno antes de IEND."""
    base = imagen_png()
    iend = base[-12:]
    cuerpo = base[:-12]
    relleno = bytes_exactos - len(base) - 12  # 12 = largo + tipo + CRC del chunk de relleno
    if relleno < 0:
        raise ValueError("el tamaño pedido es menor que la imagen base")
    tipo = b"prVt"
    datos = b"\x00" * relleno
    chunk = struct.pack(">I", relleno) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))
    return cuerpo + chunk + iend
