-- La limpieza que anota la fila de un traspaso superado (`registrar_sobrante_calendar` con motivo `traspaso`).
--
-- Qué prueba: no se anota si el destino no pudo crear el evento (nunca conectó Calendar, o lo desconectó antes de que se
-- encolara la fila); sí se anota si lo tiene conectado o lo desconectó después; y los otros motivos no cambian.
begin;
select plan(6);

insert into public.tenants (id, name, slug, status)
values ('00000000-0000-0000-0000-0000013400a1', 'T', 'sobrante-134', 'active');
-- 1 nunca conectó; 2 tiene conexión; 3 la desconecta después de encolar; 4 la desconectó antes.
insert into public.professionals (id, tenant_id, name)
select ('00000000-0000-0000-0000-0000013400b' || n)::uuid, '00000000-0000-0000-0000-0000013400a1', 'P' || n
  from generate_series(1, 4) n;
insert into public.tenant_integrations (tenant_id, integration_type, professional_id)
select '00000000-0000-0000-0000-0000013400a1', 'google_calendar', ('00000000-0000-0000-0000-0000013400b' || n)::uuid
  from generate_series(2, 4) n;
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013400b4';
update public.calendar_conexiones set desconectada_at = now() - interval '1 day'
 where professional_id = '00000000-0000-0000-0000-0000013400b4';
insert into public.notification_outbox (id, tenant_id, destino, template, params)
values ('00000000-0000-0000-0000-0000013400c1', '00000000-0000-0000-0000-0000013400a1', 'negocio',
        'sincronizacion_calendar', '{}');
delete from public.tenant_integrations where professional_id = '00000000-0000-0000-0000-0000013400b3';
do $$ begin perform set_config('app.current_tenant_id', '00000000-0000-0000-0000-0000013400a1', true); end $$;

create function pg_temp.registrar(p_perfil int, p_motivo text default 'traspaso') returns boolean language sql as $$
  select public.registrar_sobrante_calendar('00000000-0000-0000-0000-0000013400c1', p_motivo || '-' || p_perfil,
    p_motivo, ('00000000-0000-0000-0000-0000013400b' || p_perfil)::uuid)
$$;
create function pg_temp.anotado(p_evento text) returns boolean language sql as $$
  select exists (select 1 from public.audit_log
                  where tenant_id = '00000000-0000-0000-0000-0000013400a1' and action = 'calendar_scrub_failed'
                    and metadata ->> 'event_id' = p_evento)
$$;

select is((select bool_and(pg_temp.registrar(n)) from generate_series(1, 4) n), true, 'todas se dan por atendidas');
select is(pg_temp.anotado('traspaso-1'), false, 'quien nunca conectó Calendar no tiene limpieza');
select is(pg_temp.anotado('traspaso-2'), true, 'con Calendar conectado, se anota');
select is(pg_temp.anotado('traspaso-3'), true, 'si lo desconectó después de encolada la fila, pudo crearlo: se anota');
select is(pg_temp.anotado('traspaso-4'), false, 'si lo desconectó antes, no pudo crearlo');
select ok(pg_temp.registrar(1, 'reclamo_perdido') and pg_temp.anotado('reclamo_perdido-1'),
  'los otros motivos se anotan como siempre');

select * from finish();
rollback;
