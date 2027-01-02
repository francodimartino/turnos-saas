"""Pasar a otra persona los turnos futuros de un profesional (ARCHITECTURE.md §7.1).

El negocio elige a quién, turno por turno. Nada se cancela: lo que no se puede pasar queda como estaba, con su motivo.
La regla de quién puede tomar un turno es de `turnos_dominio.reasignar`. El permiso ya lo verificó quien llama.
El aviso al cliente lo envía el enviador (con el enlace privado y lo que esté vigente al enviar): acá solo se encola.
Después del COMMIT, `cerrar_pasados` retira el evento del calendario anterior y crea el de la persona nueva.
Orden con la baja: la baja va siempre antes (hoy son pedidos separados; si un pedido hiciera las dos cosas, primero la
baja, en la misma transacción), porque el retiro del calendario toma los turnos que en ese momento son de la persona.
Un turno que la baja ya retiró llega sin id de evento y no se intenta borrar nada del anterior.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from platform_audit import registrar
from platform_notifications import encolar_aviso
from platform_tenancy import ConexionBajoDemanda
from turnos_dominio.avisos import encolar_avisos_liberados, encolar_sincronizacion_calendario, leer_ficha_para_aviso
from turnos_dominio.reasignar import motivos_para_no_tomar, pasar_turno
from turnos_negocio.calendario import id_evento_de_turno, id_para_crear
from turnos_negocio.calendario_traspaso import SQL_INTEGRACION, limpieza_de_traspaso, reponer_si_lo_guarda
from turnos_negocio.reasignacion import PLANTILLA_TURNO_REASIGNADO

from dashboard_backend import turnos as t
from dashboard_backend.avisos_turnos import abrir_tx
from dashboard_backend.calendario import FabricaCalendario
from dashboard_backend.cierre_turnos import CambioConfirmado, auditar_aparte, cerrar

_log = logging.getLogger("dashboard_backend.reasignacion")

TOPE_POR_PEDIDO = 20
TOPE_TRASPASOS_POR_DIA = 5  # por turno, en el día de Argentina: cada traspaso le manda un mensaje al cliente

SQL_PROFESIONAL = "select id from public.professionals where tenant_id = $1 and id = $2"
SQL_PROFESIONALES_ACTIVOS = (
    "select id, name from public.professionals where tenant_id = $1 and is_active and id <> $2 order by name, id"
)
# Los turnos futuros vivos de la persona (un pendiente vencido ya no es un turno). `$5`: solo esos ids, o todos.
_VIVOS = """
from public.bookings b
where b.tenant_id = $1 and b.professional_id = $2 and b.status in ('pending', 'confirmed')
  and lower(b.time_range) > now() and not (b.status = 'pending' and b.pending_expires_at <= now())
"""
SQL_CONTAR = "select count(*) " + _VIVOS  # noqa: S608 - solo se unen constantes
SQL_LISTAR = (
    """
select b.id, b.service_id, lower(b.time_range) as start_at, upper(b.time_range) as end_at, b.status,
       b.starts_at_propuesto, b.ends_at_propuesto, b.cambio_pendiente_expira_at,
       (select s.name from public.services s where s.tenant_id = $1 and s.id = b.service_id) as service_name,
       (select c.name from public.end_customers c where c.tenant_id = $1 and c.id = b.end_customer_id)
         as customer_name
"""  # noqa: S608 - solo se unen constantes
    + _VIVOS
    + " and ($5::uuid[] is null or b.id = any($5::uuid[])) order by lower(b.time_range), b.id limit $3 offset $4"
)
ESPERA_DE_LA_SINCRONIZACION_SEG = 60
SQL_TRASPASOS_DE_HOY = "select public.traspasos_de_hoy($1)"


class ProfesionalNoEncontrado(Exception):
    """El profesional de la ruta no existe en el negocio de la sesión."""


@dataclass(frozen=True)
class Pasado:
    cambio: CambioConfirmado
    anterior: uuid.UUID
    eventos_anteriores: tuple[str, ...]
    integracion: uuid.UUID | None
    destino: uuid.UUID
    aviso: str
    evento_guardado: str | None = None  # el único de `eventos_anteriores` que se sabe creado


async def _exigir_profesional(conn: Any, tenant_id: uuid.UUID, profesional_id: uuid.UUID) -> None:
    if await conn.fetchrow(SQL_PROFESIONAL, tenant_id, profesional_id) is None:
        raise ProfesionalNoEncontrado


async def listar(
    conn: Any,
    tenant_id: uuid.UUID,
    profesional_id: uuid.UUID,
    *,
    limite: int,
    desde: int,
    turno_ids: list[uuid.UUID] | None,
) -> dict[str, Any]:
    """La página de turnos futuros del profesional, con cuántos son en total y quiénes pueden tomar cada uno."""
    await _exigir_profesional(conn, tenant_id, profesional_id)
    total = await conn.fetchval(SQL_CONTAR, tenant_id, profesional_id)
    filas = await conn.fetch(SQL_LISTAR, tenant_id, profesional_id, limite, desde, turno_ids)
    otros = await conn.fetch(SQL_PROFESIONALES_ACTIVOS, tenant_id, profesional_id)
    nombres = {f["id"]: f["name"] for f in otros}
    turnos = []
    for fila in filas:
        motivos = await motivos_para_no_tomar(conn, fila, list(nombres)) if nombres else {}
        turnos.append(
            {
                "id": fila["id"],
                "start_at": fila["start_at"],
                "end_at": fila["end_at"],
                "status": fila["status"],
                "service_id": fila["service_id"],
                "service_name": fila["service_name"],
                "customer_name": fila["customer_name"],
                "cambio_pendiente": fila["starts_at_propuesto"] is not None,
                "pueden_tomarlo": [{"id": p, "name": nombres[p]} for p in nombres if motivos[p] is None],
            }
        )
    return {"total": total, "tope": TOPE_POR_PEDIDO, "turnos": turnos}


async def _encolar_aviso(conn: Any, fila: Any, anterior: uuid.UUID) -> str:
    """Encola el aviso al cliente: `encolado`, `sin_canal` o `cliente_anonimizado`."""
    ficha = await leer_ficha_para_aviso(conn, fila["end_customer_id"])
    if ficha is not None and ficha.anonimizada:
        return "cliente_anonimizado"
    if ficha is None or ficha.verificados == 0 or ficha.canal_origen is None:
        return "sin_canal"
    outbox = await encolar_aviso(
        conn,
        end_customer_id=fila["end_customer_id"],
        channel=ficha.canal_origen,
        template=PLANTILLA_TURNO_REASIGNADO,
        params={
            "booking_id": str(fila["id"]),
            "inicio": fila["start_at"].isoformat(),
            "profesional_anterior": str(anterior),
        },
        primer_intento_en_segundos=0,
        origen="panel",
    )
    return "encolado" if outbox is not None else "cliente_anonimizado"


def _eventos_posibles(fila: Any) -> tuple[str, ...]:
    """Todos los ids con los que puede haber un evento de este turno en la agenda de quien lo tiene. Con id guardado:
    ese y el que lo reemplaza si se había borrado a mano (una creación pudo perder la respuesta). Sin id guardado y
    confirmado: el único con el que se crea. Borrar uno que no existe no hace nada."""
    guardado = fila["google_calendar_event_id"]
    if guardado:
        return (guardado, id_evento_de_turno(fila["id"], guardado))
    if fila["status"] == "confirmed":
        return (id_para_crear(fila["id"], fila.get("calendar_id_traspaso")),)
    return ()


async def _anotar_evento_anterior(
    conn: Any, fila: Any, anterior: uuid.UUID
) -> tuple[tuple[str, ...], uuid.UUID | None]:
    """Deja anotados, en la transacción del traspaso, los eventos que hay que sacar del calendario de la persona
    anterior: si el proceso se corta después del COMMIT, los borra la limpieza diaria.
    Devuelve `(eventos, conexión)`."""
    eventos = _eventos_posibles(fila)
    if not eventos:
        return (), None
    integracion = await conn.fetchval(SQL_INTEGRACION, anterior)
    if integracion is None:  # no hay calendario al que hablarle
        return (eventos if fila["google_calendar_event_id"] else ()), None
    for evento in eventos:
        await registrar(
            conn,
            "calendar_scrub_pending",
            "bookings",
            fila["id"],
            limpieza_de_traspaso(fila["id"], anterior, evento, integracion),
        )
    return eventos, integracion


async def pasar(
    conn: Any, sesion: Any, profesional_id: uuid.UUID, asignaciones: list[tuple[uuid.UUID, uuid.UUID]]
) -> tuple[list[Pasado], list[dict[str, Any]], int]:
    """Pasa cada turno a la persona elegida, en una transacción. Devuelve los pasados, los que no (con motivo) y
    cuántos turnos futuros le quedan al profesional."""
    tenant = sesion.tenant_id
    await _exigir_profesional(conn, tenant, profesional_id)
    pasados: list[Pasado] = []
    no_pasados: list[dict[str, Any]] = []
    ahora = datetime.now(timezone.utc)  # noqa: UP017
    for turno_id, destino in sorted(asignaciones):  # mismo orden siempre: dos pedidos a la vez no se traban
        fila = await t.leer_bloqueado(conn, tenant, turno_id)  # bloquea el turno hasta el COMMIT
        motivo = None
        if fila is None:
            motivo = "turno_no_encontrado"
        elif fila["professional_id"] != profesional_id:
            motivo = "ya_es_de_esa_persona" if fila["professional_id"] == destino else "ya_no_es_suyo"
        elif fila["status"] not in ("pending", "confirmed") or fila["start_at"] <= ahora or fila["vencido"]:
            motivo = "turno_no_vigente"
        elif destino == profesional_id:
            motivo = "es_la_misma_persona"
        elif await conn.fetchval(SQL_TRASPASOS_DE_HOY, turno_id) >= TOPE_TRASPASOS_POR_DIA:
            motivo = "tope_diario_de_traspasos"
        else:
            motivo, liberados = await pasar_turno(conn, tenant_id=tenant, turno=fila, destino=destino)
        if motivo is not None:
            no_pasados.append({"turno_id": turno_id, "motivo": motivo})
            continue
        await registrar(
            conn,
            "booking_reassigned",
            "bookings",
            turno_id,
            {"de": str(profesional_id), "a": str(destino)},
        )
        eventos, integracion = await _anotar_evento_anterior(conn, fila, profesional_id)
        aviso = await _encolar_aviso(conn, fila, profesional_id)
        avisos_liberados = await encolar_avisos_liberados(conn, liberados, origen="panel")
        nueva = dict(await conn.fetchrow(t.SQL_TURNO, tenant, turno_id))
        if nueva["status"] == "confirmed":
            # Si el proceso se corta o Google falla, el enviador crea el evento de la persona nueva. Con el mismo id que
            # la creación inmediata (no duplica) y un minuto después, para que esa termine antes.
            await encolar_sincronizacion_calendario(
                conn,
                booking_id=turno_id,
                primer_intento_en_segundos=ESPERA_DE_LA_SINCRONIZACION_SEG,
                profesional_id=destino,
                evento_id=nueva["calendar_id_traspaso"],
            )
        cambio = CambioConfirmado(
            nueva,
            nueva["status"],
            nueva["start_at"],
            nueva["end_at"],
            sincronizar=True,
            plantilla=None,
            liberados=avisos_liberados,
        )
        guardado = fila["google_calendar_event_id"]
        pasados.append(Pasado(cambio, profesional_id, eventos, integracion, destino, aviso, guardado))
    restantes = await conn.fetchval(SQL_CONTAR, tenant, profesional_id)
    return pasados, no_pasados, restantes


async def _retirar_evento_anterior(pool: Any, sesion: Any, fabrica: FabricaCalendario, pasado: Pasado) -> str | None:
    """Saca ya los eventos del calendario de la persona anterior. Solo cierra lo anotado del evento guardado: los
    demás pueden estar creándose todavía, así que quedan para que la limpieza diaria los vuelva a borrar, igual que lo
    que no se pueda borrar ahora. Nunca lanza."""
    if not pasado.eventos_anteriores:
        return None
    if pasado.integracion is None:
        return "sin_conexion"
    resultados = [await _retirar_uno(pool, sesion, fabrica, pasado, evento) for evento in pasado.eventos_anteriores]
    for peor in ("error", "sin_conexion", "borrado"):
        if peor in resultados:
            return peor
    return resultados[0]


async def _retirar_uno(pool: Any, sesion: Any, fabrica: FabricaCalendario, pasado: Pasado, evento: str) -> str:
    turno_id = pasado.cambio.fila["id"]
    anotado = limpieza_de_traspaso(turno_id, pasado.anterior, evento, pasado.integracion)
    try:
        async with fabrica(ConexionBajoDemanda(lambda: abrir_tx(pool, sesion))) as servicio:
            resultado = await servicio.retirar_evento(pasado.anterior, evento)
    except Exception as exc:  # noqa: BLE001 - el turno ya se pasó; Google caído o Calendar sin configurar
        motivo = type(exc).__name__
        _log.error("calendar_retiro_fallo", extra={"motivo": motivo})
        # el motivo sigue siendo el del traspaso: de él depende la regla de la limpieza
        await auditar_aparte(pool, sesion, "calendar_scrub_failed", turno_id, {**anotado, "error": motivo})
        return "error"
    if resultado.accion.value != "sin_conexion":  # sin conexión no se borró nada: lo anotado sigue pendiente
        if evento == pasado.evento_guardado:
            await auditar_aparte(pool, sesion, "calendar_scrub_resolved", turno_id, anotado)
        try:
            base = ConexionBajoDemanda(lambda: abrir_tx(pool, sesion))
            await reponer_si_lo_guarda(base, sesion.tenant_id, turno_id, evento)
        except Exception as exc:  # noqa: BLE001 - el turno ya se pasó
            _log.error("calendar_reposicion_fallo", extra={"motivo": type(exc).__name__})
    return resultado.accion.value


async def cerrar_pasados(
    pool: Any, sesion: Any, tareas: Any, opciones: Any, fabrica: FabricaCalendario, pasados: list[Pasado]
) -> list[dict[str, Any]]:
    """Calendarios y avisos de los pendientes liberados, con el cambio ya confirmado."""
    salida = []
    for pasado in pasados:
        retiro = await _retirar_evento_anterior(pool, sesion, fabrica, pasado)
        cerrado = await cerrar(pool, sesion, tareas, opciones, fabrica, pasado.cambio)
        salida.append(
            {
                "turno_id": pasado.cambio.fila["id"],
                "profesional_id": pasado.destino,
                "profesional_name": pasado.cambio.fila["professional_name"],
                "calendario": cerrado["calendario"],
                "calendario_anterior": retiro,
                "aviso": pasado.aviso,
            }
        )
    return salida
