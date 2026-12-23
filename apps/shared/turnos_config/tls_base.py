"""TLS obligatorio en la conexión a la base.

Cada servicio valida su `*_DATABASE_URL` al arrancar con `exigir_tls_en_dsn`. Una URL sin `sslmode` (el defecto de
libpq/asyncpg es `prefer`, que degrada a texto plano) o con un modo que no exige TLS impide arrancar. La única
excepción es `PERMITIR_DB_SIN_TLS_SOLO_DESARROLLO=1`, para la base local, y se rechaza en producción.

Con el pooler de Supabase el valor del despliegue es `sslmode=require`: cifra la conexión pero no verifica el
certificado. `verify-full` exigiría entregar a cada servicio el certificado de la autoridad de Supabase
(`sslrootcert`), que hoy no se distribuye.
"""

from collections.abc import Mapping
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


def exigir_tls_en_dsn(dsn: str, nombre: str, entorno: Mapping[str, str]) -> str:
    """Devuelve `dsn` si exige TLS (o si rige la excepción de desarrollo); si no, `ConfigInvalida` sin la URL."""
    if (entorno.get(VARIABLE_EXCEPCION) or "") == "1" and es_produccion(entorno):
        raise ConfigInvalida(f"{VARIABLE_EXCEPCION} no se admite en producción: {nombre} debe usar sslmode=require")
    if (entorno.get(VARIABLE_EXCEPCION) or "") == "1":
        return dsn
    if not _exige_tls(dsn):
        raise ConfigInvalida(f"{nombre} debe exigir TLS: agregá sslmode=require (o verify-full) a la URL de la base")
    return dsn
