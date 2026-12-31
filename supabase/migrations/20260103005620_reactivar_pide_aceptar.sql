-- Reactivar a una persona dada de baja no le devuelve la pertenencia: la deja pendiente de aceptar, como una invitación
-- nueva (ARCHITECTURE.md §2.9). Hasta que la acepta no entra al panel, no recibe avisos, no cuenta como owner y el
-- negocio no ve datos nuevos de ella. Vale para cualquier rol que reactive y también para las bajas anteriores.
--
--   * tenant_users_aceptacion_al_reactivar: al pasar is_active de false a true, aceptada_at vuelve a null. Su nombre va
--     antes que tenant_users_conocer_identidad en orden alfabético (el orden de los disparadores), así aquel nunca ve
--     una aceptación que no va a quedar. No toca otras filas: la pertenencia a otros negocios sigue igual.
--   * La aceptación la hace la persona, como cualquier invitación: aceptar_pertenencia o, si su cuenta nunca se
--     confirmó, al confirmarla.
--   * envios_manuales_validar: un envío lo confirma solo quien además aceptó (antes miraba is_active). El resto es
--     igual a la versión de 20260103005560.
--
-- No es destructiva: no modifica datos ni columnas; las pertenencias activas siguen como están. Cómo volver atrás:
-- drop trigger tenant_users_aceptacion_al_reactivar on public.tenant_users; drop function
-- public.tenant_users_aceptacion_al_reactivar(); y volver a crear con `create or replace` envios_manuales_validar como
-- en 20260103005560.

create function public.tenant_users_aceptacion_al_reactivar()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.aceptada_at := null;
  return new;
end
$$;

revoke all on function public.tenant_users_aceptacion_al_reactivar()
  from public, anon, authenticated, service_role;

create trigger tenant_users_aceptacion_al_reactivar
  before update of is_active on public.tenant_users
  for each row when (not old.is_active and new.is_active)
  execute function public.tenant_users_aceptacion_al_reactivar();

create or replace function public.envios_manuales_validar()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_tenant_id uuid;
  v_de_la_ficha uuid;
  v_actor uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
begin
  select ec.tenant_id into v_tenant_id
    from public.end_customers ec
   where ec.id = new.end_customer_id
     for share;

  if v_tenant_id is null then
    raise exception 'ficha inexistente' using errcode = 'foreign_key_violation';
  end if;
  if exists (select 1 from public.end_customers ec
              where ec.tenant_id = v_tenant_id and ec.id = new.end_customer_id and ec.deleted_at is not null) then
    raise exception 'la ficha está anonimizada' using errcode = 'check_violation';
  end if;
  new.tenant_id := v_tenant_id;

  if new.booking_id is not null then
    select b.end_customer_id into v_de_la_ficha
      from public.bookings b
     where b.tenant_id = v_tenant_id and b.id = new.booking_id
       for share;
    if v_de_la_ficha is distinct from new.end_customer_id then
      raise exception 'el turno no es de esa ficha' using errcode = 'foreign_key_violation';
    end if;
  end if;

  if new.tipo = 'aviso_hueco' then
    if new.aviso_hueco_id is null then
      raise exception 'falta el aviso de hueco' using errcode = 'check_violation';
    end if;
    select l.end_customer_id into v_de_la_ficha
      from public.avisos_hueco a
      join public.lista_espera l on l.tenant_id = a.tenant_id and l.id = a.lista_espera_id
     where a.tenant_id = v_tenant_id and a.id = new.aviso_hueco_id;
    if v_de_la_ficha is distinct from new.end_customer_id then
      raise exception 'el aviso de hueco no es de esa ficha' using errcode = 'foreign_key_violation';
    end if;
  end if;

  select tu.id into new.confirmado_por
    from public.tenant_users tu
   where tu.tenant_id = v_tenant_id and tu.auth_user_id = v_actor and tu.is_active and tu.aceptada_at is not null;
  if new.confirmado_por is null then
    raise exception 'el envío lo confirma una persona activa del negocio' using errcode = 'check_violation';
  end if;
  new.confirmado_at := now();
  return new;
end
$$;
