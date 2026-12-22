-- Unir fichas: la ficha resultante queda con una sola dirección de email coherente. Antes, si la principal tenía un
-- email en la columna sin canal verificado y la absorbida aportaba un canal de email verificado distinto, la columna
-- seguía con el de la principal y el canal verificado era otro: los avisos iban a una dirección y el login por código
-- buscaba la ficha por la otra.
-- Ahora: si la principal queda con un canal de email verificado, la columna se alinea a él; si no, conserva su email
-- (o toma el de la absorbida si le falta). Dos canales verificados distintos siguen rechazándose (UF003); un canal sin
-- verificar ya no lo impide, y los emails declarados sin verificar que no son los de la ficha se borran. Si el email
-- verificado ya es la columna de una tercera ficha, también es UF003 (conflicto de dominio, nunca un error de base).
-- Cambiar el email de la principal pasa por el trigger de cierre de acceso (20260103004610): se cierran sus sesiones.
-- Todo lo demás es idéntico a la versión anterior (20260103004600_borrar_canal_viejo_de_end_customers.sql); misma firma y
-- mismos grants (create or replace los conserva). No destructiva para el esquema.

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
  v_email_final text;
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

  -- Mismo tipo de canal con identificadores distintos y verificados en las dos fichas (dos cuentas de Telegram, dos
  -- emails): no se decide solo cuál es el de la persona; se rechaza para que lo resuelva el negocio. Un canal sin
  -- verificar (declarado, sin comprobar) no es de nadie todavía y no impide la unión.
  if exists (
    select 1
      from public.canales_cliente p
      join public.canales_cliente a
        on a.tenant_id = p.tenant_id and a.canal = p.canal and a.identificador <> p.identificador
     where p.tenant_id = v_tenant and p.end_customer_id = p_principal and a.end_customer_id = p_absorbida
       and p.verificado_at is not null and a.verificado_at is not null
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

  -- Una sola dirección de email por ficha. Si la principal (ya con los canales de la absorbida) tiene un canal de email
  -- verificado, ese es el email de la ficha: la columna se alinea a él, así los avisos y el login por código apuntan
  -- a la misma dirección. Sin canal verificado, la principal conserva el suyo y, si le falta, toma el de la absorbida.
  -- Los emails de las fichas que no quedan se registran como descartados en la constancia.
  select cc.identificador into v_email_final
    from public.canales_cliente cc
   where cc.tenant_id = v_tenant and cc.end_customer_id = p_principal and cc.canal = 'email'
     and cc.verificado_at is not null
   order by (cc.identificador = lower(coalesce(v_p.email, ''))) desc, cc.created_at, cc.id
   limit 1;
  v_email_final := coalesce(v_email_final, v_p.email, v_a.email);
  v_email_descartado := coalesce(
    (v_p.email is not null and lower(v_p.email) <> lower(v_email_final))
    or (v_a.email is not null and lower(v_a.email) <> lower(v_email_final)), false);
  v_telefono_descartado := coalesce(v_p.phone <> v_a.phone, false);

  -- El email de la absorbida se libera primero: la unicidad por tenant (sin distinguir mayúsculas) incluye a las dos
  -- filas. Si el email verificado ya es la columna de una tercera ficha (o lo toma otra a la vez), es un conflicto de
  -- dominio y no un error de base.
  update public.end_customers ec set email = null where ec.tenant_id = v_tenant and ec.id = p_absorbida;
  begin
    update public.end_customers ec
       set email = v_email_final,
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
  exception when unique_violation then
    raise exception 'el email de la ficha ya lo tiene otra ficha' using errcode = 'UF003';
  end;

  -- Un email declarado sin verificar que no es el de la ficha no queda como canal.
  delete from public.canales_cliente cc
   where cc.tenant_id = v_tenant and cc.end_customer_id = p_principal and cc.canal = 'email'
     and cc.verificado_at is null
     and (v_email_final is null or cc.identificador <> lower(v_email_final));

  -- Con los turnos, packs, canales, avisos y la aceptación de la política ya movidos a la principal, anonimizar la
  -- absorbida borra sus datos personales y los códigos y sesiones de la web ligados a ella (codigos_web y sesiones_web);
  -- no cancela turnos ni borra nada de lo que ya pasó a la principal.
  perform public.anonymize_end_customer_core(p_absorbida, p_actor_type, p_actor_id);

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
