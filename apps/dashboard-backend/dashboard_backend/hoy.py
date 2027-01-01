"""La pantalla Hoy del panel (ARCHITECTURE.md §7.1): titular, onda, hueco y tareas. Sin FastAPI.

El día es el de hoy en la zona del negocio. El hueco y su regla son los de la agenda (`agenda`); el titular y la onda,
los de `hoy_reglas`; a quién recuperar, el de `turnos_dominio.visitas`. Las tareas salen en este orden, sin las vacías
y como mucho `MAXIMO_TAREAS`, más `sin_atencion`, que va primera y no cuenta para ese máximo:

- **sin_atencion:** turnos futuros de quien ya no atiende, solo para quien puede ver y gestionar turnos.
- **aprobar:** turnos nuevos y cambios de horario que esperan la respuesta del negocio y no vencieron, de cualquier día.
- **hueco:** las personas en lista de espera a las que les sirve el hueco destacado; `enviado` si ya se les avisó de
  un hueco de ese profesional que se pisa con él.
- **confirmar:** turnos de hoy que todavía no empezaron, no cancelados ni por aprobar, con recordatorio enviado y sin
  respuesta del cliente; sin los de quien ya no atiende ni los que tienen un pedido de cambio sin resolver; `enviado`
  si ya se le volvió a recordar (dos o más envíos).
- **recuperar:** un solo cliente. Si hoy ya se le escribió a uno para recuperarlo, ese (`enviado`); si no, el más
  atrasado respecto de su intervalo, sin los que ya recibieron el mensaje desde su última visita.

El envío de mensajes no se registra acá: solo se leen los de `envios_manuales`. La cantidad de consultas no depende de
cuántos profesionales, turnos, pedidos o clientes haya.
"""

import math
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any

from turnos_dominio.huecos import Ventana
from turnos_dominio.limites import ANTICIPACION_MINIMA_MINUTOS, interpretar
from turnos_dominio.visitas import MIN_VISITAS_INTERVALO, resumir_visitas, turnos_por_cliente
from turnos_negocio import ZONA_HORARIA

from dashboard_backend import agenda, hoy_reglas, turnos_sin_resolver

MAXIMO_TAREAS = 3

# Los turnos en pie que pisan el día, con su seguimiento; y los que proponen pasarse a este día. $4 es ahora.
SQL_TURNOS_DE_HOY = """
select b.id, b.end_customer_id, b.professional_id, b.status,
       lower(b.time_range) as inicio, upper(b.time_range) as fin,
       case when b.cambio_pendiente_expira_at > $4 then b.starts_at_propuesto end as propuesto_inicio,
       case when b.cambio_pendiente_expira_at > $4 then b.ends_at_propuesto end as propuesto_fin,
       ec.name as customer_name, s.name as service_name, p.name as professional_name,
       p.is_active as profesional_atiende,
       env.recordatorios, env.ultimo_recordatorio_at,
       exists (select 1 from public.confirmaciones_turno c
               where c.tenant_id = $1 and c.booking_id = b.id) as cliente_confirmo
from public.bookings b
join public.end_customers ec on ec.id = b.end_customer_id and ec.tenant_id = $1
join public.services s on s.id = b.service_id and s.tenant_id = $1
join public.professionals p on p.id = b.professional_id and p.tenant_id = $1
cross join lateral (
  select count(*) as recordatorios, max(e.confirmado_at) as ultimo_recordatorio_at
  from public.envios_manuales e
  where e.tenant_id = $1 and e.booking_id = b.id and e.tipo = 'recordatorio'
) env
where b.tenant_id = $1 and b.status <> 'cancelled'
  and not (b.status = 'pending' and b.pending_expires_at <= $4)
  and (b.time_range && tstzrange($2, $3)
       or (b.cambio_pendiente_expira_at > $4
           and tstzrange(b.starts_at_propuesto, b.ends_at_propuesto) && tstzrange($2, $3)))
order by lower(b.time_range), b.id
"""

# Lo que todavía se puede resolver: un turno sin vencer, o un cambio sin vencer de un turno que no empezó. Solo un
# `pending` tiene `pending_expires_at` y solo un `confirmed` un cambio pendiente (checks de la tabla).
SQL_POR_APROBAR = """
select count(*) filter (where status = 'pending') as turnos_nuevos,
       count(*) filter (where status = 'confirmed') as cambios,
       min(coalesce(pending_expires_at, cambio_pendiente_expira_at)) as vence_at
from public.bookings
where tenant_id = $1
  and (pending_expires_at > $2 or (cambio_pendiente_expira_at > $2 and lower(time_range) > $2))
"""

# $2 las fichas compatibles; $3 el profesional del hueco; $4 y $5 el hueco. Solo un envío `aviso_hueco` tiene aviso.
SQL_PERSONAS_DEL_HUECO = """
select ec.id as end_customer_id, ec.name as customer_name,
       (select max(e.confirmado_at)
        from public.envios_manuales e
        join public.avisos_hueco a on a.id = e.aviso_hueco_id and a.tenant_id = $1
        where e.tenant_id = $1 and e.end_customer_id = ec.id
          and a.professional_id = $3 and a.time_range && tstzrange($4, $5)) as enviado_at
from public.end_customers ec
where ec.tenant_id = $1 and ec.id = any($2::uuid[]) and ec.deleted_at is null
"""

# Las fichas que pueden llegar a tener intervalo habitual ($2 turnos no cancelados como mínimo); la regla se aplica
# después, con sus turnos.
SQL_CANDIDATOS_A_RECUPERAR = """
select ec.id, ec.name,
       (select max(e.confirmado_at) from public.envios_manuales e
        where e.tenant_id = $1 and e.end_customer_id = ec.id and e.tipo = 'recuperacion') as enviado_at
from public.end_customers ec
where ec.tenant_id = $1 and ec.deleted_at is null
  and (select count(*) from public.bookings b
       where b.tenant_id = $1 and b.end_customer_id = ec.id and b.status <> 'cancelled') >= $2
"""


def _local(instante: datetime | None) -> datetime | None:
    return None if instante is None else instante.astimezone(ZONA_HORARIA)


def _jornadas(vista: dict[str, Any], filas: list[Any], inicio_dia: datetime) -> list[hoy_reglas.Jornada]:
    """Una por profesional activo y por cada uno dado de baja que aparezca en `filas`. Lo que cae fuera del día se
    recorta."""
    profesionales = {p["professional_id"]: p for p in vista["profesionales"]}
    ids = dict.fromkeys([*profesionales, *(f["professional_id"] for f in filas)])
    jornadas = []
    for profesional_id in ids:
        datos = profesionales.get(profesional_id, {"ventanas": [], "libres": []})
        suyas = [f for f in filas if f["professional_id"] == profesional_id]
        jornadas.append(
            hoy_reglas.jornada(
                inicio_dia,
                ventanas=[(v["start_at"], v["end_at"]) for v in datos["ventanas"]],
                libres=[(v["start_at"], v["end_at"]) for v in datos["libres"]],
                turnos=[(f["inicio"], f["fin"]) for f in suyas],
                propuestos=[(f["propuesto_inicio"], f["propuesto_fin"]) for f in suyas if f["propuesto_inicio"]],
            )
        )
    return jornadas


def _hueco_mas_proximo(vista: dict[str, Any], ahora: datetime) -> dict[str, Any] | None:
    ofrecibles = [
        (max(libre["start_at"], ahora), orden, p, libre)
        for orden, p in enumerate(vista["profesionales"])
        for libre in p["libres"]
        if libre["ofrecible"]
    ]
    if not ofrecibles:
        return None
    _, _, profesional, libre = min(ofrecibles, key=lambda o: o[:2])
    return {
        "professional_id": profesional["professional_id"],
        "professional_name": profesional["professional_name"],
        "start_at": libre["start_at"],
        "end_at": libre["end_at"],
        "personas_en_espera": libre["personas_en_espera"],
    }


def _onda(
    jornadas: list[hoy_reglas.Jornada],
    apertura: datetime | None,
    cierre: datetime | None,
    hueco: dict[str, Any] | None,
    inicio_dia: datetime,
    ahora: datetime,
) -> list[dict[str, Any]]:
    if apertura is None or cierre is None:
        return []
    desde = int((apertura - inicio_dia).total_seconds() // 60)
    hasta = math.ceil((cierre - inicio_dia).total_seconds() / 60)
    onda = []
    for media in hoy_reglas.medias_horas(jornadas, desde, hasta):
        inicio = inicio_dia + timedelta(minutes=media.inicio)
        fin = inicio_dia + timedelta(minutes=media.fin)
        onda.append(
            {
                "start_at": inicio,
                "end_at": fin,
                "ocupados": media.ocupados,
                "activos": media.activos,
                "nivel": media.nivel,
                "hueco": hueco is not None and inicio < hueco["end_at"] and fin > max(hueco["start_at"], ahora),
            }
        )
    return onda


def _destinatario(ficha: uuid.UUID, nombre: str, enviado: bool, enviado_at: datetime | None) -> dict[str, Any]:
    return {"end_customer_id": ficha, "customer_name": nombre, "enviado": enviado, "enviado_at": _local(enviado_at)}


async def _por_aprobar(conn: Any, tenant_id: uuid.UUID, ahora: datetime) -> dict[str, Any] | None:
    fila = await conn.fetchrow(SQL_POR_APROBAR, tenant_id, ahora)
    cantidad = fila["turnos_nuevos"] + fila["cambios"]
    if not cantidad:
        return None
    return {
        "tipo": "aprobar",
        "cantidad": cantidad,
        "turnos_nuevos": fila["turnos_nuevos"],
        "cambios": fila["cambios"],
        "vence_at": _local(fila["vence_at"]),
    }


async def _avisar_del_hueco(
    conn: Any, tenant_id: uuid.UUID, dia: date, ahora: datetime, hueco: dict[str, Any] | None
) -> dict[str, Any] | None:
    if hueco is None:
        return None
    ajustes = await conn.fetchrow(agenda.SQL_AJUSTES, tenant_id)
    desde = ahora + timedelta(minutes=interpretar(ajustes["anticipacion"], ANTICIPACION_MINIMA_MINUTOS))
    libre = Ventana(hueco["start_at"], hueco["end_at"])
    fichas = dict.fromkeys(
        pedido["end_customer_id"]
        for pedido in await conn.fetch(agenda.SQL_PEDIDOS_DEL_DIA, tenant_id, dia)
        if agenda.inicio_para(pedido, hueco["professional_id"], libre, desde) is not None
    )
    filas = await conn.fetch(
        SQL_PERSONAS_DEL_HUECO, tenant_id, list(fichas), hueco["professional_id"], libre.inicio, libre.fin
    )
    personas = {f["end_customer_id"]: f for f in filas}
    destinatarios = [
        _destinatario(i, f["customer_name"], f["enviado_at"] is not None, f["enviado_at"])
        for i in fichas
        if (f := personas.get(i)) is not None
    ]
    if not destinatarios:
        return None
    return {"tipo": "hueco", "cantidad": len(destinatarios), "destinatarios": destinatarios}


def _sin_confirmar(filas: list[Any], ahora: datetime) -> dict[str, Any] | None:
    """A quién recordarle todavía tiene sentido: el turno empieza después de `ahora`."""
    destinatarios = [
        {
            "booking_id": f["id"],
            **_destinatario(
                f["end_customer_id"], f["customer_name"], f["recordatorios"] > 1, f["ultimo_recordatorio_at"]
            ),
            "service_name": f["service_name"],
            "professional_name": f["professional_name"],
            "start_at": _local(f["inicio"]),
        }
        for f in filas
        if f["inicio"] > ahora
        and f["status"] != "pending"
        and f["recordatorios"]
        and not f["cliente_confirmo"]
        and f["profesional_atiende"]
        # Con un pedido de cambio sin resolver no: le pediría confirmar un horario que quiere cambiar.
        and f["propuesto_inicio"] is None
    ]
    if not destinatarios:
        return None
    return {"tipo": "confirmar", "cantidad": len(destinatarios), "destinatarios": destinatarios}


async def _sin_atencion(conn: Any, tenant_id: uuid.UUID) -> dict[str, Any] | None:
    filas = await turnos_sin_resolver.sin_resolver(conn, tenant_id)
    if not filas:
        return None
    return {
        "tipo": "sin_atencion",
        "cantidad": sum(f["cantidad"] for f in filas),
        "profesionales": [{"id": f["id"], "name": f["name"]} for f in filas],
        "primero_at": _local(filas[0]["primero_at"]),
    }


async def _recuperar(conn: Any, tenant_id: uuid.UUID, ahora: datetime) -> dict[str, Any] | None:
    hoy = ahora.date()
    fichas = await conn.fetch(SQL_CANDIDATOS_A_RECUPERAR, tenant_id, MIN_VISITAS_INTERVALO)
    turnos = await turnos_por_cliente(conn, tenant_id, [f["id"] for f in fichas])
    escritos_hoy: list[tuple[datetime, dict[str, Any]]] = []
    pendientes: list[tuple[float, str, str, dict[str, Any]]] = []
    for ficha in fichas:
        resumen = resumir_visitas(turnos.get(ficha["id"], []), ahora)
        ultima, intervalo = resumen.ultima_visita, resumen.intervalo
        # Para recuperar implica que hay última visita e intervalo.
        if not resumen.para_recuperar or ultima is None or intervalo is None:
            continue
        enviado_at = _local(ficha["enviado_at"])
        dias = (hoy - ultima).days
        cliente = {
            **_destinatario(ficha["id"], ficha["name"], False, None),
            "ultima_visita": ultima,
            "dias_desde_ultima": dias,
            "intervalo_dias": resumen.intervalo_dias,
        }
        if enviado_at is not None and enviado_at.date() == hoy:
            escritos_hoy.append((enviado_at, {**cliente, "enviado": True, "enviado_at": enviado_at}))
        elif enviado_at is None or enviado_at.date() < ultima:
            pendientes.append((-dias / intervalo, ficha["name"], str(ficha["id"]), cliente))
    if escritos_hoy:
        elegido = max(escritos_hoy, key=lambda e: e[0])[1]
    elif pendientes:
        elegido = min(pendientes, key=lambda p: p[:3])[3]
    else:
        return None
    return {"tipo": "recuperar", "cantidad": 1, "destinatarios": [elegido]}


async def ver_hoy(conn: Any, tenant_id: uuid.UUID, ahora: datetime, *, resuelve_turnos: bool = False) -> dict[str, Any]:
    """El resumen de hoy: `ahora` en cualquier zona; el día y las horas salen en la del negocio.

    `resuelve_turnos`: quien pide puede ver y gestionar turnos (lo verifica quien llama)."""
    ahora = ahora.astimezone(ZONA_HORARIA)
    dia = ahora.date()
    inicio_dia = datetime.combine(dia, time(0), tzinfo=ZONA_HORARIA)
    fin_dia = datetime.combine(dia + timedelta(days=1), time(0), tzinfo=ZONA_HORARIA)

    vista = await agenda.ver_agenda(conn, tenant_id, dia, ahora)
    filas = await conn.fetch(SQL_TURNOS_DE_HOY, tenant_id, inicio_dia, fin_dia, ahora)
    # Las filas que solo proponen pasarse a hoy no son turnos de hoy (`turnos`), pero su horario pedido no está libre.
    turnos = [f for f in filas if f["inicio"] < fin_dia and f["fin"] > inicio_dia]
    jornadas = _jornadas(vista, filas, inicio_dia)

    cerrado = not any(j.disponible for j in jornadas)
    apertura, cierre = vista["apertura"], vista["cierre"]
    if cerrado and not turnos:
        apertura = cierre = None
    hueco = _hueco_mas_proximo(vista, ahora)
    titular = hoy_reglas.titular(jornadas, len(turnos), cerrado=cerrado)

    tareas = [
        tarea
        for tarea in (
            await _por_aprobar(conn, tenant_id, ahora),
            await _avisar_del_hueco(conn, tenant_id, dia, ahora, hueco),
            _sin_confirmar(turnos, ahora),
        )
        if tarea is not None
    ]
    if len(tareas) < MAXIMO_TAREAS and (recuperar := await _recuperar(conn, tenant_id, ahora)) is not None:
        tareas.append(recuperar)
    if resuelve_turnos and (sin_atencion := await _sin_atencion(conn, tenant_id)) is not None:
        tareas.insert(0, sin_atencion)

    return {
        "dia": dia,
        "ahora": ahora,
        "zona_horaria": ZONA_HORARIA.key,
        "cerrado": cerrado,
        "apertura": apertura,
        "cierre": cierre,
        "titular": {
            "situacion": titular.situacion,
            "linea1": titular.linea1,
            "linea2": titular.linea2,
            "hora": None if titular.hora is None else inicio_dia + timedelta(minutes=titular.hora),
            "turnos": len(turnos),
        },
        # Sin turnos no hay barras que mostrar.
        "onda": _onda(jornadas, apertura, cierre, hueco, inicio_dia, ahora) if turnos else [],
        "hueco": hueco,
        "tareas": tareas,
    }
