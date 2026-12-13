-- web_reservas escribe en audit_log solo por write_audit_log, con el actor 'web' y el tenant del contexto.
--
-- `set role` no cambia session_user: acá se prueba el privilegio, el mapeo rol -> actor y que la función llega a su
-- validación del actor (el caller de pgTAP es el rol de migraciones). El camino completo con una conexión real del
-- rol (actor 'web', tenant del contexto y rechazo de otro tenant) está en
-- apps/web-backend/web_backend/tests/test_integracion_acceso.py.
begin;
select plan(6);

do $$
begin
  execute format('grant %I to current_user with inherit false, set true', 'web_reservas');
end
$$;

create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    execute p_sql into v;
    reset role;
    return coalesce(v, '<null>');
  exception when others then
    reset role;
    return 'err ' || sqlstate || ' ' || sqlerrm;
  end;
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000081a1', 'A', 'web-audita-a');

select ok(has_function_privilege('web_reservas', 'public.write_audit_log(text, text, uuid, jsonb, uuid)', 'execute'),
  'web_reservas ejecuta write_audit_log');  -- 1
select is(public.audit_actor_type('web_reservas'), 'web', 'web_reservas queda como actor web');  -- 2
select is_empty(
  $$select r from unnest(array['platform_admin_readonly', 'scheduler_job', 'enviador', 'anon', 'authenticated',
                               'service_role']) r
     where has_function_privilege(r, 'public.write_audit_log(text, text, uuid, jsonb, uuid)', 'execute')$$,
  'los demás roles sin permiso siguen sin ejecutar write_audit_log');  -- 3
select ok(
  pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000081a1',
               $$select public.write_audit_log('accion_web')::text$$) like 'err 42501 rol no autorizado%',
  'web_reservas pasa el control de EXECUTE: la función llega a validar el actor');  -- 4
select ok(
  not has_function_privilege('web_reservas', 'public.audit_log_append(uuid, text, uuid, text, text, uuid, jsonb)', 'execute')
  and not has_table_privilege('web_reservas', 'public.audit_log', 'select, insert, update, delete, truncate'),
  'web_reservas no escribe ni lee audit_log por otra vía');  -- 5
select is((select count(*) from public.audit_log where action = 'accion_web'), 0::bigint,
  'el intento rechazado no deja ninguna fila');  -- 6

select * from finish();
rollback;
