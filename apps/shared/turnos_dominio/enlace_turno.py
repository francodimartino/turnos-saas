"""El enlace privado de un turno: emitirlo, revocarlo y verificarlo (ARCHITECTURE.md §2.12).

El token tiene 256 bits aleatorios y solo se devuelve al emitirlo; la base guarda su SHA-256 (`enlaces_turno`). La
clave y la huella son las de los enlaces de un aviso de hueco (`turnos_dominio.lista_espera`). Un enlace vence como
máximo cuando empieza el turno (si el turno se mueve, lo sigue la base) y se revoca solo al cancelarlo o unir fichas.

Quién usa cada cosa lo fijan los permisos de la base: el panel emite y revoca (`dashboard_service`, que no puede leer
el hash) y la web de reservas verifica (`web_reservas`). Ninguna función registra auditoría: la hace quien las llama.
Sin FastAPI. Orden de bloqueo: ficha, turno y después enlace.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from turnos_dominio.lista_espera import (
    PATRON_CLAVE_DE_ENLACE,
    generar_clave_de_enlace,
    huella_de_clave_de_enlace,
)

# Sin `$4`, vence al empezar el turno. El negocio y los estados en que se puede crear los controla la base.
SQL_EMITIR = """
insert into public.enlaces_turno (tenant_id, booking_id, token_hash, vence_at)
values ($1, $2, $3, coalesce($4::timestamptz,
        (select lower(time_range) from public.bookings where tenant_id = $1 and id = $2)))
returning id
"""

SQL_REVOCAR = """
update public.enlaces_turno set revocado_at = now()
where tenant_id = $1 and booking_id = $2 and revocado_at is null
returning id
"""

# Todo lo que hace que un enlace no sirva se mira en la misma sentencia: inexistente, revocado, vencido, de otro
# negocio, de un turno que empezó o no está vigente, o de una ficha anonimizada dan lo mismo (ninguna fila) y cuestan
# lo mismo. `$3` es el instante actual.
SQL_ENLACE_VIGENTE = """
select b.id as booking_id, b.end_customer_id
from public.enlaces_turno e
join public.bookings b on b.tenant_id = e.tenant_id and b.id = e.booking_id
join public.end_customers c on c.tenant_id = b.tenant_id and c.id = b.end_customer_id
where e.tenant_id = $1 and e.token_hash = $2 and e.revocado_at is null and e.vence_at > $3::timestamptz
  and lower(b.time_range) > $3::timestamptz and b.status in ('pending', 'confirmed') and c.deleted_at is null
"""  # noqa: S105 - es SQL, no una credencial


@dataclass(frozen=True)
class EnlaceVigente:
    booking_id: uuid.UUID
    end_customer_id: uuid.UUID


async def emitir_enlace(
    conn: Any, *, tenant_id: uuid.UUID, booking_id: uuid.UUID, vence_at: datetime | None = None
) -> str:
    """Crea un enlace para el turno y devuelve el token, que no se puede volver a leer.

    La base rechaza un turno inexistente o no vigente, una ficha anonimizada y un vencimiento pasado o posterior al
    inicio del turno.
    """
    token = generar_clave_de_enlace()
    await conn.fetchval(SQL_EMITIR, tenant_id, booking_id, huella_de_clave_de_enlace(token), vence_at)
    return token


async def revocar_enlaces(conn: Any, *, tenant_id: uuid.UUID, booking_id: uuid.UUID) -> int:
    """Revoca los enlaces vigentes del turno y devuelve cuántos eran."""
    return len(await conn.fetch(SQL_REVOCAR, tenant_id, booking_id))


async def buscar_enlace_vigente(
    conn: Any, *, tenant_id: uuid.UUID, token: str, ahora: datetime
) -> EnlaceVigente | None:
    """El turno del enlace, o `None` si el enlace no sirve por el motivo que sea. No escribe nada.

    Un token sin la forma de un token se busca igual (con la huella de la cadena vacía), así cuesta lo mismo.
    """
    huella = huella_de_clave_de_enlace(token if PATRON_CLAVE_DE_ENLACE.fullmatch(token) else "")
    fila = await conn.fetchrow(SQL_ENLACE_VIGENTE, tenant_id, huella, ahora)
    return None if fila is None else EnlaceVigente(fila["booking_id"], fila["end_customer_id"])
