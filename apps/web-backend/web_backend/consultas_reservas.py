"""SQL de las reservas de la web pública (rol `web_reservas`): todo parametrizado, nunca armado con texto del cliente.

Cada sentencia corre dentro de la transacción de un negocio (`app.current_tenant_id` fijado), así que la RLS limita todo
a ese negocio; el `tenant_id` se repite en cada filtro como segunda capa. Las columnas que escribe cada sentencia son
exactamente las que el rol puede escribir (ver las migraciones de grants). El alta del turno y los avisos no están acá:
los hace `turnos_dominio`.
"""

# La ficha de la sesión, si sigue vigente (una ficha anonimizada ya no reserva). Sin `email`: no hace falta.
SQL_FICHA_DE_SESION = """
select name, phone, politica_version
from public.end_customers
where tenant_id = $1 and id = $2 and deleted_at is null
"""

# La pareja servicio-profesional que se puede reservar (activos, en un modo que la web ofrece) con lo que hace falta
# para armar el turno. Un servicio o profesional de otro negocio no aparece: los filtros llevan el tenant.
SQL_DATOS_RESERVA = """
select s.name as servicio, p.name as profesional, s.duration_minutes, ps.confirmation_mode as modo
from public.professional_services ps
join public.professionals p on p.id = ps.professional_id
join public.services s on s.id = ps.service_id
where ps.tenant_id = $1 and p.tenant_id = $1 and s.tenant_id = $1
  and ps.professional_id = $2 and ps.service_id = $3
  and p.is_active and s.is_active and ps.confirmation_mode = any($4::text[])
"""

# Los límites de reserva del negocio (los mismos que usa el bot); la anticipación mínima también la usan los huecos.
SQL_LIMITES = """
select settings ->> 'booking_max_active_per_customer' as activos,
       settings ->> 'booking_max_per_hour' as por_hora,
       settings ->> 'booking_min_notice_minutes' as aviso_minimo
from public.tenants
where id = $1
"""

# Completa lo que la ficha no tiene (nombre y teléfono), nunca pisa lo que ya tiene. El teléfono ya viene en E.164 y
# solo se guarda en la ficha de la sesión: nunca se usa para buscar ni unir otra ficha.
SQL_COMPLETAR_FICHA = """
update public.end_customers
set name = coalesce(nullif(btrim(name), ''), $3::text),
    phone = coalesce(nullif(btrim(phone), ''), $4::text)
where tenant_id = $1 and id = $2 and deleted_at is null
returning id
"""

# Guarda la versión de la política que la persona aceptó y cuándo (el reloj de la base).
SQL_ACEPTAR_POLITICA = """
update public.end_customers
set politica_version = $3, politica_aceptada_at = now()
where tenant_id = $1 and id = $2 and deleted_at is null
returning id
"""

# Segundos que faltan para que la reserva que deja el conteo por debajo del tope salga de la hora, o ninguna fila si
# todavía hay lugar (misma forma que los topes de pedidos de código). `$3` es el tope.
VENTANA_TOPE_IP = "1 hour"
SQL_ESPERA_TOPE_IP = """
select greatest(1, ceil(extract(epoch from (created_at + interval '1 hour' - now()))))::int as espera_seg
from public.reservas_web_ip
where tenant_id = $1 and ip_hash = $2 and created_at > now() - interval '1 hour'
order by created_at desc
offset ($3::int - 1)
limit 1
"""

SQL_REGISTRAR_RESERVA_IP = """
insert into public.reservas_web_ip (tenant_id, ip_hash)
values ($1, $2)
returning id
"""

# Datos mínimos de los turnos de una ficha: los que siguen vigentes (pendientes o confirmados que todavía no
# terminaron), con el cambio de horario que espera al negocio (nulo si no hay o si ya venció) y qué pasó con el último
# pedido de cambio (lo escribe la base; se informa `DIAS_RESULTADO_VISIBLE` días). `$3` es el tope de filas, `$4` el
# instante actual y `$5` esos días.
TOPE_MIS_TURNOS = 50
DIAS_RESULTADO_VISIBLE = 7
SQL_MIS_TURNOS = """
select b.id, b.codigo, s.name as servicio, p.name as profesional, p.is_active as profesional_atiende,
       case when not ant.is_active and lower(b.time_range) > $4::timestamptz then ant.name end as atendia_antes,
       lower(b.time_range) as inicio, upper(b.time_range) as fin, b.status as estado,
       case when vigente.si then b.starts_at_propuesto end as inicio_propuesto,
       case when vigente.si then b.ends_at_propuesto end as fin_propuesto,
       case when vigente.si then b.cambio_pendiente_expira_at end as cambio_vence_en,
       case when b.cambio_resuelto_at > $4::timestamptz - make_interval(days => $5)
            then b.cambio_resultado end as resultado_cambio
from public.bookings b
join public.services s on s.id = b.service_id
join public.professionals p on p.id = b.professional_id
left join public.professionals ant
       on ant.tenant_id = $1 and ant.id = b.professional_anterior_id and ant.id <> b.professional_id
cross join lateral (
    select b.starts_at_propuesto is not null and b.cambio_pendiente_expira_at > $4::timestamptz as si
) vigente
where b.tenant_id = $1 and s.tenant_id = $1 and p.tenant_id = $1
  and b.end_customer_id = $2
  and b.status in ('pending', 'confirmed')
  and upper(b.time_range) > now()
order by lower(b.time_range), b.id
limit $3
"""

# Los turnos de la ficha que no salieron, hasta `DIAS_CANCELADOS_VISIBLES` días después del horario que tenían.
# `desenlace` es `rechazado` (lo rechazó el negocio; el único con `motivo`), `vencido` (nadie respondió a tiempo) o
# `cancelado` (el resto, también los anteriores a que se guardara la marca). `$3` es el tope, `$4` el instante actual y
# `$5` los días.
DIAS_CANCELADOS_VISIBLES = 7
SQL_MIS_CANCELADOS = """
select b.id, s.name as servicio, p.name as profesional,
       lower(b.time_range) as inicio, upper(b.time_range) as fin,
       coalesce(b.cierre, 'cancelado') as desenlace, r.motivo
from public.bookings b
join public.services s on s.id = b.service_id
join public.professionals p on p.id = b.professional_id
left join public.rechazos_turno r
       on r.booking_id = b.id and r.tenant_id = $1 and b.cierre = 'rechazado'
where b.tenant_id = $1 and s.tenant_id = $1 and p.tenant_id = $1
  and b.end_customer_id = $2
  and b.status = 'cancelled'
  and upper(b.time_range) > $4::timestamptz - make_interval(days => $5)
order by lower(b.time_range) desc, b.id
limit $3
"""

# Reclama la clave de idempotencia de la reserva (función de la base, `SECURITY DEFINER`; el rol no toca la tabla). Va
# en la misma transacción que el alta del turno, con el id que tendrá el turno: `nueva`, `repetida` (con el turno ya
# creado), `conflicto` (la clave se usó con otro pedido), `reintentar`, o un valor de entrada inválida
# (`clave_invalida`, `huella_invalida`, `pedido_invalido`, `ficha_inexistente`). Siempre devuelve una fila.
# `$1` es la ficha, `$2` la clave, `$3` la huella del pedido y `$4` el id del turno.
SQL_RECLAMAR_CLAVE = "select resultado, turno_id from public.reclamar_clave_reserva_web($1, $2, $3, $4)"

# El turno que una clave repetida ya creó, con lo que hace falta para responder igual que la primera vez. Filtra por la
# persona: el turno de otra no aparece. `vence_en` es el vencimiento de un pendiente (nulo si no lo es).
SQL_TURNO_DE_CLAVE = """
select b.status as estado, s.name as servicio, p.name as profesional,
       lower(b.time_range) as inicio, upper(b.time_range) as fin, b.pending_expires_at as vence_en
from public.bookings b
join public.services s on s.id = b.service_id
join public.professionals p on p.id = b.professional_id
where b.tenant_id = $1 and s.tenant_id = $1 and p.tenant_id = $1
  and b.id = $2 and b.end_customer_id = $3
"""
