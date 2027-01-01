"""SQL del enlace privado de un turno en la web de reservas (rol `web_reservas`), todo parametrizado.

Cada sentencia corre dentro de la transacción de un negocio (`app.current_tenant_id` fijado). La verificación del token
es de `turnos_dominio.enlace_turno`; acá está lo que se muestra del turno y la confirmación de asistencia.
"""

# Lo que muestra el enlace: datos del turno y nada de la persona (ni nombre, ni teléfono, ni email). `$3` es el
# instante actual: un cambio de horario esperando al negocio que ya venció no se informa.
SQL_TURNO_DEL_ENLACE = """
select b.codigo, b.status, b.pending_expires_at, lower(b.time_range) as inicio, upper(b.time_range) as fin,
       s.name as servicio, p.name as profesional, p.is_active as profesional_atiende,
       case when not ant.is_active and lower(b.time_range) > $3::timestamptz then ant.name end as atendia_antes,
       exists (select 1 from public.confirmaciones_turno c
                where c.tenant_id = $1 and c.booking_id = b.id) as confirmado,
       case when vigente.si then b.starts_at_propuesto end as inicio_propuesto,
       case when vigente.si then b.ends_at_propuesto end as fin_propuesto,
       case when vigente.si then b.cambio_pendiente_expira_at end as cambio_vence_en
from public.bookings b
join public.services s on s.id = b.service_id
join public.professionals p on p.id = b.professional_id
left join public.professionals ant
       on ant.tenant_id = $1 and ant.id = b.professional_anterior_id and ant.id <> b.professional_id
cross join lateral (
    select b.starts_at_propuesto is not null and b.cambio_pendiente_expira_at > $3::timestamptz as si
) vigente
where b.tenant_id = $1 and s.tenant_id = $1 and p.tenant_id = $1 and b.id = $2
"""

# Repetir "Confirmo" no cambia nada: sin fila devuelta. La base rechaza (check_violation) un turno que ya empezó, que
# no está vigente o de una ficha anonimizada.
SQL_CONFIRMAR = """
insert into public.confirmaciones_turno (tenant_id, booking_id)
values ($1, $2)
on conflict (booking_id) do nothing
returning booking_id
"""

SQL_CONTACTO = """
select case when jsonb_typeof(settings -> 'local_contacto') = 'string' then settings ->> 'local_contacto' end
from public.tenants
where id = $1
"""

# El código corto del turno, para mostrarlo en el comprobante. No es una credencial: no se busca nada por él.
SQL_CODIGO = "select codigo from public.bookings where tenant_id = $1 and id = $2"
