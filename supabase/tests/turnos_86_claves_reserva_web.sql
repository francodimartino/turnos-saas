-- Claves de idempotencia de las reservas web: tabla claves_reserva_web y función reclamar_clave_reserva_web.
-- Con los roles reales: una clave nueva se registra, la repetida con el mismo pedido devuelve el turno ya creado, con
-- otro pedido es un conflicto, los casos límite (vacía, corta, larga, caracteres raros, nulos) dan siempre un
-- resultado de dominio y nunca un error, la misma clave en otra ficha o en otro negocio es independiente, ningún rol
-- salvo web_reservas ejecuta la función ni lee la tabla, y lo que tiene más de 24 horas no sobrevive ni cuenta.
-- La carrera de dos conexiones simultáneas con la misma clave está en
-- apps/web-backend/web_backend/tests/test_integracion_claves_reserva.py (pgTAP corre en una sola conexión).
begin;
select plan(71);

do $$
declare
  v_rol text;
begin
  foreach v_rol in array array['web_reservas', 'bot_service', 'dashboard_service', 'enviador', 'scheduler_job',
                               'purge_job'] loop
    execute format('grant %I to current_user with inherit false, set true', v_rol);
  end loop;
end
$$;

-- Ejecuta p_sql como p_rol con el tenant p_ctx ('' = sin contexto). Un select de un valor devuelve ese valor como
-- texto ('<null>' si es nulo); cualquier otra sentencia devuelve 'ok <filas>'. Un error devuelve 'err <sqlstate>'.
create function pg_temp.como(p_rol text, p_ctx text, p_sql text) returns text
language plpgsql as $$
declare
  v text;
  v_filas bigint;
begin
  execute format('set role %I', p_rol);
  perform set_config('app.current_tenant_id', coalesce(p_ctx, ''), true);
  begin
    if lower(left(ltrim(p_sql), 6)) = 'select' then
      execute p_sql into v;
      reset role;
      return coalesce(v, '<null>');
    end if;
    execute p_sql;
    get diagnostics v_filas = row_count;
    reset role;
    return 'ok ' || v_filas;
  exception when others then
    reset role;
    return 'err ' || sqlstate;
  end;
end
$$;

-- Reclama una clave (por defecto como web_reservas) y devuelve '<resultado>|<turno o ->'.
create function pg_temp.reclamar(p_ctx text, p_ficha text, p_clave text, p_huella text, p_turno text,
                                 p_rol text default 'web_reservas') returns text
language sql as $$
  select pg_temp.como(p_rol, p_ctx, format(
    $q$select resultado || '|' || coalesce(turno_id::text, '-')
         from public.reclamar_clave_reserva_web(%L::uuid, %L, %L, %L::uuid)$q$,
    p_ficha, p_clave, p_huella, p_turno));
$$;

insert into public.tenants (id, name, slug, status, deactivated_at) values
  ('00000000-0000-0000-0000-0000000086a1', 'A', 'claves-a', 'active', null),
  ('00000000-0000-0000-0000-0000000086b1', 'B', 'claves-b', 'active', null),
  ('00000000-0000-0000-0000-0000000086c1', 'C', 'claves-c', 'purging', now() - interval '100 days');
insert into public.professionals (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000086d1', '00000000-0000-0000-0000-0000000086a1', 'Ana'),
  ('00000000-0000-0000-0000-0000000086d2', '00000000-0000-0000-0000-0000000086b1', 'Beto'),
  ('00000000-0000-0000-0000-0000000086d3', '00000000-0000-0000-0000-0000000086c1', 'Carla');
insert into public.services (id, tenant_id, name, duration_minutes, price) values
  ('00000000-0000-0000-0000-0000000086e1', '00000000-0000-0000-0000-0000000086a1', 'Corte', 30, 100),
  ('00000000-0000-0000-0000-0000000086e2', '00000000-0000-0000-0000-0000000086b1', 'Tintura', 30, 100),
  ('00000000-0000-0000-0000-0000000086e3', '00000000-0000-0000-0000-0000000086c1', 'Peinado', 30, 100);
insert into public.end_customers (id, tenant_id, name) values
  ('00000000-0000-0000-0000-0000000086f1', '00000000-0000-0000-0000-0000000086a1', 'Ficha A1'),
  ('00000000-0000-0000-0000-0000000086f2', '00000000-0000-0000-0000-0000000086a1', 'Ficha A2'),
  ('00000000-0000-0000-0000-0000000086f3', '00000000-0000-0000-0000-0000000086b1', 'Ficha B1'),
  ('00000000-0000-0000-0000-0000000086f4', '00000000-0000-0000-0000-0000000086c1', 'Ficha C1');
-- Turnos a los que apuntan las claves (la web los inserta en la misma transacción que reclama la clave).
insert into public.bookings (id, tenant_id, end_customer_id, service_id, professional_id, time_range, status) values
  ('00000000-0000-0000-0000-000000860001', '00000000-0000-0000-0000-0000000086a1',
   '00000000-0000-0000-0000-0000000086f1', '00000000-0000-0000-0000-0000000086e1',
   '00000000-0000-0000-0000-0000000086d1', tstzrange('2031-03-03 10:00+00', '2031-03-03 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000860002', '00000000-0000-0000-0000-0000000086a1',
   '00000000-0000-0000-0000-0000000086f2', '00000000-0000-0000-0000-0000000086e1',
   '00000000-0000-0000-0000-0000000086d1', tstzrange('2031-03-03 11:00+00', '2031-03-03 11:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000860003', '00000000-0000-0000-0000-0000000086b1',
   '00000000-0000-0000-0000-0000000086f3', '00000000-0000-0000-0000-0000000086e2',
   '00000000-0000-0000-0000-0000000086d2', tstzrange('2031-03-03 10:00+00', '2031-03-03 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000860004', '00000000-0000-0000-0000-0000000086c1',
   '00000000-0000-0000-0000-0000000086f4', '00000000-0000-0000-0000-0000000086e3',
   '00000000-0000-0000-0000-0000000086d3', tstzrange('2031-03-03 10:00+00', '2031-03-03 10:30+00'), 'confirmed'),
  ('00000000-0000-0000-0000-000000860005', '00000000-0000-0000-0000-0000000086a1',
   '00000000-0000-0000-0000-0000000086f1', '00000000-0000-0000-0000-0000000086e1',
   '00000000-0000-0000-0000-0000000086d1', tstzrange('2031-03-03 12:00+00', '2031-03-03 12:30+00'), 'confirmed');

-- ---------------------------------------------------------------------------
-- La tabla y la función existen con la forma esperada
-- ---------------------------------------------------------------------------
select has_table('public', 'claves_reserva_web', 'existe la tabla de claves de idempotencia');  -- 1
select is((select array_agg(column_name::text order by ordinal_position)
             from information_schema.columns
            where table_schema = 'public' and table_name = 'claves_reserva_web'),
  array['tenant_id', 'end_customer_id', 'clave', 'booking_id', 'huella', 'created_at'],
  'la tabla guarda negocio, ficha, clave, turno, huella y fecha, y nada más');  -- 2
select is((select array_agg(a.attname::text order by k.ord)
             from pg_constraint c
             cross join lateral unnest(c.conkey) with ordinality as k(attnum, ord)
             join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.attnum
            where c.conrelid = 'public.claves_reserva_web'::regclass and c.contype = 'p'),
  array['tenant_id', 'end_customer_id', 'clave'], 'la unicidad es por (negocio, ficha, clave)');  -- 3
select ok((select relrowsecurity from pg_class where oid = 'public.claves_reserva_web'::regclass),
  'la tabla tiene RLS activada');  -- 4
select policies_are('public', 'claves_reserva_web', array['tenant_isolation', 'dueno_cruza_negocios'],
  'solo la policy de aislamiento por negocio y la del dueño de la tabla (FORCE RLS)');  -- 5
select ok((select p.prosecdef
                  and exists (select 1 from unnest(p.proconfig) c where c in ('search_path=""', 'search_path='))
             from pg_proc p
            where p.oid = 'public.reclamar_clave_reserva_web(uuid, text, text, uuid)'::regprocedure),
  'la función es SECURITY DEFINER con search_path vacío');  -- 6

-- ---------------------------------------------------------------------------
-- El turno de una clave tiene que existir al cerrar la transacción (FK diferida)
-- ---------------------------------------------------------------------------
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'sin-turno-0001', repeat('9', 64), '00000000-0000-0000-0000-000000869999'),
  'nueva|00000000-0000-0000-0000-000000869999', 'se puede reclamar antes de insertar el turno');  -- 7
select throws_ok($$set constraints all immediate$$, '23503', null,
  'si el turno nunca se inserta, la transacción no puede cerrar con la clave huérfana');  -- 8
delete from public.claves_reserva_web where clave = 'sin-turno-0001';

-- ---------------------------------------------------------------------------
-- Clave nueva, repetida y en conflicto
-- ---------------------------------------------------------------------------
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860001'),
  'nueva|00000000-0000-0000-0000-000000860001', 'una clave nueva queda registrada con el turno que se va a crear');  -- 9
select lives_ok($$set constraints all immediate$$, 'con el turno insertado la clave es válida al cerrar');  -- 10
set constraints all deferred;
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'repetida|00000000-0000-0000-0000-000000860001',
  'el reintento con el mismo pedido devuelve el turno ya creado, no el nuevo');  -- 11
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'repetida|00000000-0000-0000-0000-000000860001', 'y vuelve a devolverlo cuantas veces se repita');  -- 12
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('b', 64), '00000000-0000-0000-0000-000000860005'),
  'conflicto|-', 'la misma clave con otro pedido es un conflicto y no devuelve el turno anterior');  -- 13
select is((select count(*) from public.claves_reserva_web where clave = 'clave-reserva-0001'), 1::bigint,
  'ni el reintento ni el conflicto dejaron filas de más');  -- 14
select is((select huella from public.claves_reserva_web where clave = 'clave-reserva-0001'), repeat('a', 64),
  'el conflicto no pisó la huella original');  -- 15
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'repetida|00000000-0000-0000-0000-000000860001', 'tras el conflicto el pedido original sigue resolviendo igual');  -- 16

-- ---------------------------------------------------------------------------
-- Misma clave en otra ficha y en otro negocio: independientes
-- ---------------------------------------------------------------------------
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f2',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860002'),
  'nueva|00000000-0000-0000-0000-000000860002', 'la misma clave en otra ficha del negocio es una reserva distinta');  -- 17
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086b1', '00000000-0000-0000-0000-0000000086f3',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860003'),
  'nueva|00000000-0000-0000-0000-000000860003', 'la misma clave en otro negocio es una reserva distinta');  -- 18
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086b1', '00000000-0000-0000-0000-0000000086f3',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'repetida|00000000-0000-0000-0000-000000860003', 'y su reintento devuelve el turno de ese negocio');  -- 19
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'repetida|00000000-0000-0000-0000-000000860001', 'lo de A no cambió por lo que hizo B');  -- 20

-- Aislamiento: una ficha de otro negocio no se puede usar con el contexto propio
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f3',
  'clave-reserva-0002', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'ficha_inexistente|-', 'con el contexto de A no se reclama una clave a nombre de una ficha de B');  -- 21
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086b1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'ficha_inexistente|-', 'ni con el contexto de B se alcanza una clave de una ficha de A');  -- 22
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086ff',
  'clave-reserva-0002', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'ficha_inexistente|-', 'una ficha que no existe es un error de dominio');  -- 23
select is((select count(*) from public.claves_reserva_web where tenant_id = '00000000-0000-0000-0000-0000000086a1'),
  2::bigint, 'A tiene exactamente sus dos claves (fichas A1 y A2)');  -- 24
select is((select count(*) from public.claves_reserva_web where tenant_id = '00000000-0000-0000-0000-0000000086b1'),
  1::bigint, 'B tiene exactamente la suya');  -- 25

-- ---------------------------------------------------------------------------
-- Casos límite de entrada: siempre un resultado de dominio, nunca un error
-- ---------------------------------------------------------------------------
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  '', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-', 'clave vacía');  -- 26
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  null, repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-', 'clave nula');  -- 27
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  '        ', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave de solo espacios');  -- 28
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  repeat('a', 7), repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave de 7 caracteres (una menos que el mínimo)');  -- 29
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  repeat('a', 129), repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave de 129 caracteres (una más que el máximo)');  -- 30
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  repeat('a', 100000), repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave descomunal');  -- 31
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave con espacios', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave con espacios');  -- 32
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  E'clave-valida-01\n', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave con salto de línea final');  -- 33
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-ñandú-01', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'clave_invalida|-',
  'clave con caracteres fuera de ASCII');  -- 34
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  $$x'; drop table public.bookings; --$$, repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'clave_invalida|-', 'clave con intento de inyección');  -- 35
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  repeat('a', 8), repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'nueva|00000000-0000-0000-0000-000000860005', 'clave de 8 caracteres (el mínimo) es válida');  -- 36
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f2',
  repeat('B', 128), repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'nueva|00000000-0000-0000-0000-000000860005', 'clave de 128 caracteres (el máximo) es válida');  -- 37
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f2',
  '3f2b8c1e-7d4a-4e9b-9c0f-1a2b3c4d5e6f', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'nueva|00000000-0000-0000-0000-000000860005', 'un UUID con guiones es una clave válida');  -- 38
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f2',
  'CLAVE-reserva-0001', repeat('a', 64), '00000000-0000-0000-0000-000000860005'),
  'nueva|00000000-0000-0000-0000-000000860005', 'las claves distinguen mayúsculas de minúsculas');  -- 39
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', null, '00000000-0000-0000-0000-000000860005'), 'huella_invalida|-', 'huella nula');  -- 40
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', '', '00000000-0000-0000-0000-000000860005'), 'huella_invalida|-', 'huella vacía');  -- 41
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('a', 63), '00000000-0000-0000-0000-000000860005'), 'huella_invalida|-',
  'huella de 63 caracteres');  -- 42
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('a', 65), '00000000-0000-0000-0000-000000860005'), 'huella_invalida|-',
  'huella de 65 caracteres');  -- 43
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('A', 64), '00000000-0000-0000-0000-000000860005'), 'huella_invalida|-',
  'huella con mayúsculas (la canónica es hexadecimal en minúsculas)');  -- 44
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('g', 64), '00000000-0000-0000-0000-000000860005'), 'huella_invalida|-',
  'huella que no es hexadecimal');  -- 45
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', null,
  'clave-reserva-0003', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'pedido_invalido|-',
  'ficha nula');  -- 46
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('a', 64), null), 'pedido_invalido|-', 'turno nulo');  -- 47
select is((select count(*) from public.claves_reserva_web
            where clave in ('clave-reserva-0003', 'clave-reserva-0002')), 0::bigint,
  'ninguna entrada inválida dejó una fila');  -- 48
select is(pg_temp.reclamar('', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'err 42501',
  'sin contexto de negocio la función se niega');  -- 49
select is(pg_temp.reclamar(null, '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0003', repeat('a', 64), '00000000-0000-0000-0000-000000860005'), 'err 42501',
  'con el contexto nulo también');  -- 50

-- ---------------------------------------------------------------------------
-- Privilegios: solo web_reservas ejecuta la función y nadie toca la tabla
-- ---------------------------------------------------------------------------
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0004', repeat('a', 64), '00000000-0000-0000-0000-000000860005', 'bot_service'), 'err 42501',
  'bot_service no ejecuta la función');  -- 51
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0004', repeat('a', 64), '00000000-0000-0000-0000-000000860005', 'dashboard_service'), 'err 42501',
  'dashboard_service no ejecuta la función');  -- 52
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0004', repeat('a', 64), '00000000-0000-0000-0000-000000860005', 'enviador'), 'err 42501',
  'enviador no ejecuta la función');  -- 53
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0004', repeat('a', 64), '00000000-0000-0000-0000-000000860005', 'scheduler_job'), 'err 42501',
  'scheduler_job no ejecuta la función');  -- 54
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reserva-0004', repeat('a', 64), '00000000-0000-0000-0000-000000860005', 'purge_job'), 'err 42501',
  'purge_job no ejecuta la función');  -- 55
select is_empty($$select r from unnest(array['anon', 'authenticated', 'service_role']) r
                   where has_function_privilege(r, 'public.reclamar_clave_reserva_web(uuid, text, text, uuid)',
                                                'execute')$$,
  'los roles de Supabase no ejecutan la función');  -- 56
select is((select count(*) from public.claves_reserva_web where clave = 'clave-reserva-0004'), 0::bigint,
  'los intentos rechazados no dejaron filas');  -- 57
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000086a1',
  'select count(*) from public.claves_reserva_web'), 'err 42501', 'web_reservas no lee la tabla directamente');  -- 58
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000086a1',
  $q$insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella)
     values ('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1', 'directa-0001',
             '00000000-0000-0000-0000-000000860005', repeat('a', 64))$q$), 'err 42501',
  'web_reservas no inserta en la tabla: solo por la función');  -- 59
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000086a1',
  $q$update public.claves_reserva_web set huella = repeat('c', 64)$q$), 'err 42501',
  'web_reservas no cambia la huella de una clave');  -- 60
select is(pg_temp.como('web_reservas', '00000000-0000-0000-0000-0000000086a1',
  'delete from public.claves_reserva_web'), 'err 42501', 'web_reservas no borra claves');  -- 61
select is(pg_temp.como('bot_service', '00000000-0000-0000-0000-0000000086a1',
  'select count(*) from public.claves_reserva_web'), 'err 42501', 'bot_service no lee la tabla');  -- 62
select is(pg_temp.como('dashboard_service', '00000000-0000-0000-0000-0000000086a1',
  'select count(*) from public.claves_reserva_web'), 'err 42501', 'dashboard_service no lee la tabla');  -- 63
select is_empty($$select r from unnest(array['anon', 'authenticated', 'service_role', 'enviador', 'scheduler_job',
                                             'purge_job', 'bot_service', 'dashboard_service', 'web_reservas']) r
                   where has_table_privilege(r, 'public.claves_reserva_web',
                                             'select, insert, update, delete, truncate, references, trigger')$$,
  'ningún rol de aplicación ni de Supabase tiene privilegios sobre la tabla');  -- 64

-- ---------------------------------------------------------------------------
-- Retención: 24 horas
-- ---------------------------------------------------------------------------
insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella, created_at) values
  ('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1', 'clave-vencida-001',
   '00000000-0000-0000-0000-000000860001', repeat('d', 64), now() - interval '25 hours'),
  ('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1', 'clave-reciente-01',
   '00000000-0000-0000-0000-000000860001', repeat('d', 64), now() - interval '23 hours'),
  ('00000000-0000-0000-0000-0000000086b1', '00000000-0000-0000-0000-0000000086f3', 'clave-vencida-002',
   '00000000-0000-0000-0000-000000860003', repeat('d', 64), now() - interval '48 hours');
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-vencida-001', repeat('e', 64), '00000000-0000-0000-0000-000000860005'),
  'nueva|00000000-0000-0000-0000-000000860005', 'una clave de hace 25 horas ya no cuenta: se reutiliza como nueva');  -- 65
select is((select count(*) from public.claves_reserva_web where clave = 'clave-vencida-002'), 0::bigint,
  'cada reclamo borra las claves de más de 24 horas de cualquier negocio, también las de otros');  -- 66
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086a1', '00000000-0000-0000-0000-0000000086f1',
  'clave-reciente-01', repeat('d', 64), '00000000-0000-0000-0000-000000860005'),
  'repetida|00000000-0000-0000-0000-000000860001', 'una clave de hace 23 horas sigue valiendo');  -- 67
select is((select count(*) from public.claves_reserva_web where created_at < now() - interval '24 hours'), 0::bigint,
  'no queda ninguna clave con más de 24 horas');  -- 68

-- ---------------------------------------------------------------------------
-- Purga de un negocio
-- ---------------------------------------------------------------------------
select is(pg_temp.reclamar('00000000-0000-0000-0000-0000000086c1', '00000000-0000-0000-0000-0000000086f4',
  'clave-reserva-0005', repeat('a', 64), '00000000-0000-0000-0000-000000860004'),
  'nueva|00000000-0000-0000-0000-000000860004', 'el negocio a purgar tiene una clave');  -- 69
update public.tenants set status = 'purged' where id = '00000000-0000-0000-0000-0000000086c1';
select is((select count(*) from public.claves_reserva_web where tenant_id = '00000000-0000-0000-0000-0000000086c1'),
  0::bigint, 'al purgar el negocio no queda ninguna clave suya');  -- 70
select cmp_ok((select count(*) from public.claves_reserva_web where tenant_id = '00000000-0000-0000-0000-0000000086a1'),
  '>', 0::bigint, 'la purga de un negocio no toca las claves de otros');  -- 71

select * from finish();
rollback;
