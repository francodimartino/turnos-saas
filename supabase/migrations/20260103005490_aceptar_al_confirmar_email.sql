-- La invitación al equipo nace siempre pendiente (aceptada_at null), tenga o no cuenta el email, para que quien invita
-- no pueda distinguir los dos casos (ARCHITECTURE.md §2.9). Una cuenta que ya confirmó su email la acepta ella misma
-- (public.aceptar_pertenencia). Una cuenta nueva la acepta al confirmar su email: este disparador sobre auth.users.
--
-- Está en la base y no en el endpoint de la invitación porque el email se puede confirmar por varios caminos (el enlace
-- de invitación o uno de recuperación de contraseña), todos dentro de Supabase Auth, y la persona no puede quedar
-- trabada con la cuenta confirmada y la pertenencia pendiente. Corre en la misma transacción de la confirmación, así
-- que el token que Auth emite en ese momento ya ve el negocio.
--
-- Solo actúa en el paso de "sin confirmar" a "confirmado": una cuenta que ya estaba confirmada no acepta nada acá. Una
-- cuenta sin confirmar no puede haber elegido entre invitaciones, así que se aceptan todas las suyas, incluida una
-- desactivada (no da acceso mientras siga desactivada).
--
-- Cruza negocios para leer las pertenencias de la cuenta (capacidad `resolucion`, docs/force-rls.md) y escribe cada una
-- con el contexto de su negocio. No es destructiva: no modifica datos ni columnas existentes, y las pertenencias ya
-- aceptadas siguen igual. Cómo volver atrás:
--   drop trigger aceptar_pertenencias_al_confirmar_email on auth.users;
--   drop function public.aceptar_pertenencias_al_confirmar_email();

create function public.aceptar_pertenencias_al_confirmar_email()
returns trigger
language plpgsql
volatile
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
  v_tenant uuid;
begin
  for v_tenant in
    select tu.tenant_id from public.tenant_users tu where tu.auth_user_id = new.id and tu.aceptada_at is null
  loop
    perform pg_catalog.set_config('app.current_tenant_id', v_tenant::text, true);
    update public.tenant_users tu
       set aceptada_at = pg_catalog.now()
     where tu.tenant_id = v_tenant and tu.auth_user_id = new.id and tu.aceptada_at is null;
  end loop;
  perform pg_catalog.set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return new;
end
$$;

revoke all on function public.aceptar_pertenencias_al_confirmar_email()
  from public, anon, authenticated, service_role;

create trigger aceptar_pertenencias_al_confirmar_email
  after update on auth.users
  for each row
  when (old.email_confirmed_at is null and new.email_confirmed_at is not null)
  execute function public.aceptar_pertenencias_al_confirmar_email();
