-- Tope general de pedidos de código por email, sumando todos los negocios.
-- Migración aditiva: una tabla nueva, una función y los privilegios de esa función.
--
-- Los topes por email y por IP de `codigos_web` valen por negocio: con N negocios una misma persona podría recibir N
-- veces el tope. Para contar entre negocios hace falta un registro que no sea de ningún negocio, y a la vez la web no
-- puede leer ni relacionar nada entre negocios (todas sus tablas tienen RLS por negocio). Por eso:
--   * `pedidos_codigo_web_global` NO lleva `tenant_id` (excepción deliberada a la regla de que toda tabla de datos del
--     producto es de un negocio): una fila por pedido admitido, solo con un HMAC del email que el servicio calcula con
--     un dominio propio y sin el negocio, así que no coincide con el `email_hash` de `codigos_web` ni permite ligar el
--     email a una ficha. Tiene RLS activada y ninguna policy, y ningún rol de aplicación tiene privilegios sobre ella.
--   * La única puerta es `registrar_pedido_codigo_global(email_hash, limite)`: SECURITY DEFINER que, en un solo paso,
--     cuenta los pedidos de la última hora y, si hay lugar, registra el nuevo. Devuelve solo si se admitió y cuántos
--     segundos esperar; nunca devuelve filas, conteos ni otros emails. EXECUTE solo para `web_reservas`.
--   * Vencimiento: cada llamada borra, de todos los emails, los registros de más de una hora (sin esperar filas
--     bloqueadas por otra transacción), así que no depende de que vuelva el mismo negocio ni el mismo email.
-- Lock: la función toma `pg_advisory_xact_lock` con la clave `global:<hash>`, siempre después de los locks por negocio
-- del pedido (`email:` e `ip:`) y sin tomar ninguno más: nadie que tenga este lock espera por otro, así que no puede
-- cerrar un ciclo con los demás.

create table public.pedidos_codigo_web_global (
  id uuid primary key default gen_random_uuid(),
  email_hash text not null check (email_hash ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now()
);

create index pedidos_codigo_web_global_email_idx on public.pedidos_codigo_web_global (email_hash, created_at desc);
create index pedidos_codigo_web_global_created_idx on public.pedidos_codigo_web_global (created_at);

alter table public.pedidos_codigo_web_global enable row level security;

revoke all on public.pedidos_codigo_web_global from public, anon, authenticated, service_role, web_reservas;

create function public.registrar_pedido_codigo_global(p_email_hash text, p_limite integer)
returns table (admitido boolean, espera_seg integer)
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_espera integer;
begin
  if p_email_hash is null or p_email_hash !~ '^[0-9a-f]{64}$' or p_limite is null or p_limite < 1 then
    raise exception 'argumentos invalidos' using errcode = '22023';
  end if;

  perform pg_advisory_xact_lock(hashtextextended('global:' || p_email_hash, 0));

  delete from public.pedidos_codigo_web_global
   where id in (
     select p.id from public.pedidos_codigo_web_global p
      where p.created_at < now() - interval '1 hour'
      for update skip locked);

  select greatest(1, ceil(extract(epoch from (p.created_at + interval '1 hour' - now()))))::integer
    into v_espera
    from public.pedidos_codigo_web_global p
   where p.email_hash = p_email_hash and p.created_at > now() - interval '1 hour'
   order by p.created_at desc
  offset (p_limite - 1)
   limit 1;

  if v_espera is not null then
    return query select false, v_espera;
    return;
  end if;

  insert into public.pedidos_codigo_web_global (email_hash) values (p_email_hash);
  return query select true, 0;
end
$$;

revoke all on function public.registrar_pedido_codigo_global(text, integer)
  from public, anon, authenticated, service_role;
grant execute on function public.registrar_pedido_codigo_global(text, integer) to web_reservas;
