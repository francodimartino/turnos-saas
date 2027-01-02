-- Retiro del Google Calendar al cambiar o quitar la cuenta de un perfil y al irse quien hizo la conexión.
--
-- Qué prueba: quién hizo cada conexión queda guardado y no lo pone quien no puede conectar; cambiar o quitar la cuenta
-- de un perfil retira su conexión, la haya hecho quien la haya hecho; vincular por primera vez no corta; la baja retira
-- las conexiones hechas en perfiles ajenos sin salir de su negocio; un permiso que usa la cuenta que conectó o la del
-- perfil no se revoca; y el retiro sin revocar queda marcado y auditado.
begin;
select plan(30);

-- A: dos owners y tres personas del equipo. B: la misma cuenta `ana` también trabaja ahí.
insert into auth.users (id, email)
select ('00000000-0000-0000-0000-0000012800c' || n)::uuid, 'c' || n || '.128@ejemplo.invalid'
  from generate_series(1, 5) n;
insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000012800a1', 'A', 'cambio-a', 'active'),
  ('00000000-0000-0000-0000-0000012800a2', 'B', 'cambio-b', 'active');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at)
select ('00000000-0000-0000-0000-0000012800d' || v.n)::uuid, ('00000000-0000-0000-0000-0000012800a' || v.t)::uuid,
       ('00000000-0000-0000-0000-0000012800c' || v.c)::uuid, v.dueno, true, now()
  from (values (1, 1, 1, false), (2, 1, 2, false), (3, 1, 3, true), (4, 1, 4, true), (5, 2, 1, false))
    v(n, t, c, dueno);
-- Conectar pide ver turnos: todo el equipo que no es owner lo tiene.
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
select u.id, 'view_bookings' from public.tenant_users u
 where u.tenant_id in ('00000000-0000-0000-0000-0000012800a1', '00000000-0000-0000-0000-0000012800a2')
   and not u.is_owner;
-- b1 Ana; b2, b3, b4 y b6 sin cuenta; b9 (negocio B) Ana. Una cuenta está en un solo perfil a la vez.
insert into public.professionals (id, tenant_id, name, tenant_user_id)
select ('00000000-0000-0000-0000-0000012800b' || v.n)::uuid, ('00000000-0000-0000-0000-0000012800a' || v.t)::uuid,
       'Perfil ' || v.n, ('00000000-0000-0000-0000-0000012800d' || v.u)::uuid
  from (values (1, 1, 1), (2, 1, null), (3, 1, null), (4, 1, null), (6, 1, null), (9, 2, 5)) v(n, t, u);

-- Conecta como lo hace el panel: con el negocio y la cuenta en el contexto.
create function pg_temp.conectar(p_perfil int, p_cuenta int, p_negocio int default 1) returns text
language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a' || p_negocio, true);
  perform set_config('app.current_actor_id',
    coalesce('00000000-0000-0000-0000-0000012800c' || p_cuenta, ''), true);
  begin
    insert into public.tenant_integrations (tenant_id, integration_type, professional_id, secret_id)
    values (('00000000-0000-0000-0000-0000012800a' || p_negocio)::uuid, 'google_calendar',
            ('00000000-0000-0000-0000-0000012800b' || p_perfil)::uuid,
            vault.create_secret('{}', 'cambio-128-' || p_perfil || '-' || gen_random_uuid()));
  exception when insufficient_privilege then
    return 'rechazada';
  end;
  perform set_config('app.current_actor_id', '', true);
  return 'ok';
end
$$;

create function pg_temp.conectado(p_perfil int) returns boolean
language sql as $$
  select exists (select 1 from public.tenant_integrations
                  where professional_id = ('00000000-0000-0000-0000-0000012800b' || p_perfil)::uuid)
$$;

create function pg_temp.vincular(p_perfil int, p_ficha int) returns void
language sql as $$
  update public.professionals set tenant_user_id = ('00000000-0000-0000-0000-0000012800d' || p_ficha)::uuid
   where id = ('00000000-0000-0000-0000-0000012800b' || p_perfil)::uuid
$$;

-- Quién conecta
select is(pg_temp.conectar(1, 2), 'rechazada', 'otra persona del equipo no conecta en un perfil ajeno');
select is(pg_temp.conectar(1, 1), 'ok', 'Ana conecta el suyo');
select is((select conectada_por from public.tenant_integrations
            where professional_id = '00000000-0000-0000-0000-0000012800b1'),
  '00000000-0000-0000-0000-0000012800c1'::uuid, 'queda quién la hizo');
select is(pg_temp.conectar(9, 1, 2), 'ok', 'Ana conecta también en el otro negocio');

-- Cambiar la cuenta del perfil
do $$ begin perform pg_temp.vincular(1, 2); end $$;
select is(pg_temp.conectado(1), false, 'al pasar el perfil a otra cuenta se retira la conexión de la anterior');
select is((select cuenta from public.calendar_retiros
            where professional_id = '00000000-0000-0000-0000-0000012800b1'),
  '00000000-0000-0000-0000-0000012800c1'::uuid, 'el retiro es de la cuenta anterior');
select is(pg_temp.conectado(9), true, 'la del otro negocio no se toca');

-- Quitar la cuenta, sin saber quién conectó (conexión anterior a guardar el dato)
do $$ begin perform pg_temp.vincular(1, 1); end $$;
do $$ begin perform pg_temp.conectar(1, null); end $$;
update public.professionals set tenant_user_id = null where id = '00000000-0000-0000-0000-0000012800b1';
select is(pg_temp.conectado(1), false, 'al quitar la cuenta se retira la conexión sin autor');

-- La que hizo un owner también se corta
do $$ begin perform pg_temp.vincular(4, 2); end $$;
do $$ begin perform pg_temp.conectar(4, 3); end $$;
update public.professionals set tenant_user_id = null where id = '00000000-0000-0000-0000-0000012800b4';
select is(pg_temp.conectado(4), false, 'quitar la cuenta corta también la conexión que hizo un owner');
select results_eq(
  $$select cuenta, cuenta_vinculada from public.calendar_retiros
     where professional_id = '00000000-0000-0000-0000-0000012800b4'$$,
  $$values ('00000000-0000-0000-0000-0000012800c3'::uuid, '00000000-0000-0000-0000-0000012800c2'::uuid)$$,
  'el retiro guarda quién conectó y la cuenta que tenía el perfil');

-- Vincular por primera vez
do $$ begin perform pg_temp.conectar(2, 3); end $$;
do $$ begin perform pg_temp.vincular(2, 1); end $$;
select is(pg_temp.conectado(2), true, 'vincular la primera cuenta no corta nada');

-- Conexión de un owner, desvincular y después dar de baja
update public.professionals set tenant_user_id = null where id = '00000000-0000-0000-0000-0000012800b2';
select is(pg_temp.conectado(2), false, 'al desvincular se corta, antes de que haya una baja');

-- Retirar en A no revoca lo que la cuenta del perfil usa en B (`ana` tiene conectado el de su perfil allá)
update public.calendar_retiros set intentos = 1 where professional_id = '00000000-0000-0000-0000-0000012800b2';
create temp table dos as
  select id from public.calendar_retiros where professional_id = '00000000-0000-0000-0000-0000012800b2';
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a1', true) \gset
select is(public.retiro_calendar_permiso_en_uso((select id from dos), 1), true,
  'lo conectó un owner, pero la cuenta del perfil lo usa en otro negocio: no se revoca');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000012800b9';
update public.calendar_retiros set estado = 'completo'
 where id <> (select id from dos) and professional_id <> '00000000-0000-0000-0000-0000012800b9';
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a1', true) \gset
select is(public.retiro_calendar_permiso_en_uso((select id from dos), 1), false,
  'sin otro uso de ninguna de las dos cuentas, sí');
do $$ begin perform pg_temp.conectar(9, 1, 2); end $$;

-- Desvincular y después dar de baja; y las conexiones que hizo en perfiles ajenos
do $$ begin perform pg_temp.vincular(1, 1); end $$;
do $$ begin perform pg_temp.conectar(1, 1); end $$;
update public.professionals set tenant_user_id = null where id = '00000000-0000-0000-0000-0000012800b1';
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000012800d1';
select is(pg_temp.conectado(1), false, 'desvincular y después dar de baja no deja su conexión');
select is(pg_temp.conectado(9), true, 'la baja en un negocio no toca el otro');

do $$ begin perform pg_temp.conectar(3, 3); end $$;
do $$ begin perform pg_temp.conectar(4, 3); end $$;
do $$ begin perform pg_temp.conectar(6, 4); end $$;
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000012800d3';
select is(pg_temp.conectado(3), false, 'la baja retira la conexión que hizo en un perfil ajeno');
select is(pg_temp.conectado(4), false, 'también en el otro perfil sin cuenta');
select is(pg_temp.conectado(6), true, 'la que hizo otra persona sigue');
select is(pg_temp.conectado(9), true, 'y la del otro negocio');
select is(pg_temp.conectar(3, 3), 'rechazada', 'dada de baja no guarda una conexión que estaba en curso');

-- Sin revocar
create temp table r as
  select id, professional_id from public.calendar_retiros
   where professional_id = '00000000-0000-0000-0000-0000012800b3';
update public.calendar_retiros set intentos = 1 where id = (select id from r);
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a2', true) \gset
select is(public.cerrar_retiro_calendar((select id from r), 1, true), null, 'otro negocio no cierra');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a1', true) \gset
select is(public.cerrar_retiro_calendar((select id from r), 1, true), 0, 'cierra sin eventos pendientes');
select is((select estado from public.calendar_retiros where id = (select id from r)), 'sin_revocar',
  'no queda como completo');
select is((select count(*) from public.audit_log
            where action = 'google_calendar_revocation_failed'
              and tenant_id = '00000000-0000-0000-0000-0000012800a1'), 1::bigint, 'queda auditado');
select is((select count(*) from vault.secrets where name like 'cambio-128-3-%'), 0::bigint, 'el secret se borra igual');

-- Deciden las cuentas del retiro, no el perfil
insert into public.calendar_retiros (id, tenant_id, professional_id, cuenta, cuenta_vinculada, intentos,
                                     proximo_intento_at, vence_at)
select ('00000000-0000-0000-0000-0000012800e' || v.n)::uuid, '00000000-0000-0000-0000-0000012800a1',
       '00000000-0000-0000-0000-0000012800b6', v.cuenta::uuid, v.cuenta::uuid, 1, now(), now() + interval '1 day'
  from (values (1, '00000000-0000-0000-0000-0000012800c2'), (2, null)) v(n, cuenta);
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a1', true) \gset
select is(public.retiro_calendar_permiso_en_uso('00000000-0000-0000-0000-0000012800e1', 1), false,
  'la conexión de otra cuenta en el mismo perfil no impide revocar la de quien se fue');
select is(public.retiro_calendar_permiso_en_uso('00000000-0000-0000-0000-0000012800e2', 1), true,
  'sin cuentas conocidas, la conexión del perfil sí lo impide');

-- La cuenta que conectó en un perfil de otro negocio sin estar vinculada a él
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000012800d6', '00000000-0000-0000-0000-0000012800a2',
   '00000000-0000-0000-0000-0000012800c5', true, true, now());
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000012800b8', '00000000-0000-0000-0000-0000012800a2', 'Perfil 8');
do $$ begin perform pg_temp.conectar(8, 5, 2); end $$;
select set_config('app.current_actor_id', '00000000-0000-0000-0000-0000012800c5', true) \gset
select is(public.cuenta_tiene_calendar_conectado(), true, 'cuenta la conexión que hizo en un perfil ajeno');
insert into public.calendar_retiros (id, tenant_id, professional_id, cuenta, intentos, proximo_intento_at, vence_at)
values ('00000000-0000-0000-0000-0000012800e3', '00000000-0000-0000-0000-0000012800a1',
        '00000000-0000-0000-0000-0000012800b6', '00000000-0000-0000-0000-0000012800c5', 1, now(),
        now() + interval '1 day');
select set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012800a1', true) \gset
select is(public.retiro_calendar_permiso_en_uso('00000000-0000-0000-0000-0000012800e3', 1), true,
  'y por esa conexión no se revoca');

select * from finish();
rollback;
