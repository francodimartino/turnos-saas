-- El negocio da por comprobado un teléfono que se escribió en la web de reservas (ARCHITECTURE.md §2.8).
--
-- `end_customers.telefono_confiable` no la puede escribir ningún rol de aplicación: la pone la base según quién escribe
-- el número. Esta función es la única otra vía, para el panel (`dashboard_service`): marca una ficha del negocio de la
-- sesión, y solo si su número sigue siendo el que la persona tenía en pantalla (`p_telefono`), así no se da por bueno
-- uno que cambió en el medio. Devuelve si la marcó: false si el número es otro, si ya estaba comprobado, si la ficha se
-- anonimizó o si no es de este negocio. No audita: lo hace quien la llama, en la misma transacción.
--
-- Cambiar después el número sigue las reglas de siempre (`marcar_origen_del_telefono`): desde la web vuelve a quedar sin
-- comprobar.
--
-- No es destructiva: agrega una función. Volver atrás: drop function public.confirmar_telefono_cliente(uuid, text).

create function public.confirmar_telefono_cliente(p_cliente uuid, p_telefono text)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
begin
  if v_tenant is null then
    raise exception 'tenant mismatch: contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  update public.end_customers ec
     set telefono_confiable = true
   where ec.tenant_id = v_tenant
     and ec.id = p_cliente
     and ec.deleted_at is null
     and ec.phone = p_telefono
     and not ec.telefono_confiable;

  return found;
end
$$;

revoke all on function public.confirmar_telefono_cliente(uuid, text) from public, anon, authenticated, service_role;
grant execute on function public.confirmar_telefono_cliente(uuid, text) to dashboard_service;
