-- end_customers.telefono_confiable: el bot solo une fichas por un teléfono que cargó el negocio o que verificó el
-- canal de chat (ARCHITECTURE.md §2.8). La marca la pone la base según el rol que escribe.
-- Cubre: cada rol al dar de alta y al cambiar el número, reescritura del mismo número, escritura directa de la marca
-- denegada por rol, unir y anonimizar, aislamiento entre negocios y que la web no falsea la herencia de una unión.
begin;
select plan(37);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['bot_service', 'dashboard_service', 'web_reservas', 'platform_admin_readonly'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
  delete from vault.secrets where name = 'channel_user_hmac_key';
  perform vault.create_secret('clave-de-prueba-hmac', 'channel_user_hmac_key');
end
$$;

-- Ejecuta p_sql como p_rol con el contexto del negocio A; devuelve 'ok' o 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_sql text) returns text
language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000119a1', true);
  perform set_config('app.current_actor_id', '00000000-0000-0000-0000-0000000119f1', true);
  execute format('set role %I', p_rol);
  begin
    execute p_sql;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
  reset role;
  return 'ok';
end
$$;

-- Marca de la ficha cuyo id termina en p_sufijo.
create function pg_temp.marca(p_sufijo text) returns boolean language sql as $$
  select telefono_confiable from public.end_customers
   where id = ('00000000-0000-0000-0000-00000000' || p_sufijo)::uuid
$$;

-- Une dos fichas como lo hace el panel (la puerta pública deduce el actor de session_user, que pgTAP no cambia).
create function pg_temp.unir(p_principal text, p_absorbida text) returns text language plpgsql as $$
begin
  perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000000119a1', true);
  perform public.unir_end_customers_core(
    ('00000000-0000-0000-0000-00000000' || p_principal)::uuid,
    ('00000000-0000-0000-0000-00000000' || p_absorbida)::uuid,
    'staff', '00000000-0000-0000-0000-0000000119f1');
  return 'ok';
end
$$;

insert into public.tenants (id, name, slug) values
  ('00000000-0000-0000-0000-0000000119a1', 'A', 'tel-conf-a'),
  ('00000000-0000-0000-0000-0000000119b1', 'B', 'tel-conf-b');

select col_not_null('public', 'end_customers', 'telefono_confiable', 'la marca es obligatoria');
select col_default_is('public', 'end_customers', 'telefono_confiable', 'false', 'por defecto no es confiable');

-- ---------------------------------------------------------------------------
-- Alta
-- ---------------------------------------------------------------------------
select is(pg_temp.como('dashboard_service', $$insert into public.end_customers (tenant_id, phone)
  values ('00000000-0000-0000-0000-0000000119a1', '+5491100119001')$$), 'ok', 'el panel da de alta');
-- ningún rol de aplicación elige el id: se fija acá, como dueño, para nombrar la ficha en lo que sigue
update public.end_customers set id = '00000000-0000-0000-0000-00000000d001' where phone = '+5491100119001';
select is(pg_temp.marca('d001'), true, 'lo que carga el panel es confiable');
select is(pg_temp.como('bot_service', $$insert into public.end_customers (tenant_id, phone)
  values ('00000000-0000-0000-0000-0000000119a1', '+5491100119002')$$), 'ok', 'el bot da de alta');
select is((select telefono_confiable from public.end_customers where phone = '+5491100119002'), true,
  'el contacto verificado por el canal es confiable');
select is(pg_temp.como('web_reservas', $$insert into public.end_customers (tenant_id, phone, email)
  values ('00000000-0000-0000-0000-0000000119a1', '+5491100119003', 'w@ejemplo.com')$$), 'ok', 'la web da de alta');
select is((select telefono_confiable from public.end_customers where phone = '+5491100119003'), false,
  'lo que escribe la web no es confiable');

-- ---------------------------------------------------------------------------
-- Cambios
-- ---------------------------------------------------------------------------
select is(pg_temp.como('web_reservas', $$update public.end_customers set phone = coalesce(phone, '+5491100119999')
  where id = '00000000-0000-0000-0000-00000000d001'$$), 'ok', 'la web reescribe el mismo número');
select is(pg_temp.marca('d001'), true, 'la web reescribiendo el mismo número no quita la marca');
select is(pg_temp.como('web_reservas', $$update public.end_customers set phone = '+5491100119004'
  where id = '00000000-0000-0000-0000-00000000d001'$$), 'ok', 'la web cambia el número');
select is(pg_temp.marca('d001'), false, 'un número cambiado desde la web deja de ser confiable');
select is(pg_temp.como('dashboard_service', $$update public.end_customers set phone = phone, name = 'Ana'
  where id = '00000000-0000-0000-0000-00000000d001'$$), 'ok', 'el panel edita el nombre');
select is(pg_temp.marca('d001'), false, 'el panel editando otro dato no vuelve confiable un número de la web');
select is(pg_temp.como('dashboard_service', $$update public.end_customers set phone = '+5491100119005'
  where id = '00000000-0000-0000-0000-00000000d001'$$), 'ok', 'el panel corrige el número');
select is(pg_temp.marca('d001'), true, 'el número corregido desde el panel es confiable');

-- ---------------------------------------------------------------------------
-- Ningún rol de aplicación escribe la marca
-- ---------------------------------------------------------------------------
select is(pg_temp.como(r.rol, $$update public.end_customers set telefono_confiable = true
  where id = '00000000-0000-0000-0000-00000000d001'$$), 'err 42501', r.rol || ' no actualiza la marca')
  from unnest(array['web_reservas', 'bot_service', 'dashboard_service', 'platform_admin_readonly']) as r(rol);
select is(pg_temp.como(r.rol, $$insert into public.end_customers (tenant_id, phone, telefono_confiable)
  values ('00000000-0000-0000-0000-0000000119a1', '+5491100119006', true)$$), 'err 42501', r.rol || ' no inserta la marca')
  from unnest(array['web_reservas', 'bot_service', 'dashboard_service']) as r(rol);

-- ---------------------------------------------------------------------------
-- Unir y anonimizar
-- ---------------------------------------------------------------------------
insert into public.end_customers (id, tenant_id, phone, telefono_confiable) values
  -- principal sin número, absorbida del panel
  ('00000000-0000-0000-0000-00000000c001', '00000000-0000-0000-0000-0000000119a1', null, false),
  ('00000000-0000-0000-0000-00000000c002', '00000000-0000-0000-0000-0000000119a1', '+5491100119010', true),
  -- principal sin número, absorbida de la web
  ('00000000-0000-0000-0000-00000000c003', '00000000-0000-0000-0000-0000000119a1', null, false),
  ('00000000-0000-0000-0000-00000000c004', '00000000-0000-0000-0000-0000000119a1', '+5491100119011', false),
  -- el mismo número en las dos: principal de la web, absorbida del panel
  ('00000000-0000-0000-0000-00000000c005', '00000000-0000-0000-0000-0000000119a1', '+5491100119012', false),
  ('00000000-0000-0000-0000-00000000c006', '00000000-0000-0000-0000-0000000119a1', '+5491100119012', true),
  -- números distintos: la principal conserva el suyo y su marca
  ('00000000-0000-0000-0000-00000000c007', '00000000-0000-0000-0000-0000000119a1', '+5491100119013', false),
  ('00000000-0000-0000-0000-00000000c008', '00000000-0000-0000-0000-0000000119a1', '+5491100119014', true),
  -- para el intento de falsear la herencia
  ('00000000-0000-0000-0000-00000000c009', '00000000-0000-0000-0000-0000000119a1', '+5491100119015', false),
  ('00000000-0000-0000-0000-00000000c010', '00000000-0000-0000-0000-0000000119b1', '+5491100119016', true);

select is(pg_temp.unir('c001', 'c002'), 'ok', 'une una ficha sin número con una del panel');
select is(pg_temp.marca('c001'), true, 'hereda el número y su marca');
select is(pg_temp.marca('c002'), false, 'la ficha anonimizada no conserva la marca');
select is(pg_temp.unir('c003', 'c004'), 'ok', 'une con una ficha de la web');
select is(pg_temp.marca('c003'), false, 'un número heredado de la web sigue sin ser confiable');
select is(pg_temp.unir('c005', 'c006'), 'ok', 'une dos fichas con el mismo número');
select is(pg_temp.marca('c005'), true, 'el mismo número cargado por el negocio en la absorbida cuenta');
select is(pg_temp.unir('c007', 'c008'), 'ok', 'une dos fichas con números distintos');
select is(pg_temp.marca('c007'), false, 'la marca de otro número no pasa a la principal');

-- Una constancia que no viene del panel (la web no puede presentarse como 'staff': la base deduce el actor de su rol;
-- el recorrido con la conexión real de la web lo cubre la integración del bot).
select set_config('app.telefono_confiable_borrado', '00000000-0000-0000-0000-00000000c010 +5491100119015', true)
  is null as sin_salida \gset
select lives_ok($$select public.audit_log_append('00000000-0000-0000-0000-0000000119a1', 'web',
    '00000000-0000-0000-0000-00000000c009', 'customers_merged', 'end_customers', '00000000-0000-0000-0000-00000000c009',
    '{"absorbida_id": "00000000-0000-0000-0000-00000000c010"}'::jsonb)$$, 'constancia con actor web');
select is(pg_temp.marca('c009'), false, 'no marca el número como confiable');

select lives_ok($$select public.anonymize_end_customer_core('00000000-0000-0000-0000-00000000d001', 'bot', null)$$,
  'anonimiza una ficha con número confiable');
select is((select phone is null and not telefono_confiable from public.end_customers
            where id = '00000000-0000-0000-0000-00000000d001'), true, 'anonimizar limpia el número y la marca');
select is(pg_temp.marca('c010'), true, 'las fichas de otro negocio no cambian');

select * from finish();
rollback;
