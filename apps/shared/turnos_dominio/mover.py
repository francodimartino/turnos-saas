"""Mover un turno propio: la secuencia mover, revalidar y deshacer, y los horarios donde se lo puede mover.

Una sola regla para la web y el bot (ARCHITECTURE.md §2.6 y §2.12):

  mover_revalidando     mueve (política de `cambios.mover_turno_cliente`), revalida que el horario nuevo sea de los que
                        se ofrecen y, si ya no lo es, deshace lo que escribió el dominio y levanta `HorarioOcupado`
  horarios_para_mover   los horarios libres del profesional del turno donde se lo puede mover
  alternativas_para_mover  los horarios cercanos al que se quiso y estaba ocupado

La política (plazo, turno vigente, cambio pendiente, pasado, anticipación, choque) es de `turnos_dominio.cambios`; este
módulo no la repite: la llama. La revalidación va después de ella para que sus errores no queden tapados, y en la misma
transacción, dentro de un savepoint: entre elegir un horario y confirmarlo pudo aparecer un bloqueo, cambiar la agenda o
darse de baja el profesional o el servicio (`horario_libre` mira todo eso). Si el horario ya no sirve se vuelve atrás el
cambio, su auditoría y los avisos de los pendientes vencidos que había liberado.

El turno se busca siempre por negocio y por la persona: uno ajeno, de otro negocio o inexistente es `TurnoNoEncontrado`.
El profesional y el servicio salen del turno, nunca del pedido. Sin FastAPI ni ningún canal: cada uno traduce los
errores a su respuesta.
"""

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from turnos_dominio.asignacion import Alternativas, buscar_alternativas
from turnos_dominio.cambios import (
    CambioYaPendiente,
    CanalDelCambio,
    HorarioOcupado,
    TurnoMovido,
    TurnoNoEncontrado,
    anticipacion_minima_minutos,
    exigir_en_plazo,
    exigir_modificable,
    exigir_tope_de_movimientos,
    mover_turno_cliente,
)
from turnos_dominio.consulta import calcular_huecos, horario_libre
from turnos_dominio.huecos import Ventana

UTC = timezone.utc  # noqa: UP017

SAVEPOINT_REVALIDAR = "confirmar_mover"

# El turno propio que se quiere mover, con lo que hace falta para ofrecerle horarios: el profesional y el servicio (los
# del turno, nunca los del pedido), su horario y su estado. Filtra por la persona: uno ajeno no se distingue de uno
# inexistente. `$4` es el instante actual: si hay un cambio de horario esperando al negocio que no venció.
SQL_TURNO_PARA_MOVER = """
select b.status, b.service_id, b.professional_id,
       lower(b.time_range) as inicio, upper(b.time_range) as fin, b.pending_expires_at,
       b.movimientos_cliente,
       (b.starts_at_propuesto is not null and b.cambio_pendiente_expira_at > $4::timestamptz) as cambio_pendiente
from public.bookings b
where b.tenant_id = $1 and b.id = $2 and b.end_customer_id = $3
"""


def minutos_de(duracion: timedelta) -> int:
    """Lo que dura un turno en minutos enteros: mover conserva la duración, que puede no ser la actual del servicio."""
    return int(duracion.total_seconds() // 60)


async def _turno_para_mover(
    conn: Any, tenant_id: uuid.UUID, end_customer_id: uuid.UUID, booking_id: uuid.UUID, ahora: datetime
) -> Any:
    fila = await conn.fetchrow(SQL_TURNO_PARA_MOVER, tenant_id, booking_id, end_customer_id, ahora)
    if fila is None:
        raise TurnoNoEncontrado(str(booking_id))
    return fila


async def huecos_de_movimiento(
    conn: Any,
    *,
    profesional_id: uuid.UUID,
    servicio_id: uuid.UUID,
    booking_id: uuid.UUID,
    inicio: datetime,
    fin: datetime,
    rango: Ventana,
    no_antes_de: datetime,
) -> list[Ventana]:
    """Los huecos donde se puede mover el turno `[inicio, fin)`: él no cuenta como ocupado y su horario no se ofrece.

    Cada hueco dura lo que dura el turno. Es la lista que ofrecen la web y el bot.
    """
    libres = await calcular_huecos(
        conn,
        profesional_id,
        servicio_id,
        rango,
        no_antes_de=no_antes_de,
        excluir_turno=booking_id,
        duracion_minutos=minutos_de(fin - inicio),
    )
    return [h for h in libres if h.inicio != inicio]


async def mover_revalidando(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    nuevo_inicio: datetime,
    canal: CanalDelCambio,
    ahora: datetime | None = None,
) -> TurnoMovido:
    """Mueve el turno solo si `nuevo_inicio` sigue siendo uno de los horarios que se ofrecen; si no, no escribe nada.

    Errores: los de `mover_turno_cliente` y, si el horario ya no está libre (agenda, bloqueo, grilla, profesional o
    servicio inactivos), `HorarioOcupado`. Una falla de base que nadie traduce sigue de largo: el canal descarta la
    transacción entera.
    """
    ahora = ahora or datetime.now(UTC)
    await conn.execute(f"savepoint {SAVEPOINT_REVALIDAR}")
    fila = await _turno_para_mover(conn, tenant_id, end_customer_id, booking_id, ahora)
    # Un error de la política sale tal cual: el dominio ya deshizo lo suyo en su propio savepoint.
    movido = await mover_turno_cliente(
        conn,
        tenant_id=tenant_id,
        end_customer_id=end_customer_id,
        booking_id=booking_id,
        nuevo_inicio=nuevo_inicio,
        canal=canal,
        ahora=ahora,
    )
    minutos = await anticipacion_minima_minutos(conn, tenant_id)
    # Con el turno ya bloqueado se relee quién lo atiende: el negocio lo pudo pasar a otra persona mientras se esperaba.
    fila = await _turno_para_mover(conn, tenant_id, end_customer_id, booking_id, ahora)
    libre = await horario_libre(
        conn,
        profesional_id=fila["professional_id"],
        servicio_id=fila["service_id"],
        inicio=nuevo_inicio,
        duracion_minutos=minutos_de(fila["fin"] - fila["inicio"]),
        no_antes_de=ahora + timedelta(minutes=minutos),
        excluir_turno=booking_id,
    )
    if not libre:  # el dominio ya escribió el cambio, su auditoría y los avisos de los liberados: se vuelve atrás todo
        await conn.execute(f"rollback to savepoint {SAVEPOINT_REVALIDAR}")
        await conn.execute(f"release savepoint {SAVEPOINT_REVALIDAR}")
        raise HorarioOcupado(str(booking_id))
    await conn.execute(f"release savepoint {SAVEPOINT_REVALIDAR}")
    return movido


async def horarios_para_mover(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    rango: Ventana,
    ahora: datetime | None = None,
) -> list[Ventana]:
    """Los horarios libres del profesional del turno, para el servicio del turno, donde se lo puede mover.

    Solo para un turno de la persona que todavía se puede cambiar: vigente (`TurnoNoModificable`), dentro del plazo del
    negocio (`PlazoVencido`) y sin un cambio esperando respuesta (`CambioYaPendiente`) ni el tope de movimientos agotado
    (`TopeDeMovimientos`). El turno no cuenta como
    ocupado (se lo puede correr a un horario que se solape con el actual), su horario actual no se ofrece y se respeta
    la anticipación mínima del negocio. Cada horario dura lo que dura el turno, no la actual del servicio: lo que se
    ofrece es el intervalo que se escribiría.
    """
    ahora = ahora or datetime.now(UTC)
    fila = await _turno_para_mover(conn, tenant_id, end_customer_id, booking_id, ahora)
    exigir_modificable(fila, ahora)
    await exigir_en_plazo(conn, tenant_id, fila["inicio"], ahora)
    if fila["cambio_pendiente"]:
        raise CambioYaPendiente(str(booking_id))
    # Con el tope agotado (del turno o de la persona) no se ofrece ningún horario: elegir uno terminaría en el 409.
    await exigir_tope_de_movimientos(conn, tenant_id, end_customer_id, fila, ahora, bloquear=False)
    minutos = await anticipacion_minima_minutos(conn, tenant_id)
    return await huecos_de_movimiento(
        conn,
        profesional_id=fila["professional_id"],
        servicio_id=fila["service_id"],
        booking_id=booking_id,
        inicio=fila["inicio"],
        fin=fila["fin"],
        rango=rango,
        no_antes_de=ahora + timedelta(minutes=minutos),
    )


async def alternativas_para_mover(
    conn: Any,
    *,
    tenant_id: uuid.UUID,
    end_customer_id: uuid.UUID,
    booking_id: uuid.UUID,
    deseado: datetime,
    ultimo_dia: date,
    ahora: datetime | None = None,
) -> Alternativas:
    """Hasta tres horarios cercanos a `deseado`, que estaba ocupado, donde se puede mover el turno.

    Son del profesional del turno (mover lo conserva) y duran lo que dura el turno, que no cuenta como ocupado; su
    horario actual no se ofrece. `ultimo_dia` es el último que el negocio deja reservar.
    """
    ahora = ahora or datetime.now(UTC)
    fila = await _turno_para_mover(conn, tenant_id, end_customer_id, booking_id, ahora)
    minutos = await anticipacion_minima_minutos(conn, tenant_id)
    return await buscar_alternativas(
        conn,
        tenant_id=tenant_id,
        servicio_id=fila["service_id"],
        profesionales=[fila["professional_id"]],
        deseado=deseado,
        no_antes_de=ahora + timedelta(minutes=minutos),
        ultimo_dia=ultimo_dia,
        preferido=fila["professional_id"],
        excluir_turno=booking_id,
        excluir_inicio=fila["inicio"],
        duracion_minutos=minutos_de(fila["fin"] - fila["inicio"]),
    )
