-- Las claves de idempotencia del panel no sobreviven a la anonimización de la persona.
--
-- `claves_idempotencia_panel.respuesta` guarda la respuesta de cada alta (la ficha de un cliente, un turno con el nombre
-- y el teléfono, un pack) durante 24 horas. Anonimizar una ficha tiene varios caminos: el panel, el borrado que pide la
-- propia persona desde la web, el bot, la baja de un negocio y el script que reaplica los borrados tras restaurar una
-- copia. Un disparador sobre `end_customers` cubre todos con una sola regla, igual que el de las sesiones de la web
-- (20260103004350): no redefine `anonymize_end_customer_core`.
--
-- Cambio no destructivo (una función y un disparador nuevos; no toca datos ni columnas):
--   * `borrar_claves_idempotencia_panel_de_ficha_anonimizada()` (SECURITY DEFINER, search_path vacío, sin EXECUTE para
--     ningún rol: solo la dispara la tabla) borra, del negocio de la ficha, las claves cuya respuesta menciona su id.
--     Quien anonimiza (la web, el bot, el job de purga) no tiene grants sobre la tabla.
--   * No cruza negocios: fija el negocio de la ficha como contexto mientras borra (FORCE RLS aplica al dueño) y deja el
--     contexto como estaba. Una clave de otro negocio nunca se toca.
--   * Se dispara en cada actualización de `deleted_at` que la deja con valor, no solo en el primer cambio: la anonimización
--     es idempotente (vuelve a fijar `deleted_at`) y la reaplicación de un borrado tras restaurar una copia, que trae de
--     vuelta las claves, las borra de nuevo.
--
-- Volver atrás: drop trigger claves_idempotencia_panel_borrar_al_anonimizar on public.end_customers;
-- drop function public.borrar_claves_idempotencia_panel_de_ficha_anonimizada();

create function public.borrar_claves_idempotencia_panel_de_ficha_anonimizada()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  delete from public.claves_idempotencia_panel c
   where c.tenant_id = new.tenant_id
     and c.respuesta is not null
     and position(new.id::text in c.respuesta::text) > 0;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

revoke all on function public.borrar_claves_idempotencia_panel_de_ficha_anonimizada()
  from public, anon, authenticated, service_role;

create trigger claves_idempotencia_panel_borrar_al_anonimizar
  after update of deleted_at on public.end_customers
  for each row
  when (new.deleted_at is not null)
  execute function public.borrar_claves_idempotencia_panel_de_ficha_anonimizada();
