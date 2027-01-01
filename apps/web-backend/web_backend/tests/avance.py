"""Para las pruebas de concurrencia: avanzar hasta un estado que se puede mirar, sin plazos que midan cuánto tarda la
máquina."""

import asyncio
from collections.abc import Callable

# No mide nada: solo evita que una prueba quede colgada.
CORTE_SI_SE_CUELGA_SEG = 60


def en_fila(app) -> int:
    """Pedidos que esperan un lugar de su IP. La entrada en la fila no tiene un evento que se pueda esperar."""
    return sum(len(fila) for fila in app.state.pedidos_simultaneos._filas.values())


async def esperar_bloqueada(db, conn, tarea: asyncio.Task) -> None:
    """Hasta que la base muestre a `conn` esperando un bloqueo. Si `tarea` termina antes, no hubo concurrencia."""

    async def mirar():
        consulta = "select wait_event_type from pg_stat_activity where pid = $1"
        while await db.fetchval(consulta, conn.get_server_pid()) != "Lock":
            assert not tarea.done(), "la segunda sentencia no llegó a esperar a la primera"
            await asyncio.sleep(0.02)

    await asyncio.wait_for(mirar(), CORTE_SI_SE_CUELGA_SEG)


async def hasta_que(condicion: Callable[[], bool]) -> None:
    """Da vueltas al bucle de eventos hasta que `condicion` se cumpla."""

    async def mirar():
        while not condicion():  # noqa: ASYNC110 - lo que se mira no avisa con un evento
            await asyncio.sleep(0)

    await asyncio.wait_for(mirar(), CORTE_SI_SE_CUELGA_SEG)
