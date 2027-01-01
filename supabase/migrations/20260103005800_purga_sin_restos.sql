-- Al quedar purgado, el negocio no conserva su dirección, contacto ni horarios, ni el seudónimo de chat de sus clientes.
--
-- Qué hace: un disparador sobre el paso a `purged` (el que da `mark_tenant_purged`, que el job llama recién con las
-- cuentas desvinculadas y el logo borrado) deja, en la misma transacción:
--   * `tenants.settings` vacío (datos del local, horarios en texto, marca y la ruta del logo);
--   * `end_customers.channel_user_hash` en nulo en todas sus fichas;
--   * sin filas en `availability_rules` y `availability_blocks` (horarios de atención y bloqueos, con su motivo);
--   * `tenant_integrations.config` vacío (id del bot o del número y clave del webhook).
-- Si la purga se corta antes, no se tocó nada: la corrida siguiente vuelve a recibir la ruta del logo y termina.
--
-- No es destructiva al aplicarse: crea una función y un disparador, sin tocar datos.
--
-- Volver atrás: drop trigger tenants_vaciar_restos_al_purgar on public.tenants;
-- drop function public.vaciar_restos_de_tenant_purgado();

create function public.vaciar_restos_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  -- con FORCE ROW LEVEL SECURITY, el contexto del negocio purgado es lo único que alcanzan estas sentencias
  perform set_config('app.current_tenant_id', new.id::text, true);

  update public.end_customers ec set channel_user_hash = null
   where ec.tenant_id = new.id and ec.channel_user_hash is not null;
  delete from public.availability_rules ar where ar.tenant_id = new.id;
  delete from public.availability_blocks ab where ab.tenant_id = new.id;
  update public.tenant_integrations ti set config = '{}'::jsonb
   where ti.tenant_id = new.id and ti.config <> '{}'::jsonb;

  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  new.settings := '{}'::jsonb;
  return new;
end
$$;

revoke all on function public.vaciar_restos_de_tenant_purgado()
  from public, anon, authenticated, service_role;

create trigger tenants_vaciar_restos_al_purgar
  before update of status on public.tenants
  for each row
  when (new.status = 'purged' and old.status is distinct from 'purged')
  execute function public.vaciar_restos_de_tenant_purgado();
