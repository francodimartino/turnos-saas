"""Una sola instancia de cada Cron Job a la vez (ARCHITECTURE.md §6.1).

Render puede lanzar una corrida mientras la anterior sigue viva (una que se demora más que el intervalo, o un
reinicio manual). Cada job toma un candado de Postgres al empezar: si otra instancia ya lo tiene, la segunda sale
limpia (código 0) sin tocar nada.

El candado es `pg_try_advisory_xact_lock`, de transacción, y no `pg_try_advisory_lock`, de sesión: los jobs se
conectan por el pooler de Supabase en modo transacción, donde dos clientes pueden compartir la misma conexión real y
un candado de sesión quedaría tomado en una conexión que ya no es de nadie. El de transacción vive en una
transacción abierta durante toda la corrida, en una conexión del pool que se retiene hasta el final: se libera al
terminar, si el job falla y también si el proceso muere (la base deshace la transacción al perder al cliente). El
resto de la corrida usa otras conexiones del pool, no esta.

`pg_try_advisory_xact_lock` es una función de `pg_catalog` ejecutable por cualquier rol: `scheduler_job` y
`purge_job` (sin grants sobre tablas) pueden usarla.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

SQL_CANDADO = "select pg_try_advisory_xact_lock(hashtextextended($1, 0))"


def clave_candado(job: str) -> str:
    """Clave del candado de un job: distinta por job, igual en todas sus instancias."""
    return f"job:{job}"


@asynccontextmanager
async def instancia_unica(pool: Any, job: str) -> AsyncIterator[bool]:
    """Toma el candado del `job` sin esperar y lo conserva mientras dure el bloque.

    Devuelve `True` si esta instancia es la única; `False` si ya hay otra corriendo (el bloque no debe hacer nada).
    Si no se puede consultar la base, el error sube: no se sabe si hay otra instancia, y el job falla visible.
    """
    async with pool.acquire() as conn, conn.transaction():
        yield bool(await conn.fetchval(SQL_CANDADO, clave_candado(job)))
