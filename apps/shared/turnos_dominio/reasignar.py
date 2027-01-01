"""Pasar un turno a otra persona del negocio: quién puede tomarlo y el cambio. Una sola regla (ARCHITECTURE.md §7.1).

Puede tomarlo quien está activo, hace el servicio (activo) y tiene libre TODO el intervalo del turno según las mismas
reglas de disponibilidad de siempre (horario semanal, bloqueos y otros turnos). A diferencia de ofrecer un horario
nuevo, no se exige que empiece en la grilla: el turno ya existe (el negocio lo pudo cargar a las 10:10) y conserva su
día y hora. Si el turno tiene un cambio de horario esperando respuesta, también tiene que tener libre el propuesto.

El cambio conserva día, hora, duración, servicio, pack, estado y notas: solo cambian la persona, quién la atendía antes
(`professional_anterior_id`, para contárselo al cliente) y el id del evento de calendario, que era de la persona
anterior. Sin FastAPI: `conn` es la de la transacción del negocio y el turno ya tiene
que venir bloqueado por quien llama.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from turnos_queries.bloqueo import bloquear_profesional

from turnos_dominio.alta import Liberado, es_choque, liberar_vencidos_solapados
from turnos_dominio.consulta import SQL_OCUPADOS, SQL_PROFESIONALES_DEL_SERVICIO, SQL_REGLAS, ocupados_por_profesional
from turnos_dominio.huecos import ReglaSemanal, Ventana, espacios_libres

UTC = timezone.utc  # noqa: UP017

NO_HACE_EL_SERVICIO = "no_hace_el_servicio"  # o no está activo, o el servicio se desactivó
FUERA_DE_HORARIO = "fuera_de_horario"
OCUPADO = "ocupado"  # otro turno o un bloqueo
CAMBIO_PENDIENTE_OCUPADO = "cambio_pendiente_ocupado"

# El id del evento de calendario es de la persona anterior: se borra del turno y se retira después del COMMIT.
SQL_PASAR = """
update public.bookings as b set professional_id = $3, google_calendar_event_id = null,
  calendar_id_traspaso = replace(gen_random_uuid()::text, '-', ''),
  professional_anterior_id = case
    when b.professional_anterior_id = $3 then null  -- volvió con quien la atendía
    -- quien lo deja sigue atendiendo y antes hubo alguien que ya no: la persona que falta es esa
    when exists (select 1 from public.professionals p
                  where p.tenant_id = $1 and p.id = b.professional_id and p.is_active)
     and exists (select 1 from public.professionals p
                  where p.tenant_id = $1 and p.id = b.professional_anterior_id and not p.is_active)
      then b.professional_anterior_id
    else b.professional_id
  end
where b.tenant_id = $1 and b.id = $2 and b.status in ('pending', 'confirmed')
returning b.id
"""


def _cubre(libres: Sequence[Ventana], intervalo: Ventana) -> bool:
    return any(v.inicio <= intervalo.inicio and intervalo.fin <= v.fin for v in libres)


async def _motivos_del_intervalo(
    conn: Any, ids: list[Any], intervalo: Ventana, turno_id: uuid.UUID
) -> dict[Any, str | None]:
    reglas: dict[Any, list[ReglaSemanal]] = {p: [] for p in ids}
    for f in await conn.fetch(SQL_REGLAS, ids):
        reglas[f["professional_id"]].append(ReglaSemanal(f["day_of_week"], f["start_time"], f["end_time"]))
    filas = await conn.fetch(SQL_OCUPADOS, ids, intervalo.inicio, intervalo.fin, turno_id)
    ocupados = ocupados_por_profesional(filas, ids)
    motivos: dict[Any, str | None] = {}
    for p in ids:
        if not _cubre(espacios_libres(reglas[p], [], intervalo), intervalo):
            motivos[p] = FUERA_DE_HORARIO
        elif not _cubre(espacios_libres(reglas[p], ocupados[p], intervalo), intervalo):
            motivos[p] = OCUPADO
        else:
            motivos[p] = None
    return motivos


async def motivos_para_no_tomar(
    conn: Any,
    turno: Mapping[str, Any],
    profesionales: Sequence[uuid.UUID],
    *,
    ahora: datetime | None = None,
) -> dict[uuid.UUID, str | None]:
    """Por cada profesional pedido, por qué no puede tomar el turno, o `None` si puede. Tres consultas por intervalo.

    `turno` trae `id`, `service_id`, `start_at`, `end_at`, `starts_at_propuesto`, `ends_at_propuesto` y
    `cambio_pendiente_expira_at`.
    """
    pares = await conn.fetch(SQL_PROFESIONALES_DEL_SERVICIO, turno["service_id"], list(profesionales))
    ids = [f["profesional_id"] for f in pares]
    motivos: dict[uuid.UUID, str | None] = {p: NO_HACE_EL_SERVICIO for p in profesionales}
    if not ids:
        return motivos
    motivos.update(await _motivos_del_intervalo(conn, ids, Ventana(turno["start_at"], turno["end_at"]), turno["id"]))
    vence = turno["cambio_pendiente_expira_at"]
    if turno["starts_at_propuesto"] is not None and vence is not None and vence > (ahora or datetime.now(UTC)):
        propuesto = Ventana(turno["starts_at_propuesto"], turno["ends_at_propuesto"])
        for p, motivo in (await _motivos_del_intervalo(conn, ids, propuesto, turno["id"])).items():
            if motivos[p] is None and motivo is not None:
                motivos[p] = CAMBIO_PENDIENTE_OCUPADO
    return motivos


async def pasar_turno(
    conn: Any, *, tenant_id: uuid.UUID, turno: Mapping[str, Any], destino: uuid.UUID
) -> tuple[str | None, tuple[Liberado, ...]]:
    """Pasa el turno a `destino`, revalidando bajo su candado. Devuelve `(motivo, liberados)`: con motivo no cambió
    nada. Un deadlock se propaga: quien llama repite su transacción."""
    await conn.execute("savepoint pasar_turno")
    await bloquear_profesional(conn, tenant_id=tenant_id, profesional_id=destino)
    motivo = (await motivos_para_no_tomar(conn, turno, [destino]))[destino]
    liberados: tuple[Liberado, ...] = ()
    if motivo is None:
        try:
            # un pendiente vencido no cuenta como ocupado, pero la exclusión de la base sí lo ve: se libera antes
            liberados = await liberar_vencidos_solapados(
                conn, profesional_id=destino, inicio=turno["start_at"], fin=turno["end_at"]
            )
            await conn.fetchrow(SQL_PASAR, tenant_id, turno["id"], destino)
        except Exception as error:
            if not es_choque(error, concurrencia=False):
                raise
            motivo = OCUPADO
    if motivo is not None:
        await conn.execute("rollback to savepoint pasar_turno")
        liberados = ()
    await conn.execute("release savepoint pasar_turno")
    return motivo, liberados
