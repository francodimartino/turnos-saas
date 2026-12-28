-- El enviador cierra una fila del outbox y registra entregas solo con el token de su reclamo (§6.4).
--
-- Antes: `complete_notification_outbox` y `registrar_entrega_outbox` filtraban solo por `status = 'pending'`. Una
-- instancia que se trababa más allá de su arriendo (pausa del recolector, VM congelada, base lenta) y despertaba
-- después de que otra reclamara la fila, la cerraba o le registraba entregas pisando a la nueva dueña.
--
-- Ahora: cada reclamo de `claim_notification_outbox` suma uno a `attempts` y lo devuelve; ese número es el token del
-- reclamo (crece con cada reclamo de la fila, así que el de una instancia que perdió el arriendo ya no coincide). El
-- enviador pasa el `attempts` de la fila que reclamó y la base solo escribe si la fila sigue `pending` Y su
-- `attempts` es ese número.
--
-- 1) cerrar_outbox_reclamado(p_id, p_reclamo, p_status, p_last_error, p_retry_in_seconds)
--    Mismo cierre que `complete_notification_outbox` (`sent`, `failed` o `pending` con reintento), con el token en el
--    `where`. Devuelve `false` si la fila ya no es de quien la cierra. EXECUTE solo para `enviador`.
--
-- 2) registrar_entrega_reclamada(p_id, p_reclamo, p_clave, p_estado, p_error)
--    Función nueva (no una sobrecarga: el meta-test de funciones definer no admite dos con el mismo nombre), con el token. Un `failed` exige el token vigente. Un `sent` NO: si una instancia que perdió el
--    arriendo logró enviar igual, registrar que ese canal salió es lo único que evita que la instancia vigente lo
--    reenvíe; no cambia el estado de la fila ni cierra nada. La fila tiene que seguir `pending`, la clave ser de un
--    destinatario actual y el canal no estar ya `sent`. EXECUTE solo para `enviador`.
--
-- Compatibilidad del deploy (dos pasos): esta migración solo agrega. `complete_notification_outbox` y
-- `registrar_entrega_outbox` siguen intactas y con su EXECUTE para `enviador`, así el enviador
-- de la versión anterior sigue funcionando entre la migración y su redeploy. Una migración posterior, ya con el
-- enviador nuevo corriendo, les quita ese EXECUTE y elimina la firma vieja.

create function public.cerrar_outbox_reclamado(
  p_id uuid,
  p_reclamo integer,
  p_status text,
  p_last_error text default null,
  p_retry_in_seconds integer default null
)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_filas integer;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;

  if p_reclamo is null or p_reclamo < 0 then
    raise exception 'reclamo invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_status is null or p_status not in ('sent', 'failed', 'pending') then
    raise exception 'estado invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_status = 'pending'
     and (p_retry_in_seconds is null or p_retry_in_seconds not between 0 and 86400) then
    raise exception 'reprogramar exige p_retry_in_seconds entre 0 y 86400' using errcode = 'invalid_parameter_value';
  end if;

  update public.notification_outbox o
     set status = p_status,
         last_error = left(p_last_error, 500),
         processed_at = case when p_status = 'pending' then null else now() end,
         next_attempt_at = case when p_status = 'pending'
                                then now() + make_interval(secs => p_retry_in_seconds)
                                else o.next_attempt_at end
   where o.id = p_id and o.tenant_id = v_ctx and o.status = 'pending' and o.attempts = p_reclamo;
  get diagnostics v_filas = row_count;
  return v_filas = 1;
end
$$;

revoke all on function public.cerrar_outbox_reclamado(uuid, integer, text, text, integer)
  from public, anon, authenticated, service_role;
grant execute on function public.cerrar_outbox_reclamado(uuid, integer, text, text, integer) to enviador;

create function public.registrar_entrega_reclamada(
  p_id uuid,
  p_reclamo integer,
  p_clave text,
  p_estado text,
  p_error text default null
)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_ctx uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_filas integer;
begin
  if v_ctx is null then
    raise exception 'contexto de tenant requerido' using errcode = 'insufficient_privilege';
  end if;
  if p_reclamo is null or p_reclamo < 0 then
    raise exception 'reclamo invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_estado is null or p_estado not in ('sent', 'failed') then
    raise exception 'estado invalido' using errcode = 'invalid_parameter_value';
  end if;
  if p_clave is null or length(p_clave) not between 1 and 100 then
    raise exception 'clave invalida' using errcode = 'invalid_parameter_value';
  end if;

  update public.notification_outbox o
     set entregas = o.entregas || jsonb_build_object(
           p_clave,
           jsonb_build_object('estado', p_estado, 'error', left(p_error, 200), 'at', now()))
   where o.id = p_id
     and o.tenant_id = v_ctx
     and o.status = 'pending'
     and (p_estado = 'sent' or o.attempts = p_reclamo)
     and exists (select 1 from public.outbox_destinatarios(o.tenant_id, o.id) d where d.clave = p_clave)
     and ((o.entregas -> p_clave) ->> 'estado') is distinct from 'sent';
  get diagnostics v_filas = row_count;
  return v_filas = 1;
end
$$;

revoke all on function public.registrar_entrega_reclamada(uuid, integer, text, text, text)
  from public, anon, authenticated, service_role;
grant execute on function public.registrar_entrega_reclamada(uuid, integer, text, text, text) to enviador;
