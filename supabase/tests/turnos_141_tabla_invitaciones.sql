-- Tabla completa de las invitaciones de una cuenta (§2.9): qué muestra la lista, qué se puede aceptar y qué acepta la
-- confirmación del email, para cada combinación, y que las tres coincidan.
--
-- Cada negocio de una combinación es un texto con sus filas de la más vieja a la más nueva. En minúscula, la fila de la
-- cuenta (a lo sumo una por negocio); en mayúscula, una sin cuenta:
--   p pendiente   d desactivada (se había aceptado)   r retirada (sin aceptar)   m aceptada y activa
--   q owner pendiente   e owner de baja (había aceptado)   f owner de baja sin aceptar   o owner aceptado y activo
--   P/D/R invitación al email de la cuenta: pendiente, desactivada, retirada
--   X pendiente a otro email (el anterior)   W/Z owner sin cuenta de un alta fallida: pendiente, aceptada
-- Y el negocio está activo (a), suspendido (s), dado de baja (i) o en purga (g).
begin;
select plan(17);

create temp table perfil as
  with s(t) as (
    select ''
    union all select a from unnest(array['P', 'D', 'R', 'X', 'W', 'Z']) a
    union all select a || b from unnest(array['P', 'D', 'R']) a, unnest(array['P', 'D', 'R']) b
    union all select unnest(array['PX', 'XP', 'PW', 'WP', 'PZ', 'ZP']))
  select t as perfil from s
  union
  select substr(s.t, 1, i) || o || substr(s.t, i + 1)
    from s cross join unnest(array['p', 'd', 'r', 'm', 'q', 'e', 'f', 'o']) o
    cross join lateral generate_series(0, length(s.t)) i;

create temp table combo (n serial, p1 text, e1 text, p2 text, e2 text, p3 text, e3 text);
-- Dentro de un negocio: todas las filas, en todos los órdenes, con el negocio en cada estado
insert into combo (p1, e1, p2, e2, p3, e3)
  select p.perfil, e, '', 'a', '', 'a' from perfil p, unnest(array['a', 's', 'i', 'g']) e;
-- Entre negocios: de a dos, más un tercero sin nada, ya aceptado, con una invitación con cuenta o sin cuenta
insert into combo (p1, e1, p2, e2, p3, e3)
  with rep(p, e) as (values ('', 'a'), ('p', 'a'), ('P', 'a'), ('pP', 'a'), ('m', 'a'), ('r', 'a'), ('p', 's'),
                            ('P', 's'), ('m', 's'), ('p', 'g'), ('P', 'g'),
                            ('q', 'a'), ('o', 'a'), ('e', 'a'), ('qP', 'a'), ('eP', 'a'), ('X', 'a'), ('p', 'i'))
  select x.p, x.e, y.p, y.e, z, 'a' from rep x, rep y, unnest(array['', 'm', 'p', 'P']) z;

-- Negocios compartidos entre combinaciones (en doce tandas, para que ninguno junte demasiadas filas): cada combinación
-- tiene su cuenta y su email
insert into public.tenants (id, name, slug, status, deactivated_at)
  select md5('t121-' || k || e || s)::uuid, k || e, 'tabla-121-' || k || e || '-' || s,
         case e when 'a' then 'active' when 's' then 'suspended' when 'i' then 'inactive' else 'purging' end,
         case when e in ('i', 'g') then now() - interval '60 days' end
    from generate_series(1, 3) k, unnest(array['a', 's', 'i', 'g']) e, generate_series(0, 11) s;
insert into auth.users (id, email, email_confirmed_at)
  select md5('c121-' || n)::uuid, 'tabla' || n || '-121@ejemplo.invalid', now() from combo;

create temp table fila as
  select c.n, b.k, b.e, i as pos, substr(b.p, i, 1) as letra, b.k || substr(b.p, i, 1) || i as rotulo,
         md5('f121-' || c.n || '-' || b.k || '-' || i)::uuid as id
    from combo c
    cross join lateral (values (1, c.p1, c.e1), (2, c.p2, c.e2), (3, c.p3, c.e3)) b(k, p, e)
    cross join lateral generate_series(1, length(b.p)) i;
create index on fila (n);
create index on fila (id);

-- para que buscar por email no recorra toda la tabla en cada medida
create index on public.tenant_users (lower(pending_invite_email));
insert into public.tenant_users
    (id, tenant_id, auth_user_id, is_owner, pending_invite_email, is_active, aceptada_at, invitada_at)
  select f.id, md5('t121-' || f.k || f.e || (f.n % 12))::uuid,
         case when f.letra = lower(f.letra) then md5('c121-' || f.n)::uuid end,
         f.letra in ('q', 'e', 'f', 'o', 'W', 'Z'),
         case when f.letra = 'X' then 'anterior' || f.n || '-121@ejemplo.invalid'
              when f.letra = upper(f.letra) then 'Tabla' || f.n || '-121@ejemplo.invalid' end,
         f.letra in ('p', 'm', 'q', 'o', 'P', 'X', 'W', 'Z'),
         case when f.letra in ('m', 'd', 'e', 'o', 'D', 'Z') then now() end,
         timestamptz '2026-01-01' + f.pos * interval '1 minute'
    from fila f;
analyze public.tenant_users;

create temp table resultado (n int primary key, lista text, acepta text, confirma text);

-- Las tres medidas de cada combinación; lo que aceptan se deshace antes de la medida siguiente
do $$
declare
  c record;
  f record;
  v_cuenta uuid;
  v_lista text;
  v_acepta text;
  v_confirma text;
  v_si boolean;
begin
  for c in select n from combo order by n loop
    v_cuenta := md5('c121-' || c.n)::uuid;
    perform set_config('app.current_actor_id', v_cuenta::text, true);
    select coalesce(string_agg(x.rotulo, ',' order by x.rotulo), '') into v_lista
      from public.listar_invitaciones_de_cuenta() i join fila x on x.id = i.tenant_user_id;

    v_acepta := '';
    for f in select id, rotulo from fila where n = c.n order by rotulo loop
      begin
        select a.aceptada_ahora into v_si from public.aceptar_pertenencia(f.id) a;
        if v_si then
          v_acepta := concat_ws(',', nullif(v_acepta, ''), f.rotulo);
        end if;
        raise exception using errcode = 'P0999';
      exception
        when sqlstate 'P0999' then null;
        when others then v_acepta := concat_ws(',', nullif(v_acepta, ''), f.rotulo || ':' || sqlstate);
      end;
    end loop;

    begin
      update auth.users set email_confirmed_at = null where id = v_cuenta;
      update auth.users set email_confirmed_at = now() where id = v_cuenta;
      select coalesce(string_agg(x.rotulo, ',' order by x.rotulo), '') into v_confirma
        from fila x join public.tenant_users tu on tu.id = x.id
       where x.n = c.n and x.letra not in ('m', 'd', 'e', 'o', 'D', 'Z') and tu.aceptada_at is not null;
      raise exception using errcode = 'P0999';
    exception
      when sqlstate 'P0999' then null;
      when others then v_confirma := 'err ' || sqlstate;
    end;
    insert into resultado values (c.n, v_lista, v_acepta, v_confirma);
  end loop;
  perform set_config('app.current_actor_id', '', true);
end
$$;

-- La regla, escrita aparte: por negocio no dado de baja vale la membresía aceptada o, sin ella, la invitación
-- pendiente y activa más nueva entre la fila de la cuenta y las de su email. Excepción: con una fila de owner en ese
-- negocio, como esté, no hay otra que la propia
create temp table vale as
  select distinct on (n, k) n, k, e, letra, rotulo
    from fila f
   where e in ('a', 's')
     and (letra in ('m', 'o', 'p', 'q')
          or (letra = 'P' and not exists (
                select 1 from fila x where x.n = f.n and x.k = f.k and x.letra in ('q', 'e', 'f', 'o'))))
   order by n, k, (letra in ('m', 'o')) desc, pos desc;

create temp table tabla as
  select c.n, format('%s(%s) %s(%s) %s(%s)', c.p1, c.e1, c.p2, c.e2, c.p3, c.e3) as combinacion,
         c.p1, c.e1, c.p2, c.e2, c.p3, c.e3, r.lista, r.acepta, r.confirma,
         -- se ofrece lo pendiente de los negocios activos
         coalesce((select string_agg(v.rotulo, ',' order by v.rotulo) from vale v
                    where v.n = c.n and v.e = 'a' and v.letra not in ('m', 'o')), '') as lista_esperada,
         -- se acepta sola únicamente si en todo el conjunto hay una, y es de la fila de la cuenta
         coalesce((select max(v.rotulo) from vale v where v.n = c.n
                   having count(*) = 1 and max(v.letra) in ('p', 'q')), '') as confirma_esperada
    from combo c join resultado r using (n);

select is((select count(*)::int from tabla), 3240, 'la tabla tiene todas las combinaciones');
select is_empty(
  $$select combinacion, lista, lista_esperada from tabla where lista is distinct from lista_esperada order by n limit 20$$,
  'la lista muestra una invitación por negocio activo: la que vale');
select is_empty(
  $$select combinacion, acepta, lista from tabla where acepta is distinct from lista order by n limit 20$$,
  'se puede aceptar exactamente lo que muestra la lista');
select is_empty(
  $$select combinacion, confirma, confirma_esperada from tabla
     where confirma is distinct from confirma_esperada order by n limit 20$$,
  'confirmar el email acepta sola solo cuando en todo el conjunto hay una');
-- Lo que acepta la confirmación está en la lista, salvo en un negocio suspendido, que no se ofrece
select is_empty(
  $$select t.combinacion, t.confirma, t.lista from tabla t join vale v on v.n = t.n and v.rotulo = t.confirma
     where v.e = 'a' and t.lista is distinct from t.confirma order by t.n limit 20$$,
  'lo que acepta la confirmación es lo único que muestra la lista');

-- Casos a la vista
create function pg_temp.caso(p1 text, e1 text, p2 text, e2 text, p3 text default '') returns text language sql as
  $$select 'lista=' || lista || ' confirma=' || confirma from tabla t
     where t.p1 = $1 and t.e1 = $2 and t.p2 = $3 and t.e2 = $4 and t.p3 = $5 order by n limit 1$$;
select is(pg_temp.caso('p', 'a', '', 'a'), 'lista=1p1 confirma=1p1', 'una sola, con cuenta');
select is(pg_temp.caso('P', 'a', '', 'a'), 'lista=1P1 confirma=', 'una sola, sin cuenta: la acepta la persona');
select is(pg_temp.caso('p', 'a', 'P', 'a'), 'lista=1p1,2P1 confirma=', 'con cuenta en uno y sin cuenta en otro');
select is(pg_temp.caso('p', 'a', 'P', 's'), 'lista=1p1 confirma=', 'la de un negocio suspendido también cuenta');
select is(pg_temp.caso('p', 'a', 'P', 'g'), 'lista=1p1 confirma=1p1', 'la de un negocio en purga no');
select is(pg_temp.caso('p', 'a', 'm', 'a'), 'lista=1p1 confirma=', 'ya aceptada en otro negocio');
select is(pg_temp.caso('pP', 'a', '', 'a'), 'lista=1P2 confirma=', 'en el mismo negocio vale la más nueva');
select is(pg_temp.caso('r', 'a', 'p', 'a'), 'lista=2p1 confirma=2p1', 'una retirada no cuenta');

select is(pg_temp.caso('qP', 'a', '', 'a'), 'lista=1q1 confirma=1q1', 'con owner pendiente vale solo la de owner');
select is(pg_temp.caso('eP', 'a', '', 'a'), 'lista= confirma=', 'con owner de baja no hay nada en ese negocio');
select is(pg_temp.caso('o', 'a', 'p', 'a'), 'lista=2p1 confirma=', 'ser owner en otro negocio cuenta como ya aceptada');
select is(pg_temp.caso('X', 'a', 'p', 'a'), 'lista=2p1 confirma=2p1', 'una invitación a otro email no cuenta');

select * from finish();
rollback;
