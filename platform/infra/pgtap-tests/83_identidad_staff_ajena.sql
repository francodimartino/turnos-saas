-- Un negocio ve el email y el nombre actuales de la cuenta solo de quien aceptó y sigue activo; si no, lo que él ya
-- conocía. Se prueba sobre identidad_staff_de_tenant, la consulta que get_tenant_staff_identity entrega al panel.
begin;
select plan(22);

insert into auth.users (id, email, raw_user_meta_data) values
  ('00000000-0000-0000-0000-0000000083a1', 'viejo-pend-83@prueba.invalid', '{"full_name": "Nombre Viejo"}'::jsonb),
  ('00000000-0000-0000-0000-0000000083a2', 'viejo-baja-83@prueba.invalid', '{"full_name": "Nombre Viejo"}'::jsonb),
  ('00000000-0000-0000-0000-0000000083a3', 'viejo-activo-83@prueba.invalid', '{"full_name": "Nombre Viejo"}'::jsonb);
insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000083f1', 'Ajeno', 'identidad-ajena-83');
insert into public.tenant_users (id, tenant_id, auth_user_id, display_name, aceptada_at) values
  ('00000000-0000-0000-0000-0000000083b1', '00000000-0000-0000-0000-0000000083f1',
   '00000000-0000-0000-0000-0000000083a1', null, null),
  ('00000000-0000-0000-0000-0000000083b2', '00000000-0000-0000-0000-0000000083f1',
   '00000000-0000-0000-0000-0000000083a2', null, now()),
  ('00000000-0000-0000-0000-0000000083b3', '00000000-0000-0000-0000-0000000083f1',
   '00000000-0000-0000-0000-0000000083a3', null, now());
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000083b2';

-- Cada persona cambia sus datos desde otro lado
update auth.users
   set email = replace(email, 'viejo-', 'nuevo-'), raw_user_meta_data = '{"full_name": "Nombre Nuevo"}'::jsonb
 where id in ('00000000-0000-0000-0000-0000000083a1', '00000000-0000-0000-0000-0000000083a2',
              '00000000-0000-0000-0000-0000000083a3');

create temp view vista as
  select * from public.identidad_staff_de_tenant('00000000-0000-0000-0000-0000000083f1');

select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b1'),
  'viejo-pend-83@prueba.invalid', 'sin aceptar: el email con el que se invitó');
select is((select nombre from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b1'),
  null, 'sin aceptar y sin nombre cargado: nunca el de la cuenta');
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b2'),
  'viejo-baja-83@prueba.invalid', 'dada de baja: el email que se veía al darla de baja');
select is((select nombre from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b2'),
  'Nombre Viejo', 'dada de baja: el nombre que se veía al darla de baja');
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b3'),
  'nuevo-activo-83@prueba.invalid', 'aceptada y activa: el email actual');
select is((select nombre from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b3'),
  'Nombre Nuevo', 'aceptada y activa: el nombre actual');

-- La baja congela: reactivar y repetir no muestra lo actual
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000083b2';
select is((select email || '|' || nombre from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b2'),
  'viejo-baja-83@prueba.invalid|Nombre Viejo', 'reactivada: sigue lo conocido');
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000083b2';
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000083b2';
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000083b2';
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000083b2';
select is((select email || '|' || nombre from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b2'),
  'viejo-baja-83@prueba.invalid|Nombre Viejo', 'bajas y reactivaciones repetidas no lo pisan');

-- Una aceptación nueva de la persona descongela
update public.tenant_users set aceptada_at = null where id = '00000000-0000-0000-0000-0000000083b2';
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b2'),
  'viejo-baja-83@prueba.invalid', 'pendiente de aceptar: sigue lo conocido');
update public.tenant_users set aceptada_at = clock_timestamp() where id = '00000000-0000-0000-0000-0000000083b2';
select is((select email || '|' || nombre from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b2'),
  'nuevo-baja-83@prueba.invalid|Nombre Nuevo', 'aceptada de nuevo: lo actual');

-- Vincular una cuenta a una fila sin ella guarda el email; congelada, no
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000083a4', 'vincula-83@prueba.invalid'),
  ('00000000-0000-0000-0000-0000000083a5', 'congelada-83@prueba.invalid');
insert into public.tenant_users (id, tenant_id, is_active) values
  ('00000000-0000-0000-0000-0000000083b4', '00000000-0000-0000-0000-0000000083f1', true),
  ('00000000-0000-0000-0000-0000000083b5', '00000000-0000-0000-0000-0000000083f1', true);
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000083b5';
update public.tenant_users set auth_user_id = '00000000-0000-0000-0000-0000000083a4'
 where id = '00000000-0000-0000-0000-0000000083b4';
update public.tenant_users set auth_user_id = '00000000-0000-0000-0000-0000000083a5'
 where id = '00000000-0000-0000-0000-0000000083b5';
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b4'),
  'vincula-83@prueba.invalid', 'al vincular se guarda el email');
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b5'),
  null, 'congelada: vincular no guarda nada');

-- Dar de baja a quien nunca aceptó no guarda nada nuevo
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000083b1';
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b1'),
  'viejo-pend-83@prueba.invalid', 'baja sin haber aceptado: sigue el de la invitación');

-- Fila anterior sin dato conocido: sin email, no el actual
update public.tenant_users set email_conocido = null where id = '00000000-0000-0000-0000-0000000083b1';
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b1'),
  null, 'sin dato conocido no se completa con el actual');

select is_empty(
  $$select r || '.' || c from unnest(array['bot_service', 'dashboard_service', 'platform_admin_readonly',
                                           'web_reservas', 'enviador', 'purge_job', 'scheduler_job', 'anon',
                                           'authenticated']) r,
                              unnest(array['email_conocido', 'nombre_conocido', 'identidad_congelada']) c
     where has_column_privilege(r, 'public.tenant_users', c, 'SELECT, INSERT, UPDATE')$$,
  'las apps no leen ni escriben lo conocido');
-- Soporte de la plataforma conserva su permiso de tabla, que alcanza a las columnas nuevas. Un privilegio por llamada:
-- con una lista separada por comas alcanzaría con tener uno.
select is_empty(
  $$select p from unnest(array['SELECT', 'INSERT', 'UPDATE']) p
     where not has_table_privilege('platform_admin', 'public.tenant_users', p)$$,
  'platform_admin conserva SELECT, INSERT y UPDATE sobre tenant_users');
select is_empty(
  $$select p || ' ' || c from unnest(array['SELECT', 'INSERT', 'UPDATE']) p,
                              unnest(array['email_conocido', 'nombre_conocido', 'identidad_congelada']) c
     where not has_column_privilege('platform_admin', 'public.tenant_users', c, p)$$,
  'y también sobre lo conocido');
select ok(not has_function_privilege('dashboard_service', 'public.tenant_users_conocer_identidad()', 'EXECUTE'),
  'el disparador no se llama a mano');

-- Invitación dada de baja sin confirmar: confirmar la cuenta después la acepta sola, pero no la descongela
insert into auth.users (id, email) values ('00000000-0000-0000-0000-0000000083a6', 'viejo-otro-83@prueba.invalid');
insert into public.tenant_users (id, tenant_id, auth_user_id) values
  ('00000000-0000-0000-0000-0000000083b6', '00000000-0000-0000-0000-0000000083f1',
   '00000000-0000-0000-0000-0000000083a6');
update public.tenant_users set is_active = false where id = '00000000-0000-0000-0000-0000000083b6';
update auth.users set email_confirmed_at = now() where id = '00000000-0000-0000-0000-0000000083a6';
update auth.users set email = 'nuevo-otro-83@prueba.invalid' where id = '00000000-0000-0000-0000-0000000083a6';
select ok((select aceptada_at is not null and identidad_congelada from public.tenant_users
            where id = '00000000-0000-0000-0000-0000000083b6'),
  'la confirmación acepta la dada de baja y sigue congelada');
update public.tenant_users set is_active = true where id = '00000000-0000-0000-0000-0000000083b6';
select is((select email from vista where tenant_user_id = '00000000-0000-0000-0000-0000000083b6'),
  'viejo-otro-83@prueba.invalid', 'al reactivar, el negocio no ve los datos actuales');

-- El relleno de la migración (las mismas sentencias) sobre filas como las anteriores a ella
update public.tenant_users set email_conocido = null, identidad_congelada = false
 where tenant_id = '00000000-0000-0000-0000-0000000083f1';
update public.tenant_users tu
   set email_conocido = au.email::text
  from auth.users au
 where au.id = tu.auth_user_id
   and au.email_confirmed_at is null
   and tu.tenant_id = '00000000-0000-0000-0000-0000000083f1';
update public.tenant_users set identidad_congelada = true
 where not is_active and tenant_id = '00000000-0000-0000-0000-0000000083f1';
select ok((select bool_and(identidad_congelada = not is_active) from public.tenant_users
            where tenant_id = '00000000-0000-0000-0000-0000000083f1'),
  'relleno: quedan congeladas exactamente las dadas de baja');

-- La purga lo anula
update public.tenants set status = 'inactive', deactivated_at = now() - interval '100 days'
 where id = '00000000-0000-0000-0000-0000000083f1';
do $$ begin perform public.purge_tenant_data('00000000-0000-0000-0000-0000000083f1'); end $$;
select is_empty(
  $$select id from public.tenant_users where tenant_id = '00000000-0000-0000-0000-0000000083f1'
     and (email_conocido is not null or nombre_conocido is not null)$$,
  'la purga anula lo conocido');

select * from finish();
rollback;
