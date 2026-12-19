-- Cambio de email de una ficha (end_customers.email): se cierra el acceso de quien tenía el email anterior.
-- Migración no destructiva para el esquema (una función y un trigger); borra filas de sesiones_web y de
-- canales_cliente de la ficha que cambió, que es justamente su objetivo.
--
-- Antes: cuando el panel corregía el email de una ficha, la persona del email viejo conservaba su sesión web hasta
-- 30 días (ver, cancelar y mover turnos) y su canal de email verificado seguía recibiendo los avisos.
--
-- Ahora, en la misma transacción que el cambio:
--   1) se borran todas las sesiones web de la ficha;
--   2) se invalidan (usado_at) los códigos de acceso pendientes ligados a la ficha: no sirven para entrar con el
--      email nuevo ni con el viejo (los códigos no ligados se identifican por el hash del email pedido, que ya no
--      coincide con el de la ficha);
--   3) se borra el canal de email de la ficha que correspondía al email anterior (canales_cliente, canal 'email').
-- El email nuevo no es un canal: queda como dato de la ficha, sin verificar, y no recibe avisos hasta que la persona
-- entre con un código a ese email. Los demás canales de la ficha (Telegram, WhatsApp) no se tocan.
--
-- Solo cuenta un cambio real: de un valor no nulo a otro distinto (sin distinguir mayúsculas, el email se normaliza
-- en minúsculas) o a nulo. Pasar de nulo a un valor, escribir el mismo email o cambiar otro campo no hace nada.
-- Anonimizar una ficha (email a nulo) y unir fichas (se libera el email de la absorbida) también pasan por acá: ya
-- borraban esas filas, así que es redundante y no cambia nada de lo que hacen.
--
-- SECURITY DEFINER: quien edita la ficha (el panel) no tiene permisos sobre sesiones_web ni borrado en
-- canales_cliente. Todo filtra por el tenant de la fila.
--
-- Volver atrás: drop trigger cierra_acceso_al_cambiar_email on public.end_customers; las sesiones y canales ya
-- borrados no se recuperan.

create or replace function public.cerrar_acceso_de_ficha_con_email_cambiado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.sesiones_web s
   where s.tenant_id = new.tenant_id and s.end_customer_id = new.id;

  update public.codigos_web c
     set usado_at = now()
   where c.tenant_id = new.tenant_id and c.end_customer_id = new.id and c.usado_at is null;

  delete from public.canales_cliente cc
   where cc.tenant_id = new.tenant_id
     and cc.end_customer_id = new.id
     and cc.canal = 'email'
     and cc.identificador = lower(old.email);

  return null;
end
$$;

revoke all on function public.cerrar_acceso_de_ficha_con_email_cambiado() from public, anon, authenticated, service_role;

drop trigger if exists cierra_acceso_al_cambiar_email on public.end_customers;
create trigger cierra_acceso_al_cambiar_email
  after update of email on public.end_customers
  for each row
  when (old.email is not null and lower(new.email) is distinct from lower(old.email))
  execute function public.cerrar_acceso_de_ficha_con_email_cambiado();
