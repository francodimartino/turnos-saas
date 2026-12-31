-- Poda del tope general de pedidos de código desde el job de vencimiento.
--
-- `pedidos_codigo_web_global` guarda huellas (HMAC) de email y de IP de los topes anti-abuso y solo se limpiaba dentro
-- de `registrar_pedido_codigo_global`, es decir, cuando entraba otro pedido: sin pedidos nuevos las filas quedaban
-- para siempre (Ley 25.326: no se guarda un dato personal más tiempo del necesario). El job de vencimiento, que corre
-- cada 15 minutos, las borra ahora con esta función.
--
-- Se borran las filas de más de una hora, la misma condición que usa `registrar_pedido_codigo_global`: ya no cuentan
-- para ningún tope. Plazo real: 60 minutos más el intervalo del job.
--
-- La tabla no es de ningún negocio y tiene FORCE RLS: la función declara la capacidad `resolucion`, la única que su
-- policy `dueno_cruza_negocios` acepta. Lotes de 1000 con FOR UPDATE SKIP LOCKED y hasta 100 lotes por corrida: solo
-- toma locks de las filas que borra. La migración no borra datos: solo define la función.
--
-- Volver atrás: drop function public.podar_pedidos_codigo_web_global();

create function public.podar_pedidos_codigo_web_global()
returns integer
language plpgsql
security definer
set search_path = ''
set application_name = 'cruza_negocios:resolucion'
as $$
declare
  v_lote constant integer := 1000;
  v_max_lotes constant integer := 100;
  v_borradas integer;
  v_lotes integer := 0;
  v_total integer := 0;
begin
  loop
    delete from public.pedidos_codigo_web_global p
     using (select x.id from public.pedidos_codigo_web_global x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where p.id = l.id;
    get diagnostics v_borradas = row_count;
    v_total := v_total + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return v_total;
end
$$;

revoke all on function public.podar_pedidos_codigo_web_global() from public, anon, authenticated, service_role;
grant execute on function public.podar_pedidos_codigo_web_global() to scheduler_job;
