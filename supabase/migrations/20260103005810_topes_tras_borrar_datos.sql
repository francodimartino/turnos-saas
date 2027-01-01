-- Los topes de reserva del bot siguen contando después de borrar los datos (ARCHITECTURE.md §2.7).
--
-- Borrar los datos deja la ficha anonimizada y empezar de cero crea otra. Esta función devuelve cuántos turnos tienen
-- las fichas borradas de una cuenta de chat en el negocio del contexto, para sumarlos a los de la ficha nueva. Solo
-- devuelve cantidades, nunca fichas: el seudónimo se calcula acá, como en find_dormant_end_customer. Sin clave de
-- seudónimo devuelve ceros (tampoco habría fichas borradas que reconocer).
--
-- No es destructiva y no guarda datos nuevos. Cómo volver atrás: desplegar antes el código anterior y borrar la
-- función.

create function public.contar_reservas_de_fichas_borradas(
  p_channel text, p_channel_user_id text, p_ahora timestamptz, p_desde timestamptz
)
returns table (activos bigint, por_hora bigint)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_hash text;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  v_hash := public.pseudonymize_channel_user(v_ctx, p_channel, p_channel_user_id);

  return query
    select count(*) filter (where b.status in ('pending', 'confirmed') and lower(b.time_range) > p_ahora),
           count(*) filter (where b.created_at > p_desde)
      from public.end_customers ec
      join public.bookings b on b.tenant_id = ec.tenant_id and b.end_customer_id = ec.id
     where ec.tenant_id = v_ctx
       and b.tenant_id = v_ctx
       and ec.channel_user_hash = v_hash
       and ec.deleted_at is not null;
end
$$;

revoke all on function public.contar_reservas_de_fichas_borradas(text, text, timestamptz, timestamptz)
  from public, anon, authenticated, service_role;
grant execute on function public.contar_reservas_de_fichas_borradas(text, text, timestamptz, timestamptz)
  to bot_service;
