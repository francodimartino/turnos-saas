-- Poda de las sesiones de la web de reservas que ya no valen.
--
-- Las filas de `sesiones_web` vencidas o cerradas no se borraban nunca: solo desaparecían al anonimizar la ficha, al
-- cambiar su email o al purgar el negocio (Ley 25.326: no se guarda un dato personal más tiempo del necesario). La
-- poda global que corre el job de vencimiento cada 15 minutos (`podar_datos_web_vencidos`) las borra ahora, en todos
-- los negocios.
--
-- Retención: 24 horas desde que la sesión dejó de valer, por la causa que sea (las mismas de `sesion_web_vigente`):
--   cerrada            : revocada_at
--   vencida            : expira_at
--   14 días sin uso    : ultimo_uso_at + 14 días
--   30 días de creada  : created_at + 30 días
-- Una sesión vigente no cumple ninguna. Una de exactamente 24 horas en ese estado todavía se conserva.
--
-- La firma de la función no cambia (el job y sus permisos siguen igual), por lo que las sesiones borradas no se
-- informan en el resultado. Mismo cuerpo que 20260103005290 con un bloque más (lotes de 1000 con FOR UPDATE SKIP
-- LOCKED, hasta 100 lotes por corrida). Al reemplazar la función se vuelven a fijar la capacidad de la purga y los
-- privilegios. La migración no borra datos: solo define la función.
--
-- Volver atrás: recrear la función con el cuerpo de 20260103005290.

create or replace function public.podar_datos_web_vencidos()
returns table (codigos integer, reservas_ip integer, fallos integer, claves integer, cambios_email integer)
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
  v_cambios_email integer := 0;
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

  v_lotes := 0;
  loop
    delete from public.solicitudes_cambio_email s
     using (select x.id from public.solicitudes_cambio_email x
             where x.expira_at < now() - interval '24 hours'
             limit v_lote
               for update skip locked) l
     where s.id = l.id;
    get diagnostics v_borradas = row_count;
    v_cambios_email := v_cambios_email + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.claves_idempotencia_panel k
     using (select x.tenant_id, x.auth_user_id, x.clave from public.claves_idempotencia_panel x
             where x.created_at < now() - interval '24 hours'
             limit v_lote
               for update skip locked) l
     where k.tenant_id = l.tenant_id and k.auth_user_id = l.auth_user_id and k.clave = l.clave;
    get diagnostics v_borradas = row_count;
    v_claves := v_claves + v_borradas;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  v_lotes := 0;
  loop
    delete from public.sesiones_web s
     using (select x.id from public.sesiones_web x
             where x.revocada_at < now() - interval '24 hours'
                or x.expira_at < now() - interval '24 hours'
                or x.ultimo_uso_at < now() - interval '14 days' - interval '24 hours'
                or x.created_at < now() - interval '30 days' - interval '24 hours'
             limit v_lote
               for update skip locked) l
     where s.id = l.id;
    get diagnostics v_borradas = row_count;
    v_lotes := v_lotes + 1;
    exit when v_borradas < v_lote or v_lotes >= v_max_lotes;
  end loop;

  return query select v_codigos, v_reservas_ip, v_fallos, v_claves, v_cambios_email;
end
$$;

alter function public.podar_datos_web_vencidos() set application_name = 'cruza_negocios:purga';

revoke all on function public.podar_datos_web_vencidos() from public, anon, authenticated, service_role;
grant execute on function public.podar_datos_web_vencidos() to scheduler_job;
