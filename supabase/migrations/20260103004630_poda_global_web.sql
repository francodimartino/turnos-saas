-- Poda global de los datos efímeros de la web, para el job programado.
-- Migración sin pérdida de datos útiles: solo borra lo que ya superó su retención documentada. Reemplaza a
-- podar_codigos_web_vencidos (que solo cubría codigos_web y nadie ejecutaba) por podar_datos_web_vencidos.
--
-- Problema: las tablas efímeras de la web solo se podaban cuando entraba una fila nueva del mismo negocio (o, las
-- claves, cuando alguien reservaba). Un negocio sin tráfico conservaba sus registros más allá de lo que dice
-- ARCHITECTURE.md (Ley 25.326: no se guarda un dato personal más tiempo del necesario). Ahora el job programado los
-- borra en todos los negocios, haya o no tráfico.
--
-- Retención (la misma que ya aplican las podas por negocio):
--   codigos_web, reservas_web_ip, fallos_codigo_web : una hora desde su creación (created_at < now() - 1 hora)
--   claves_reserva_web                              : 24 horas desde su creación
-- Un registro de exactamente una hora (o 24 horas) todavía se conserva; se borra recién cuando la supera.
--
-- Concurrencia: la poda no espera ni choca con los pedidos en curso. Cada tabla se borra de a lotes de 1000 filas, y
-- cada lote toma sus filas con FOR UPDATE SKIP LOCKED: una fila que otra transacción tiene tomada (una reserva que la
-- está leyendo o borrando) se salta y queda para la próxima corrida. Así nunca espera un lock ajeno y no puede formar
-- un interbloqueo con las reservas, que también podan (reclamar_clave_reserva_web) o insertan. Cada corrida borra como
-- máximo 100 lotes por tabla (100 mil filas) para no mantener una transacción larga; lo que sobre lo borra la
-- siguiente.
--
-- Resultado: una fila con cuántos registros se borraron de cada tabla (codigos, reservas_ip, fallos, claves). Ninguna
-- entrada la puede hacer fallar: no recibe parámetros ni depende del contexto de negocio.
--
-- Privilegios: SECURITY DEFINER, search_path vacío, EXECUTE solo para scheduler_job (el rol del job programado, que
-- opera solo por funciones). Ningún rol de la web, el bot ni el panel la ejecuta.
--
-- Volver atrás: drop function public.podar_datos_web_vencidos();
--   y recrear podar_codigos_web_vencidos como en 20260103004350 (nadie la ejecutaba).

drop function public.podar_codigos_web_vencidos();

create function public.podar_datos_web_vencidos()
returns table (codigos integer, reservas_ip integer, fallos integer, claves integer)
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_lote constant integer := 1000;
  v_max_lotes constant integer := 100;
  v_borradas integer;
  v_lotes integer;
  v_codigos integer := 0;
  v_reservas_ip integer := 0;
  v_fallos integer := 0;
  v_claves integer := 0;
begin
  v_lotes := 0;
  loop
    delete from public.codigos_web c
     using (select x.id from public.codigos_web x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where c.id = l.id;
    get diagnostics v_borradas = row_count;
    v_codigos := v_codigos + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.reservas_web_ip r
     using (select x.id from public.reservas_web_ip x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where r.id = l.id;
    get diagnostics v_borradas = row_count;
    v_reservas_ip := v_reservas_ip + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.fallos_codigo_web f
     using (select x.id from public.fallos_codigo_web x
             where x.created_at < now() - interval '1 hour'
             limit v_lote
               for update skip locked) l
     where f.id = l.id;
    get diagnostics v_borradas = row_count;
    v_fallos := v_fallos + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.claves_reserva_web k
     using (select x.tenant_id, x.end_customer_id, x.clave from public.claves_reserva_web x
             where x.created_at < now() - interval '24 hours'
             limit v_lote
               for update skip locked) l
     where k.tenant_id = l.tenant_id and k.end_customer_id = l.end_customer_id and k.clave = l.clave;
    get diagnostics v_borradas = row_count;
    v_claves := v_claves + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return query select v_codigos, v_reservas_ip, v_fallos, v_claves;
end
$$;

revoke all on function public.podar_datos_web_vencidos() from public, anon, authenticated, service_role;
grant execute on function public.podar_datos_web_vencidos() to scheduler_job;
