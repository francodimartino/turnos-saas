-- Google Calendar y el permiso de ver turnos; reemplazo de la cuenta de Google.
--
-- Qué prueba: sin `view_bookings` no guarda una conexión quien no es owner; quitar ese permiso, o dejar de ser owner,
-- retira las conexiones que la cuenta ya no podría hacer, sin tocar las de otro negocio; reemplazar la conexión por otra
-- cuenta de Google retira la anterior (sus eventos quedan para borrar aunque la nueva ya los sincronice) y reconectar la
-- misma no retira nada; y el permiso de una cuenta de Google se conserva solo si otra conexión usa esa misma.
begin;
select plan(29);

-- A: dos owners (3 y 4), Ana (1) y Beto (2). B: la cuenta de Ana también trabaja ahí.
insert into auth.users (id, email)
select ('00000000-0000-0000-0000-0000012900c' || n)::uuid, 'c' || n || '.129@ejemplo.invalid'
  from generate_series(1, 4) n;
insert into public.tenants (id, name, slug, status) values
  ('00000000-0000-0000-0000-0000012900a1', 'A', 'ver-turnos-a', 'active'),
  ('00000000-0000-0000-0000-0000012900a2', 'B', 'ver-turnos-b', 'active');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at)
select ('00000000-0000-0000-0000-0000012900d' || v.n)::uuid, ('00000000-0000-0000-0000-0000012900a' || v.t)::uuid,
       ('00000000-0000-0000-0000-0000012900c' || v.c)::uuid, v.dueno, true, now()
  from (values (1, 1, 1, false), (2, 1, 2, false), (3, 1, 3, true), (4, 1, 4, true), (5, 2, 1, false))
    v(n, t, c, dueno);
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
select ('00000000-0000-0000-0000-0000012900d' || v.n)::uuid, v.permiso
  from (values (1, 'view_bookings'), (1, 'manage_schedule'), (5, 'view_bookings')) v(n, permiso);
-- b1 Ana, b2 Beto, b3 el owner 3, b4 sin cuenta; b9 (negocio B) Ana.
insert into public.professionals (id, tenant_id, name, tenant_user_id)
select ('00000000-0000-0000-0000-0000012900b' || v.n)::uuid, ('00000000-0000-0000-0000-0000012900a' || v.t)::uuid,
       'Perfil ' || v.n, ('00000000-0000-0000-0000-0000012900d' || v.u)::uuid
  from (values (1, 1, 1), (2, 1, 2), (3, 1, 3), (4, 1, null), (9, 2, 5)) v(n, t, u);

-- Conecta como lo hace el panel: con el negocio y la cuenta en el contexto, y la cuenta de Google que dio el permiso.
create function pg_temp.conectar(p_perfil int, p_cuenta int, p_google text default null, p_negocio int default 1)
returns text language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012900a' || p_negocio, true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000012900c' || p_cuenta, true);
  begin
    perform public.store_professional_integration(
      'google_calendar', ('00000000-0000-0000-0000-0000012900b' || p_perfil)::uuid,
      jsonb_strip_nulls(jsonb_build_object('calendar_id', 'primary', 'cuenta_google', p_google)), '{}');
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
                  where professional_id = ('00000000-0000-0000-0000-0000012900b' || p_perfil)::uuid)
$$;

create function pg_temp.retiros(p_perfil int) returns bigint
language sql as $$
  select count(*) from public.calendar_retiros
   where professional_id = ('00000000-0000-0000-0000-0000012900b' || p_perfil)::uuid
$$;

create function pg_temp.permiso_en_uso(p_perfil int) returns boolean
language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000012900a1', true);
  return (select public.retiro_calendar_permiso_en_uso(r.id, r.intentos) from public.calendar_retiros r
           where r.professional_id = ('00000000-0000-0000-0000-0000012900b' || p_perfil)::uuid);
end
$$;

-- Quién conecta
select is(pg_temp.conectar(2, 2), 'rechazada', 'sin ver turnos no se conecta ni el propio');
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
values ('00000000-0000-0000-0000-0000012900d2', 'view_bookings');
select is(pg_temp.conectar(2, 2), 'ok', 'con ver turnos, sí');
select is(pg_temp.conectar(3, 3), 'ok', 'el owner conecta el suyo sin la fila del permiso');
select is(pg_temp.conectar(4, 3), 'ok', 'y uno ajeno');
select is(pg_temp.conectar(1, 1, 'google-ana'), 'ok', 'Ana conecta el suyo');
select is(pg_temp.conectar(9, 1, 'google-ana-b', 2), 'ok', 'y el del otro negocio, con otra cuenta de Google');

-- Perder el permiso
delete from public.tenant_user_permissions
 where tenant_user_id = '00000000-0000-0000-0000-0000012900d1' and permission_key = 'manage_schedule';
select is(pg_temp.conectado(1), true, 'quitar otro permiso no retira nada');
delete from public.tenant_user_permissions
 where tenant_user_id = '00000000-0000-0000-0000-0000012900d1' and permission_key = 'view_bookings';
select is(pg_temp.conectado(1), false, 'quitar ver turnos retira la conexión');
select is(pg_temp.retiros(1), 1::bigint, 'y queda para borrar sus eventos');
select is(pg_temp.conectado(9), true, 'la del otro negocio, donde conserva el permiso, no se toca');

-- Dejar de ser owner
update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000012900d3';
select is(pg_temp.conectado(4), false, 'al dejar de ser owner se retira la que hizo en un perfil ajeno');
select is(pg_temp.conectado(3), false, 'y la propia, porque sin ser owner no puede ver turnos');
select is(pg_temp.conectado(2), true, 'las de otras cuentas siguen');

-- La propia de quien deja de ser owner y conserva ver turnos
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
values ('00000000-0000-0000-0000-0000012900d3', 'view_bookings');
update public.tenant_users set is_owner = true where id = '00000000-0000-0000-0000-0000012900d3';
do $$ begin perform pg_temp.conectar(3, 3); end $$;
update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000012900d3';
select is(pg_temp.conectado(3), true, 'dejar de ser owner conserva la propia de quien puede ver turnos');

-- Otra cuenta de Google
insert into public.services (id, tenant_id, name, duration_minutes, price)
values ('00000000-0000-0000-0000-0000012900e1', '00000000-0000-0000-0000-0000012900a1', 'Corte', 30, 100);
insert into public.end_customers (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000012900f1', '00000000-0000-0000-0000-0000012900a1', 'Cliente');
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status,
                             google_calendar_event_id)
values ('00000000-0000-0000-0000-000001290051', '00000000-0000-0000-0000-0000012900a1',
        '00000000-0000-0000-0000-0000012900f1', '00000000-0000-0000-0000-0000012900e1',
        '00000000-0000-0000-0000-0000012900b4', tstzrange('2031-03-01 10:00+00', '2031-03-01 10:30+00'),
        'confirmed', 'evento-129');
do $$ begin perform pg_temp.conectar(4, 4, 'google-uno'); end $$;
select is(pg_temp.conectar(4, 4, 'google-uno'), 'ok', 'se puede reconectar la misma cuenta de Google');
select is(pg_temp.retiros(4), 1::bigint, 'reconectar la misma cuenta no retira nada (queda solo el retiro anterior)');
delete from public.calendar_retiros where professional_id = '00000000-0000-0000-0000-0000012900b4';
update public.bookings set google_calendar_event_id = 'evento-129'
 where id = '00000000-0000-0000-0000-000001290051';
do $$ begin perform pg_temp.conectar(4, 4, 'google-dos'); end $$;
select is((select config ->> 'cuenta_google' from public.tenant_integrations
            where professional_id = '00000000-0000-0000-0000-0000012900b4'), 'google-dos', 'queda la cuenta nueva');
select set_eq(
  $$select r.cuenta_google, e.event_id from public.calendar_retiros r
      join public.calendar_retiro_eventos e on e.retiro_id = r.id
     where r.professional_id = '00000000-0000-0000-0000-0000012900b4'$$,
  $$values ('google-uno', 'evento-129'),
           ('google-uno', substr(encode(sha256(convert_to(replace('00000000-0000-0000-0000-000001290051', '-', '') || ':evento-129', 'UTF8')), 'hex'), 1, 32))$$,
  'la anterior se retira con sus eventos futuros');
-- La conexión nueva sincroniza el mismo turno: el evento de la cuenta anterior igual se borra.
update public.bookings set google_calendar_event_id = 'evento-129'
 where id = '00000000-0000-0000-0000-000001290051';
select is((select count(*) from public.calendar_retiro_eventos e join public.calendar_retiros r on r.id = e.retiro_id
            where r.professional_id = '00000000-0000-0000-0000-0000012900b4'), 2::bigint,
  'sincronizar en la cuenta nueva no saca el evento del retiro de la anterior');
select is(pg_temp.permiso_en_uso(4), false,
  'el permiso de la cuenta anterior se revoca aunque quien la conectó tenga otra conexión');
-- Otro negocio, con otra cuenta del panel y el mismo Google: revocar le cortaría la conexión.
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000012900c5', 'c5.129@ejemplo.invalid');
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at)
values ('00000000-0000-0000-0000-0000012900d6', '00000000-0000-0000-0000-0000012900a2',
        '00000000-0000-0000-0000-0000012900c5', true, true, now());
insert into public.professionals (id, tenant_id, name)
values ('00000000-0000-0000-0000-0000012900b8', '00000000-0000-0000-0000-0000012900a2', 'Perfil 8');
do $$ begin perform pg_temp.conectar(8, 5, 'google-uno', 2); end $$;
select is(pg_temp.permiso_en_uso(4), true, 'la misma cuenta de Google en otro negocio impide revocar');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000012900b8';
select is(pg_temp.permiso_en_uso(4), false, 'y sin esa conexión vuelve a revocarse');
select is(pg_temp.conectar(2, 2, 'google-uno'), 'ok', 'otra conexión pasa a usar la cuenta de Google anterior');
select is(pg_temp.permiso_en_uso(4), true, 'y entonces su permiso no se revoca');

-- Quien sigue siendo owner no depende de la fila del permiso; quien deja de serlo no conserva lo hecho en un perfil
-- ajeno aunque pueda ver turnos.
insert into auth.users (id, email)
select ('00000000-0000-0000-0000-0000012900c' || n)::uuid, 'c' || n || '.129@ejemplo.invalid'
  from generate_series(6, 7) n;
insert into public.tenant_users (id, tenant_id, auth_user_id, is_owner, is_active, aceptada_at) values
  ('00000000-0000-0000-0000-0000012900d7', '00000000-0000-0000-0000-0000012900a1',
   '00000000-0000-0000-0000-0000012900c6', true, true, now()),
  ('00000000-0000-0000-0000-0000012900d8', '00000000-0000-0000-0000-0000012900a1',
   '00000000-0000-0000-0000-0000012900c7', false, true, now());
insert into public.professionals (id, tenant_id, name, tenant_user_id) values
  ('00000000-0000-0000-0000-0000012900b5', '00000000-0000-0000-0000-0000012900a1', 'Perfil 5', null),
  ('00000000-0000-0000-0000-0000012900b6', '00000000-0000-0000-0000-0000012900a1', 'Perfil 6',
   '00000000-0000-0000-0000-0000012900d8'),
  ('00000000-0000-0000-0000-0000012900b7', '00000000-0000-0000-0000-0000012900a1', 'Perfil 7', null);
insert into public.tenant_user_permissions (tenant_user_id, permission_key) values
  ('00000000-0000-0000-0000-0000012900d7', 'view_bookings'),
  ('00000000-0000-0000-0000-0000012900d8', 'view_bookings');
do $$ begin perform pg_temp.conectar(5, 6); end $$;
delete from public.tenant_user_permissions
 where tenant_user_id = '00000000-0000-0000-0000-0000012900d7' and permission_key = 'view_bookings';
select is(pg_temp.conectado(5), true, 'quitarle la fila del permiso a un owner no retira nada');
insert into public.tenant_user_permissions (tenant_user_id, permission_key)
values ('00000000-0000-0000-0000-0000012900d7', 'view_bookings');
update public.tenant_users set is_owner = false where id = '00000000-0000-0000-0000-0000012900d7';
select is(pg_temp.conectado(5), false, 'al dejar de ser owner se retira la del perfil ajeno aunque pueda ver turnos');

-- Una conexión sin autor guardado se toma como de la cuenta del perfil; cambiar la clave del permiso también lo quita.
do $$ begin perform pg_temp.conectar(6, 7); end $$;
update public.tenant_integrations set conectada_por = null
 where professional_id = '00000000-0000-0000-0000-0000012900b6';
update public.tenant_user_permissions set permission_key = 'manage_schedule'
 where tenant_user_id = '00000000-0000-0000-0000-0000012900d8' and permission_key = 'view_bookings';
select is(pg_temp.conectado(6), false, 'sin autor guardado, perder ver turnos retira la del perfil propio');

-- Sin saber alguna de las dos cuentas de Google, reconectar no retira
do $$ begin perform pg_temp.conectar(7, 4, 'google-tres'); perform pg_temp.conectar(7, 4); end $$;
select is(pg_temp.retiros(7), 0::bigint, 'reconectar sin saber la cuenta nueva no retira nada');
do $$ begin perform pg_temp.conectar(7, 4, 'google-cuatro'); end $$;
select is(pg_temp.retiros(7), 0::bigint, 'ni sin saber la anterior');
select * from finish();
rollback;
