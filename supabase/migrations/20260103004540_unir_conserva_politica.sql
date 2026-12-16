-- Unir fichas: la aceptación de la política de privacidad no se pierde. La anonimización de la ficha absorbida pone en
-- null su politica_version y su politica_aceptada_at, así que si solo la absorbida había aceptado, la constancia
-- desaparecía con ella. Ahora, si la principal no tiene aceptación y la absorbida sí, la principal toma las dos de la
-- absorbida juntas (versión y fecha siempre de la misma ficha: el check end_customers_politica_completa las exige
-- completas o nulas); si la principal ya aceptó conserva la suya, y si ninguna aceptó quedan nulas.
-- También se corrige el comentario sobre la anonimización: borra los códigos y las sesiones de la web ligados a la
-- absorbida (y sus datos personales); lo demás de la persona ya se movió a la principal. Todo lo demás es idéntico a la
-- versión anterior (20260103004460_unir_avisos_multicanal.sql); misma firma y mismos grants (los de
-- unir_end_customers_core no cambian: ningún rol de aplicación la ejecuta).

create or replace function public.unir_end_customers_core(
  p_principal uuid, p_absorbida uuid, p_actor_type text, p_actor_id uuid
)
returns jsonb
language plpgsql
set search_path = ''
as $$
declare
  v_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_p public.end_customers%rowtype;
  v_a public.end_customers%rowtype;
  v_turnos integer;
  v_packs integer;
  v_canales integer;
  v_avisos integer;
  v_registros integer;
  v_email_descartado boolean;
  v_telefono_descartado boolean;
begin
  if p_actor_type is null then
    raise exception 'actor no autorizado para unir fichas' using errcode = 'insufficient_privilege';
  end if;
  -- NULL no dispararía un IF sobre una comparación: se exige el contexto de tenant de forma explícita
  if v_tenant is null then
    raise exception 'tenant mismatch: contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_principal is null or p_absorbida is null then
    raise exception 'ficha inexistente' using errcode = 'UF001';
  end if;
  if p_principal = p_absorbida then
    raise exception 'no se puede unir una ficha consigo misma' using errcode = 'UF004';
  end if;

  -- Las dos filas se bloquean siempre en el mismo orden (por id): dos uniones cruzadas a la vez no se traban
  -- entre sí; la segunda espera y, al obtener el lock, encuentra una ficha ya anonimizada.
  perform 1
    from public.end_customers ec
   where ec.tenant_id = v_tenant and ec.id in (p_principal, p_absorbida)
   order by ec.id
     for update;

  select * into v_p from public.end_customers ec where ec.tenant_id = v_tenant and ec.id = p_principal;
  if not found then
    raise exception 'ficha inexistente' using errcode = 'UF001';
  end if;
  select * into v_a from public.end_customers ec where ec.tenant_id = v_tenant and ec.id = p_absorbida;
  if not found then
    raise exception 'ficha inexistente' using errcode = 'UF001';
  end if;
  if v_p.deleted_at is not null or v_a.deleted_at is not null then
    raise exception 'una de las fichas ya está anonimizada' using errcode = 'UF002';
  end if;

  -- El canal que una ficha todavía guarda en las columnas viejas (channel, channel_user_id) pasa a canales_cliente
  -- si no estaba: así no se pierde al anonimizar la absorbida y el chequeo de conflicto lo ve.
  insert into public.canales_cliente (tenant_id, end_customer_id, canal, identificador, verificado_at, created_at)
  select ec.tenant_id, ec.id, ec.channel, ec.channel_user_id, ec.created_at, ec.created_at
    from public.end_customers ec
   where ec.tenant_id = v_tenant and ec.id in (p_principal, p_absorbida)
     and ec.channel is not null and ec.channel_user_id is not null
  on conflict (tenant_id, canal, identificador) do nothing;

  -- Mismo tipo de canal con identificadores distintos (dos cuentas de Telegram, dos emails): no se decide solo
  -- cuál es el de la persona; se rechaza para que lo resuelva el negocio.
  if exists (
    select 1
      from public.canales_cliente p
      join public.canales_cliente a
        on a.tenant_id = p.tenant_id and a.canal = p.canal and a.identificador <> p.identificador
     where p.tenant_id = v_tenant and p.end_customer_id = p_principal and a.end_customer_id = p_absorbida
  ) then
    raise exception 'las fichas tienen el mismo canal con identificadores distintos' using errcode = 'UF003';
  end if;

  update public.canales_cliente cc set end_customer_id = p_principal
   where cc.tenant_id = v_tenant and cc.end_customer_id = p_absorbida;
  get diagnostics v_canales = row_count;

  update public.bookings b set end_customer_id = p_principal
   where b.tenant_id = v_tenant and b.end_customer_id = p_absorbida;
  get diagnostics v_turnos = row_count;

  update public.booking_packs bp set end_customer_id = p_principal
   where bp.tenant_id = v_tenant and bp.end_customer_id = p_absorbida;
  get diagnostics v_packs = row_count;

  update public.notification_outbox o set end_customer_id = p_principal
   where o.tenant_id = v_tenant and o.end_customer_id = p_absorbida;
  get diagnostics v_avisos = row_count;

  update public.notifications_log nl set end_customer_id = p_principal
   where nl.tenant_id = v_tenant and nl.end_customer_id = p_absorbida;
  get diagnostics v_registros = row_count;

  -- La principal conserva su email y su teléfono; si le faltan, toma los de la absorbida. El email de la
  -- absorbida se libera primero: la unicidad por tenant (sin distinguir mayúsculas) incluye a las dos filas.
  v_email_descartado := coalesce(lower(v_p.email) <> lower(v_a.email), false);
  v_telefono_descartado := coalesce(v_p.phone <> v_a.phone, false);
  update public.end_customers ec set email = null where ec.tenant_id = v_tenant and ec.id = p_absorbida;
  update public.end_customers ec
     set email = coalesce(ec.email, v_a.email),
         phone = coalesce(ec.phone, v_a.phone),
         name = coalesce(ec.name, v_a.name),
         extra_data = v_a.extra_data || ec.extra_data,
         -- La aceptación de la política se traspasa entera o no se traspasa: la de la absorbida solo si la principal
         -- no tiene ninguna, y siempre versión y fecha de la misma ficha.
         politica_version = case when ec.politica_aceptada_at is null and v_a.politica_aceptada_at is not null
                                 then v_a.politica_version else ec.politica_version end,
         politica_aceptada_at = case when ec.politica_aceptada_at is null and v_a.politica_aceptada_at is not null
                                     then v_a.politica_aceptada_at else ec.politica_aceptada_at end
   where ec.tenant_id = v_tenant and ec.id = p_principal;

  -- Con los turnos, packs, canales, avisos y la aceptación de la política ya movidos a la principal, anonimizar la
  -- absorbida borra sus datos personales y los códigos y sesiones de la web ligados a ella (codigos_web y sesiones_web);
  -- no cancela turnos ni borra nada de lo que ya pasó a la principal.
  perform public.anonymize_end_customer_core(p_absorbida, p_actor_type, p_actor_id);

  -- Compatibilidad con lo que todavía lee channel y channel_user_id de end_customers (avisos del outbox, vencimiento
  -- de turnos): si la principal no tiene canal de chat en esas columnas, refleja su primer canal de chat verificado, igual
  -- que reflejar_canal_en_end_customer al verificar un canal. Va después de anonimizar la absorbida, que libera el
  -- identificador en esas columnas.
  update public.end_customers ec
     set channel = x.canal, channel_user_id = x.identificador
    from (select cc.canal, cc.identificador
            from public.canales_cliente cc
           where cc.tenant_id = v_tenant and cc.end_customer_id = p_principal
             and cc.canal in ('telegram', 'whatsapp') and cc.verificado_at is not null
           order by (cc.canal = 'telegram') desc, cc.created_at, cc.id
           limit 1) x
   where ec.tenant_id = v_tenant and ec.id = p_principal
     and ec.channel is null and ec.channel_user_id is null and ec.channel_user_hash is null
     and not exists (select 1 from public.end_customers otro
                      where otro.tenant_id = v_tenant and otro.channel = x.canal
                        and otro.channel_user_id = x.identificador);

  -- Constancia sin datos personales: ids, conteos y qué datos de la absorbida no se conservaron.
  perform public.audit_log_append(
    v_tenant, p_actor_type, p_actor_id, 'customers_merged', 'end_customers', p_principal,
    jsonb_build_object(
      'absorbida_id', p_absorbida,
      'turnos', v_turnos, 'packs', v_packs, 'canales', v_canales,
      'avisos', v_avisos, 'registros_envio', v_registros,
      'email_descartado', v_email_descartado, 'telefono_descartado', v_telefono_descartado));

  return jsonb_build_object(
    'turnos', v_turnos, 'packs', v_packs, 'canales', v_canales, 'avisos', v_avisos, 'registros_envio', v_registros);
end
$$;
