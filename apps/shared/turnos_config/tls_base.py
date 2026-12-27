"""TLS obligatorio en la conexión a la base.

Cada servicio valida su `*_DATABASE_URL` al arrancar con `exigir_tls_en_dsn`. Una URL sin `sslmode` (el defecto de
libpq/asyncpg es `prefer`, que degrada a texto plano) o con un modo que no exige TLS impide arrancar. La única
excepción es `PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO=1`, para la base local, y se rechaza en producción.

En producción no alcanza con cifrar: `sslmode=require` no valida el certificado del servidor, así que quien se
interponga en el camino hacia la base presenta el suyo y lee o altera todo el tráfico. Allí la URL debe llevar
`sslmode=verify-full` y `sslrootcert=<ruta>` a un archivo existente con la CA de Supabase (se baja del panel del
proyecto, Database > SSL). En desarrollo y en los tests siguen valiendo los modos con TLS de `MODOS_CON_TLS`.
"""

from collections.abc import Mapping
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from .parsers import ConfigInvalida

VARIABLE_EXCEPCION = "PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO"
MODOS_CON_TLS = frozenset({"require", "verify-ca", "verify-full"})


def es_produccion(entorno: Mapping[str, str]) -> bool:
    """Criterio único de "producción" del producto, compartido por toda excepción solo de desarrollo.

    Render define `RENDER`; `CALENDAR_OAUTH_ENTORNO=produccion` es la marca explícita del producto."""
    return (
        bool((entorno.get("RENDER") or "").strip())
        or (entorno.get("CALENDAR_OAUTH_ENTORNO") or "").strip() == "produccion"
    )


def _exige_tls(dsn: str) -> bool:
    try:
        consulta = urlsplit(dsn).query
        pares = parse_qsl(consulta, keep_blank_values=True)
    except ValueError:
        return False
    claves = [clave for clave, _ in pares]
    # `ssl=` es un alias de asyncpg: con los dos presentes no se sabe cuál manda.
    if claves.count("sslmode") != 1 or "ssl" in claves:
        return False
    return dict(pares)["sslmode"] in MODOS_CON_TLS


def _verifica_certificado(dsn: str) -> bool:
    """`verify-full` con un `sslrootcert` que apunta a un archivo existente."""
    try:
        pares = parse_qsl(urlsplit(dsn).query, keep_blank_values=True)
    except ValueError:
        return False
    claves = [clave for clave, _ in pares]
    datos = dict(pares)
    if claves.count("sslmode") != 1 or claves.count("sslrootcert") != 1:
        return False
    ruta = datos["sslrootcert"].strip()
    return datos["sslmode"] == "verify-full" and bool(ruta) and Path(ruta).is_file()


def exigir_tls_en_dsn(dsn: str, nombre: str, entorno: Mapping[str, str], *, verificar_certificado: bool = False) -> str:
    """Devuelve `dsn` si exige TLS (o si rige la excepción de desarrollo); si no, `ConfigInvalida` sin la URL.

    En producción siempre se verifica el certificado; `verificar_certificado=True` lo exige también fuera de ella
    (los scripts operativos apuntan siempre a la base real)."""
    if (entorno.get(VARIABLE_EXCEPCION) or "") == "1" and es_produccion(entorno):
        raise ConfigInvalida(f"{VARIABLE_EXCEPCION} no se admite en producción: {nombre} debe usar sslmode=require")
    if (entorno.get(VARIABLE_EXCEPCION) or "") == "1" and not verificar_certificado:
        return dsn
    if not _exige_tls(dsn):
        raise ConfigInvalida(f"{nombre} debe exigir TLS: agregá sslmode=require (o verify-full) a la URL de la base")
    if (verificar_certificado or es_produccion(entorno)) and not _verifica_certificado(dsn):
        raise ConfigInvalida(
            f"{nombre} debe verificar el certificado en producción: usá sslmode=verify-full y "
            "sslrootcert=<ruta a la CA de Supabase, que debe existir>"
        )
    return dsn
