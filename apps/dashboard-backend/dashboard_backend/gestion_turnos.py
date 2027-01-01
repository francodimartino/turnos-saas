"""Reglas de la gestión de turnos y packs desde el dashboard (ARCHITECTURE.md §7.1, §2.6): sin FastAPI.

Cada función recibe la conexión de la transacción que abrió el endpoint (con tenant y actor ya fijados, la sesión viva
ya leída y, donde corresponde, el permiso ya verificado) y devuelve datos o lanza un `ErrorTurno` que el router
traduce a HTTP (`estado`, `codigo` y `mensaje` son lo que ve quien llama la API). El SQL está en `turnos`.

Alta, movimiento y cambio de estado devuelven un `CambioConfirmado`: lo que quedó hecho dentro de la transacción
(bloqueo, cambio, `audit_log` y avisos encolados en el outbox, todo junto: un rollback no deja nada) y lo que falta
hacer después del COMMIT, que resuelve `cierre_turnos.cerrar` (Calendar, envío de los avisos).

El alta y el movimiento pasan por `turnos_dominio.crear_turno` y `mover_turno`, los mismos que usa el bot, con el lock
del profesional tomado primero. Liberan los pendientes vencidos que ocupan el horario y encolan sus avisos en la misma
transacción. Un deadlock o un fallo de serialización se propaga tal cual: el router repite la transacción entera
(`reintentar_transaccion`).

Rechazar marca el turno (`bookings.cierre`) y guarda el motivo opcional en `rechazos_turno`; el `audit_log` solo dice
si hubo motivo.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone  # noqa: UP017 (el entorno local puede ser 3.10)
from typing import Any, ClassVar

from platform_audit import registrar
from platform_auth import Permiso, PermisoDenegado, SesionDashboard, verificar_permiso
from platform_calendar import AccionSync
from turnos_dominio import (
    CambioNoPendiente,
    CambioResuelto,
    CambioVencido,
    OperacionParaReintentar,
    PackNoDisponible,
    aprobar_cambio_horario,
    crear_turno,
    encolar_avisos_liberados,
    liberar_vencidos_solapados,
    mover_turno,
    rechazar_cambio_horario,
    repasar_evento_sin_guardar,
)
from turnos_dominio import HorarioOcupado as HorarioOcupadoDelDominio
from turnos_dominio import TurnoNoEncontrado as TurnoNoEncontradoDelDominio
from turnos_dominio.enlace_turno import revocar_enlaces
from turnos_negocio import (
    MAX_TURNOS_AGRUPADOS,
    PLANTILLA_CAMBIO_HORARIO_APROBADO,
    PLANTILLA_CAMBIO_HORARIO_RECHAZADO,
)
from turnos_queries import detalle_booking, listar_bookings, listar_packs
from turnos_queries.bloqueo import bloquear_profesional

from dashboard_backend import idempotencia
from dashboard_backend import turnos as t
from dashboard_backend.avisos_turnos import encolar_aviso_de_cancelaciones, encolar_aviso_del_turno
from dashboard_backend.cierre_turnos import CambioConfirmado, presentar_cambio
from dashboard_backend.clientes import ErrorEmailInvalido, normalizar_email
from dashboard_backend.esquemas_turnos import AltaPack, AltaTurno, CancelacionEnBloque, MoverTurno
from dashboard_backend.respuestas_turnos import TurnoCambiadoOut

# La integración de Calendar de un profesional (nula si no la conectó): la misma consulta de la sincronización.
TIPO_INTEGRACION_CALENDAR = "google_calendar"
SQL_INTEGRACION_CALENDAR = "select public.find_integration($1, $2)"

PERMISO_VER = Permiso.VER_TURNOS
PERMISO_GESTIONAR = Permiso.APROBAR_TURNOS

# Máximo de turnos que cancela un pedido de cancelación en bloque: acota la transacción, los avisos y las llamadas a
# Calendar. Si la ficha tiene más, la respuesta dice cuántos `restantes` quedan y se repite el pedido. Es el mismo
# número que admite el aviso agrupado de cancelación: todo lo que cancela un pedido entra en un solo aviso.
TOPE_CANCELACION_EN_BLOQUE = MAX_TURNOS_AGRUPADOS


class ErrorTurno(Exception):
    """Base de los errores de la gestión de turnos: cada subclase trae el estado HTTP, el código y el mensaje."""

    estado: ClassVar[int] = 500
    codigo: ClassVar[str] = "error_interno"
    mensaje: ClassVar[str] = "Error interno"

    def __init__(self, mensaje: str | None = None):
        super().__init__(mensaje or self.mensaje)
        self.texto = mensaje or self.mensaje


class TurnoNoEncontrado(ErrorTurno):
    estado, codigo, mensaje = 404, "turno_no_encontrado", "Turno no encontrado"


class ClienteNoEncontrado(ErrorTurno):
    estado, codigo, mensaje = 404, "cliente_no_encontrado", "Cliente no encontrado"


class HorarioOcupado(ErrorTurno):
    estado, codigo = 409, "horario_ocupado"
    mensaje = "Ese horario se superpone con otro turno del profesional. Elegí otro horario."


class EstadoInvalido(ErrorTurno):
    estado, codigo = 409, "estado_invalido"

    def __init__(self, accion: str, estado_actual: str):
        super().__init__(f"No se puede {accion} un turno en estado '{estado_actual}'.")


class TurnoVencido(ErrorTurno):
    estado, codigo, mensaje = 409, "turno_vencido", "La solicitud venció: el turno ya no se puede aprobar."


class CambioSinPendiente(ErrorTurno):
    estado, codigo = 409, "cambio_no_pendiente"
    mensaje = "El turno no tiene un cambio de horario pendiente (o ya se resolvió)."


class CambioVencidoParaAprobar(ErrorTurno):
    estado, codigo = 409, "cambio_vencido"
    mensaje = "El cambio de horario venció o el turno ya empezó: no se puede aprobar. Se puede rechazar."


class OperacionConcurrente(ErrorTurno):
    estado, codigo = 409, "operacion_concurrente"
    mensaje = "Otra operación sobre el turno estaba en curso. Reintentá en unos segundos."


class ClienteAnonimizado(ErrorTurno):
    estado, codigo = 409, "cliente_anonimizado"
    mensaje = "El cliente fue anonimizado: no se le pueden agendar turnos."


class ClienteAnonimizadoParaPack(ClienteAnonimizado):
    mensaje = "El cliente fue anonimizado: no se le pueden asignar packs."


class PackNoDisponibleParaTurno(ErrorTurno):
    estado, codigo = 409, "pack_no_disponible"
    mensaje = "El pack no existe, no es de ese cliente o servicio, venció o no tiene sesiones."


class ReferenciaInvalida(ErrorTurno):
    estado, codigo = 422, "referencia_invalida"
    mensaje = "El cliente, servicio o profesional no existe en este local."


class ServicioInactivo(ErrorTurno):
    estado, codigo, mensaje = 422, "servicio_inactivo", "El servicio está desactivado."


class ProfesionalInactivo(ErrorTurno):
    estado, codigo, mensaje = 422, "profesional_inactivo", "El profesional está desactivado."


class ProfesionalNoOfreceServicio(ErrorTurno):
    estado, codigo, mensaje = 422, "profesional_no_ofrece_servicio", "Ese profesional no hace ese servicio."


class TurnoSinQuienLoAtienda(ErrorTurno):
    estado, codigo = 409, "turno_sin_quien_lo_atienda"
    mensaje = "Quien atendía este turno ya no atiende: pasalo a otra persona."


class FechaSinZona(ErrorTurno):
    estado, codigo, mensaje = 422, "fecha_sin_zona", "Las fechas deben incluir zona horaria."


class RangoInvalido(ErrorTurno):
    estado, codigo, mensaje = 422, "rango_invalido", "'hasta' debe ser posterior a 'desde'."


class RangoRequerido(ErrorTurno):
    estado, codigo = 422, "rango_requerido"
    mensaje = "'desde' y 'hasta' van juntos; sin ellos solo se puede listar con cambio_pendiente=true."


class EmailInvalido(ErrorTurno):
    estado, codigo, mensaje = 422, "email_invalido", "El email no es válido."


class MotivoRequerido(ErrorTurno):
    estado, codigo = 422, "motivo_requerido"
    mensaje = "Para cancelar en bloque hace falta el motivo."


class MotivoInvalido(ErrorTurno):
    estado, codigo, mensaje = 422, "motivo_invalido", "El motivo no puede tener caracteres de control."


class ConfirmacionRequerida(ErrorTurno):
    estado, codigo = 422, "confirmacion_requerida"
    mensaje = "Para confirmar hay que indicar la cantidad de turnos que mostró la vista previa."


class CantidadDistinta(ErrorTurno):
    estado, codigo = 409, "cantidad_distinta"
    mensaje = "La cantidad de turnos cambió desde la vista previa. No se canceló nada: revisala y confirmá de nuevo."


class EstadoDesconocido(ErrorTurno):
    estado, codigo = 422, "estado_desconocido"

    def __init__(self) -> None:
        super().__init__(f"Estados válidos: {', '.join(t.ESTADOS)}.")


async def _cargar(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID) -> Any:
    fila = await t.leer_bloqueado(conn, tenant_id, turno_id)
    if fila is None:
        raise TurnoNoEncontrado
    return fila


async def autorizar_y_cargar(
    conn: Any,
    sesion: SesionDashboard,
    turno_id: uuid.UUID,
    *,
    profesional_vinculado: bool,
    antes_de_bloquear: Callable[[], Awaitable[None]] | None = None,
) -> Any:
    """Exige `view_bookings` y además `approve_bookings` (o, si se permite, ser el profesional vinculado al turno), y
    bloquea el turno. Quien no puede leer los turnos no los cambia, sea o no su profesional: la respuesta trae los datos
    del cliente.

    `antes_de_bloquear` corre con el permiso de ver ya comprobado y antes de tomar la fila del turno.

    Quien no tiene permiso recibe el mismo error si el turno no existe, es de otro tenant o es de otro profesional.
    Un `ErrorAuth` sube tal cual: el router lo traduce.
    """
    await verificar_permiso(conn, sesion, PERMISO_VER)
    try:
        await verificar_permiso(conn, sesion, PERMISO_GESTIONAR)
    except PermisoDenegado:
        if profesional_vinculado:
            if antes_de_bloquear is not None:
                await antes_de_bloquear()
            fila = await t.leer_bloqueado(conn, sesion.tenant_id, turno_id)
            if fila is not None and fila["professional_auth_user_id"] == sesion.user_id:
                return fila
        raise
    if antes_de_bloquear is not None:
        await antes_de_bloquear()
    return await _cargar(conn, sesion.tenant_id, turno_id)


async def _bloquear_quien_atiende(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID) -> Any:
    return await conn.fetchrow(t.SQL_BLOQUEAR_QUIEN_ATIENDE, tenant_id, turno_id)


async def _exigir_que_atienda(conn: Any, tenant_id: uuid.UUID, fila: Any, quien: Any) -> None:
    """409 si quien atiende el turno ya no atiende: confirmarlo o moverlo le prometería al cliente algo que nadie va a
    dar. `quien` es lo retenido antes de bloquear el turno; si el turno cambió de persona en el medio, se vuelve a
    tomar."""
    if quien is None or quien["id"] != fila["professional_id"]:
        quien = await _bloquear_quien_atiende(conn, tenant_id, fila["id"])
    if quien is not None and not quien["is_active"]:
        raise TurnoSinQuienLoAtienda


def _exigir_estado(fila: Any, validos: tuple[str, ...], accion: str) -> None:
    if fila["status"] not in validos:
        raise EstadoInvalido(accion, fila["status"])


async def _anonimizados(conn: Any, tenant_id: uuid.UUID, filas: list[dict[str, Any]]) -> set[uuid.UUID]:
    ids = sorted({f["end_customer_id"] for f in filas}, key=str)
    if not ids:
        return set()
    return {r["id"] for r in await conn.fetch(t.SQL_CLIENTES_ELIMINADOS, tenant_id, ids)}


async def _con_seguimiento(conn: Any, tenant_id: uuid.UUID, turnos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Suma a cada turno si hay recordatorio enviado y si el cliente confirmó, con una consulta para todos."""
    if not turnos:
        return []
    filas = await conn.fetch(t.SQL_SEGUIMIENTO, tenant_id, [x["id"] for x in turnos])
    por_turno = {f["id"]: f for f in filas}
    return [
        {
            **x,
            "recordatorio_enviado": por_turno[x["id"]]["recordatorio_enviado"],
            "cliente_confirmo": por_turno[x["id"]]["cliente_confirmo"],
        }
        for x in turnos
    ]


async def listar(
    conn: Any,
    tenant_id: uuid.UUID,
    desde: datetime | None,
    hasta: datetime | None,
    estados: list[str] | None,
    professional_id: uuid.UUID | None,
    limite: int,
    offset: int,
    cambio_pendiente: bool = False,
) -> dict[str, Any]:
    """Turnos que se superponen con el rango. Con `cambio_pendiente` solo los que tienen un cambio de horario por
    resolver y el rango es opcional (si viene, `desde` y `hasta` van juntos)."""
    if (desde is None) != (hasta is None) or (desde is None and not cambio_pendiente):
        raise RangoRequerido
    for fecha in (desde, hasta):
        if fecha is not None and fecha.tzinfo is None:
            raise FechaSinZona
    if desde is not None and hasta is not None and hasta <= desde:
        raise RangoInvalido
    if estados and any(e not in t.ESTADOS for e in estados):
        raise EstadoDesconocido
    filas = await listar_bookings(
        conn,
        tenant_id=tenant_id,
        desde=desde,
        hasta=hasta,
        estados=estados or None,
        professional_id=professional_id,
        limite=limite,
        offset=offset,
        solo_cambio_pendiente=cambio_pendiente,
    )
    anonimos = await _anonimizados(conn, tenant_id, filas)
    turnos = [t.presentar_turno(f, f["end_customer_id"] in anonimos) for f in filas]
    return {
        "turnos": await _con_seguimiento(conn, tenant_id, turnos),
        "limite": limite,
        "offset": offset,
    }


async def detalle(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID) -> dict[str, Any]:
    fila = await detalle_booking(conn, tenant_id=tenant_id, booking_id=turno_id)
    if fila is None:
        raise TurnoNoEncontrado
    anonimos = await _anonimizados(conn, tenant_id, [fila])
    (turno,) = await _con_seguimiento(conn, tenant_id, [t.presentar_turno(fila, fila["end_customer_id"] in anonimos)])
    ficha = await conn.fetchrow(t.SQL_NOTAS, tenant_id, fila["end_customer_id"])
    enlace = await conn.fetchval(t.SQL_ENLACE_EN_USO, tenant_id, turno_id)
    return {**turno, "notas": None if ficha is None else ficha["notas"], "enlace_en_uso": bool(enlace)}


async def anular_enlace(conn: Any, tenant_id: uuid.UUID, turno_id: uuid.UUID) -> dict[str, bool]:
    """Revoca los enlaces privados del turno (el permiso ya está verificado). El próximo mensaje emite uno nuevo.

    El turno se toma antes de revocar, así un mensaje que se prepara a la vez queda antes o después, nunca en el
    medio. Repetirlo da lo mismo y solo se audita cuando había algo para revocar.
    """
    await _cargar(conn, tenant_id, turno_id)
    if await revocar_enlaces(conn, tenant_id=tenant_id, booking_id=turno_id):
        await registrar(conn, "booking_link_revoked", "bookings", turno_id)
    return {"enlace_en_uso": False}


async def crear(conn: Any, tenant_id: uuid.UUID, datos: AltaTurno) -> CambioConfirmado:
    """Alta del negocio, a través de `turnos_dominio.crear_turno` (el permiso ya está verificado).

    Nace `confirmed`, sin vencimiento (no pasa por aprobación), sin los límites de reserva del bot y sin exigir
    disponibilidad: el negocio puede forzar un horario fuera de atención. Como el bot, libera los pendientes
    vencidos que ocupan el horario (los cancela y avisa a sus clientes por el outbox); solo lo frena un choque
    con otro turno del profesional, incluido un pendiente todavía vigente (409). Con `booking_pack_id` consume
    una sesión del pack en la misma operación.
    """
    alta = await conn.fetchrow(
        t.SQL_DATOS_ALTA, tenant_id, datos.service_id, datos.professional_id, datos.end_customer_id
    )
    if alta is None:
        raise ReferenciaInvalida
    if alta["customer_deleted_at"] is not None:
        raise ClienteAnonimizado
    if not alta["service_active"]:
        raise ServicioInactivo
    if not alta["professional_active"]:
        raise ProfesionalInactivo
    if not alta["ofrece"]:
        raise ProfesionalNoOfreceServicio
    fin = datos.start_at + timedelta(minutes=alta["duration_minutes"])
    try:
        creado = await crear_turno(
            conn,
            tenant_id=tenant_id,
            end_customer_id=datos.end_customer_id,
            servicio_id=datos.service_id,
            profesional_id=datos.professional_id,
            inicio=datos.start_at,
            fin=fin,
            estado="confirmed",
            booking_pack_id=datos.booking_pack_id,
            liberar_vencidos=True,
            concurrencia_como_choque=False,
        )
    except PackNoDisponible:
        raise PackNoDisponibleParaTurno from None
    if creado is None:
        raise HorarioOcupado
    await registrar(conn, "booking_created", "bookings", creado.id, {"a": "confirmed"})
    # Los avisos a los liberados se encolan en esta misma transacción (rollback: no quedan).
    avisos = await encolar_avisos_liberados(conn, creado.liberados, origen="panel")
    fila = await _cargar(conn, tenant_id, creado.id)
    return CambioConfirmado(
        fila, "confirmed", fila["start_at"], fila["end_at"], sincronizar=True, plantilla=None, liberados=avisos
    )


async def cambiar_estado(
    conn: Any,
    sesion: SesionDashboard,
    turno_id: uuid.UUID,
    *,
    validos: tuple[str, ...],
    verbo: str,
    nuevo: str,
    accion_audit: str,
    plantilla: str | None,
    profesional_vinculado: bool = False,
    rechazo: bool = False,
    motivo: str | None = None,
) -> CambioConfirmado:
    """Aprobar, rechazar, cancelar o completar: bloquea el turno, valida el estado, cambia, audita y encola el aviso.

    Con `rechazo` el turno queda marcado como rechazado y, si hay `motivo`, se guarda en la misma transacción (salvo
    para una ficha anonimizada). El motivo no va al `audit_log` (solo que lo hubo) ni al outbox.
    """
    confirma = nuevo == "confirmed"
    quien = None

    async def retener() -> None:
        nonlocal quien
        quien = await _bloquear_quien_atiende(conn, sesion.tenant_id, turno_id)

    fila = await autorizar_y_cargar(
        conn,
        sesion,
        turno_id,
        profesional_vinculado=profesional_vinculado,
        antes_de_bloquear=retener if confirma else None,
    )
    _exigir_estado(fila, validos, verbo)
    if confirma:
        await _exigir_que_atienda(conn, sesion.tenant_id, fila, quien)
        if fila["vencido"]:
            raise TurnoVencido
    motivo = _motivo_opcional(motivo) if rechazo and fila["customer_deleted_at"] is None else None
    detalle_audit: dict[str, Any] = {"de": fila["status"], "a": nuevo}
    await conn.execute(t.SQL_CAMBIAR_ESTADO, sesion.tenant_id, turno_id, nuevo)
    if rechazo:
        await conn.execute(t.SQL_MARCAR_RECHAZADO, sesion.tenant_id, turno_id)
    if motivo is not None:
        await conn.execute(t.SQL_GUARDAR_MOTIVO, sesion.tenant_id, turno_id, motivo)
        detalle_audit["con_motivo"] = True
    await registrar(conn, accion_audit, "bookings", turno_id, detalle_audit)
    aviso = await encolar_aviso_del_turno(conn, fila, plantilla, fila["start_at"])  # misma transacción del cambio
    if nuevo == "cancelled" and detalle_audit["de"] == "confirmed":
        await repasar_evento_sin_guardar(conn, booking_id=turno_id, evento_id=fila["google_calendar_event_id"])
    return CambioConfirmado(
        fila,
        nuevo,
        fila["start_at"],
        fila["end_at"],
        sincronizar=nuevo != "completed",
        plantilla=plantilla,
        aviso=aviso,
        motivo=motivo,
    )


async def mover(conn: Any, sesion: SesionDashboard, turno_id: uuid.UUID, datos: MoverTurno) -> CambioConfirmado:
    """Mueve un turno `confirmed` conservando su duración, liberando los pendientes vencidos del horario nuevo."""
    quien = None

    async def retener() -> None:
        nonlocal quien
        quien = await _bloquear_quien_atiende(conn, sesion.tenant_id, turno_id)

    fila = await autorizar_y_cargar(conn, sesion, turno_id, profesional_vinculado=False, antes_de_bloquear=retener)
    _exigir_estado(fila, ("confirmed",), "mover")
    await _exigir_que_atienda(conn, sesion.tenant_id, fila, quien)
    inicio = datos.start_at
    fin = inicio + (fila["end_at"] - fila["start_at"])  # misma duración que el turno original
    # Como el alta: libera los pendientes vencidos que ocupan el horario nuevo, bajo el lock del profesional
    # (el mismo que toma `mover_turno`; es reentrante dentro de la transacción).
    await bloquear_profesional(conn, tenant_id=sesion.tenant_id, profesional_id=fila["professional_id"])
    liberados = await liberar_vencidos_solapados(conn, profesional_id=fila["professional_id"], inicio=inicio, fin=fin)
    resultado = await mover_turno(
        conn,
        tenant_id=sesion.tenant_id,
        booking_id=turno_id,
        profesional_id=fila["professional_id"],
        inicio=inicio,
        fin=fin,
        concurrencia_como_choque=False,
    )
    if resultado == "choque":
        raise HorarioOcupado
    if resultado == "no_existe":
        raise TurnoNoEncontrado
    await registrar(
        conn,
        "booking_moved",
        "bookings",
        turno_id,
        {"start_at_anterior": fila["start_at"].isoformat(), "start_at_nuevo": inicio.isoformat()},
    )
    aviso = await encolar_aviso_del_turno(conn, fila, "turno_movido", inicio)  # misma transacción del cambio
    avisos = await encolar_avisos_liberados(conn, liberados, origen="panel")
    return CambioConfirmado(
        fila, "confirmed", inicio, fin, sincronizar=True, plantilla="turno_movido", aviso=aviso, liberados=avisos
    )


async def resolver_cambio(
    conn: Any, sesion: SesionDashboard, turno_id: uuid.UUID, *, aprobar: bool
) -> CambioConfirmado:
    """Aprueba o rechaza el cambio de horario pendiente de un turno (el permiso ya está verificado).

    Lo resuelve `turnos_dominio` (aprobar mueve al horario nuevo, rechazar conserva el original; los dos auditan con el
    actor de la transacción). El dominio toma primero el lock del profesional y después la fila, así que el turno se
    lee recién después. El aviso al cliente se encola en esta misma transacción, por todos sus canales.
    """
    resolver = aprobar_cambio_horario if aprobar else rechazar_cambio_horario
    quien = None
    if aprobar:
        quien = await _bloquear_quien_atiende(conn, sesion.tenant_id, turno_id)
        if quien is not None and not quien["is_active"]:
            raise TurnoSinQuienLoAtienda
    try:
        resuelto: CambioResuelto = await resolver(conn, tenant_id=sesion.tenant_id, booking_id=turno_id, canal="staff")
    except TurnoNoEncontradoDelDominio:
        raise TurnoNoEncontrado from None
    except CambioNoPendiente:
        raise CambioSinPendiente from None
    except CambioVencido:
        raise CambioVencidoParaAprobar from None
    except HorarioOcupadoDelDominio:
        raise HorarioOcupado from None
    except OperacionParaReintentar:
        raise OperacionConcurrente from None
    fila = await _cargar(conn, sesion.tenant_id, turno_id)
    if aprobar:
        await _exigir_que_atienda(conn, sesion.tenant_id, fila, quien)  # si falla, la transacción no guarda nada
    plantilla = PLANTILLA_CAMBIO_HORARIO_APROBADO if aprobar else PLANTILLA_CAMBIO_HORARIO_RECHAZADO
    aviso = await encolar_aviso_del_turno(conn, fila, plantilla, resuelto.inicio)  # misma transacción del cambio
    return CambioConfirmado(
        fila, "confirmed", resuelto.inicio, resuelto.fin, sincronizar=True, plantilla=plantilla, aviso=aviso
    )


@dataclass(frozen=True)
class CancelacionEnBloqueHecha:
    """Resultado de `cancelar_en_bloque`: `cantidad` es el total hallado; sin `confirmada` no se cambió nada."""

    confirmada: bool
    cantidad: int
    canceladas: list[CambioConfirmado]
    omitidas: int = 0


def _motivo_opcional(motivo: str | None) -> str | None:
    """El motivo recortado, o `None` si no queda nada. Con caracteres de control es inválido."""
    texto = (motivo or "").strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in texto):
        raise MotivoInvalido
    return texto or None


def _motivo_limpio(motivo: str | None) -> str:
    texto = _motivo_opcional(motivo)
    if texto is None:
        raise MotivoRequerido
    return texto


async def _avisar_cancelaciones(conn: Any, filas: list[Any]) -> list[CambioConfirmado]:
    """Encola un solo aviso por cliente con los turnos que se cancelaron y arma el cambio de cada turno."""
    por_cliente: dict[Any, list[Any]] = {}
    for fila in filas:
        por_cliente.setdefault(fila["end_customer_id"], []).append(fila)
    avisos: dict[Any, Any] = {}
    for grupo in por_cliente.values():
        for fila, aviso in zip(grupo, await encolar_aviso_de_cancelaciones(conn, grupo), strict=True):
            avisos[fila["id"]] = aviso
    return [
        CambioConfirmado(
            fila,
            "cancelled",
            fila["start_at"],
            fila["end_at"],
            sincronizar=True,
            plantilla="turno_cancelado",
            aviso=avisos[fila["id"]],
        )
        for fila in filas
    ]


async def cancelar_en_bloque(
    conn: Any, sesion: SesionDashboard, datos: CancelacionEnBloque
) -> CancelacionEnBloqueHecha:
    """Cancela los turnos futuros vivos de la ficha con ese email (el permiso ya está verificado).

    Sin `confirmar` solo cuenta. Para confirmar hace falta el motivo y que `cantidad_esperada` sea la cantidad actual
    (la que mostró la vista previa): así un pedido repetido o desactualizado no cancela de más. Solo se miran las
    fichas del negocio de la sesión; un email sin ficha, anonimizado o ajeno cuenta cero y no es un error.

    Se cancelan como mucho `TOPE_CANCELACION_EN_BLOQUE`, los más próximos. Cada turno se bloquea y se vuelve a
    leer antes de cancelarlo: uno que otra operación (cliente, otro staff, el vencimiento) ya cerró o movió al
    pasado se omite y se cuenta. Cada turno cancelado deja su `booking_cancelled`. El aviso al cliente es uno solo por
    persona (una fila del outbox con la lista de sus turnos cancelados, sin los omitidos; con un único turno, el aviso
    de siempre) con las mismas reglas de canales que `cancelar`. El pedido deja además un
    `bookings_cancelled_in_bulk` con el motivo. Todo en la misma transacción: un fallo no deja una cancelación a medias.
    """
    try:
        email = normalizar_email(datos.email)
    except ErrorEmailInvalido:
        raise EmailInvalido from None
    motivo = _motivo_limpio(datos.motivo) if datos.confirmar else ""
    if datos.confirmar and datos.cantidad_esperada is None:
        raise ConfirmacionRequerida
    filas = await conn.fetch(t.SQL_TURNOS_FUTUROS_DEL_EMAIL, sesion.tenant_id, email, TOPE_CANCELACION_EN_BLOQUE)
    total = int(filas[0]["total"]) if filas else 0
    if not datos.confirmar:
        return CancelacionEnBloqueHecha(False, total, [])
    if datos.cantidad_esperada != total:
        raise CantidadDistinta
    if not filas:
        return CancelacionEnBloqueHecha(True, 0, [])
    ahora = datetime.now(timezone.utc)  # noqa: UP017
    confirmadas: list[Any] = []
    omitidas = 0
    for id_turno in sorted(f["id"] for f in filas):  # siempre en el mismo orden: dos pedidos a la vez no se traban
        fila = await t.leer_bloqueado(conn, sesion.tenant_id, id_turno)  # bloquea el turno hasta el COMMIT
        if fila is None or fila["status"] not in ("pending", "confirmed") or fila["start_at"] <= ahora:
            omitidas += 1
            continue
        estado_anterior = fila["status"]
        await conn.execute(t.SQL_CAMBIAR_ESTADO, sesion.tenant_id, id_turno, "cancelled")
        await registrar(
            conn,
            "booking_cancelled",
            "bookings",
            id_turno,
            {"de": estado_anterior, "a": "cancelled", "origen": "bloque"},
        )
        if estado_anterior == "confirmed":
            await repasar_evento_sin_guardar(conn, booking_id=id_turno, evento_id=fila["google_calendar_event_id"])
        confirmadas.append(fila)
    canceladas = await _avisar_cancelaciones(conn, confirmadas)
    if canceladas:  # si todo estaba ya cerrado por otra operación, este pedido no cambió nada
        await registrar(
            conn,
            "bookings_cancelled_in_bulk",
            "end_customers",
            filas[0]["end_customer_id"],
            {"motivo": motivo, "canceladas": len(canceladas), "omitidas": omitidas, "restantes": total - len(filas)},
        )
    return CancelacionEnBloqueHecha(True, total, canceladas, omitidas)


async def listar_los_packs(
    conn: Any, tenant_id: uuid.UUID, end_customer_id: uuid.UUID | None, limite: int, offset: int
) -> dict[str, Any]:
    filas = await listar_packs(conn, tenant_id=tenant_id, end_customer_id=end_customer_id, limite=limite, offset=offset)
    return {"packs": [t.presentar_pack(f) for f in filas], "limite": limite, "offset": offset}


async def asignar_pack(conn: Any, tenant_id: uuid.UUID, datos: AltaPack) -> dict[str, Any]:
    """Alta manual de un pack (siempre `origin='manual_grant'`); el permiso ya está verificado."""
    cliente = await conn.fetchrow(t.SQL_CLIENTE_PACK, tenant_id, datos.end_customer_id)
    if cliente is None:
        raise ClienteNoEncontrado
    if cliente["deleted_at"] is not None:
        raise ClienteAnonimizadoParaPack
    fila = await conn.fetchrow(
        t.SQL_INSERTAR_PACK,
        tenant_id,
        datos.end_customer_id,
        datos.service_id,
        datos.total_sessions,
        datos.expires_at,
    )
    await registrar(conn, "booking_pack_granted", "booking_packs", fila["id"], {"total_sessions": datos.total_sessions})
    return t.presentar_pack(fila)


async def crear_con_clave(
    conn: Any, sesion: SesionDashboard, datos: AltaTurno, clave: str
) -> tuple[CambioConfirmado | idempotencia.RespuestaGuardada, uuid.UUID | None]:
    """El alta manual de un turno con clave de idempotencia, en la transacción de `conn`.

    Con la clave ya usada devuelve la respuesta definitiva de esa vez (sin crear nada). Con la clave nueva toma
    la clave, crea el turno y guarda en la misma transacción una respuesta PROVISIONAL (con el turno ya creado,
    sin Calendar ni aviso): si el proceso muere antes de la etapa posterior al COMMIT, la repetición no crea un
    segundo turno. Mientras la provisional es reciente, un segundo pedido con la misma clave recibe
    `PedidoEnCurso`, nunca la provisional.
    Devuelve el cambio y la `toma` con que `completar_alta_con_clave` guarda la respuesta definitiva."""
    pedido = datos.model_dump(mode="json", exclude_unset=True)
    huella = idempotencia.huella_del_pedido(clave, idempotencia.OPERACION_TURNO, pedido)
    toma = await idempotencia.reclamar(
        conn,
        sesion,
        clave,
        idempotencia.OPERACION_TURNO,
        huella,
        reconstruir=lambda provisional: reconstruir_alta(conn, sesion.tenant_id, provisional),
    )
    if isinstance(toma, idempotencia.RespuestaGuardada):
        return toma, None
    cambio = await crear(conn, sesion.tenant_id, datos)
    provisional = presentar_cambio(
        cambio, cambio.fila["google_calendar_event_id"], {"estado": "no_aplica"}, "no_aplica"
    )
    await idempotencia.guardar_provisional(
        conn, sesion, clave, toma, idempotencia.serializar(TurnoCambiadoOut, provisional)
    )
    return cambio, toma


async def reconstruir_alta(conn: Any, tenant_id: uuid.UUID, provisional: Any) -> Any | None:
    """La respuesta real de un alta cuya etapa posterior al COMMIT no se completó (el proceso murió), a partir del turno
    ya creado y de lo que consta en la base sobre Calendar: con el id del evento, `creado`; sin él y con el profesional
    sin Calendar conectado, `sin_conexion` (lo que habría respondido la sincronización). El aviso de un alta manual
    nunca existe (`no_aplica`). Si el profesional tiene Calendar conectado y no hay id de evento, no consta qué pasó
    (con error o sin llegar a correr): `None`, y quien repite sigue recibiendo `PedidoEnCurso`."""
    try:
        turno_id = uuid.UUID(str(provisional["id"]))
        actual = await detalle(conn, tenant_id, turno_id)
    except (KeyError, TypeError, ValueError, TurnoNoEncontrado):
        return None
    if actual.get("google_calendar_event_id"):
        estado = AccionSync.CREADO
    elif await conn.fetchval(SQL_INTEGRACION_CALENDAR, TIPO_INTEGRACION_CALENDAR, actual["professional_id"]) is None:
        estado = AccionSync.SIN_CONEXION
    else:
        return None
    completa = {**actual, "calendario": {"estado": estado.value}, "aviso": "no_aplica"}
    return idempotencia.serializar(TurnoCambiadoOut, completa)


async def completar_alta_con_clave(
    abrir_tx: Any, sesion: SesionDashboard, clave: str, toma: uuid.UUID, respuesta: Any
) -> None:
    """Reemplaza la respuesta provisional por la completa (Calendar y aviso incluidos), en una transacción corta propia:
    desde ahí la repetición devuelve lo mismo que vio el primer pedido."""
    await idempotencia.guardar_aparte(
        abrir_tx, sesion, clave, toma, idempotencia.ESTADO_ALTA, idempotencia.serializar(TurnoCambiadoOut, respuesta)
    )
