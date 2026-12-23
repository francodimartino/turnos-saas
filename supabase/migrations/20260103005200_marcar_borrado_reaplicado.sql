-- Marca en audit_log que un borrado se reaplicó después de restaurar un backup.
--
-- Al restaurar una copia vuelven los datos personales que ya se habían anonimizado o purgado. El script de
-- reaplicación los borra de nuevo con las mismas funciones de la base; esta función deja el rastro de que esa
-- reaplicación ocurrió (acción 'reaplicado'), para que la auditoría no muestre solo el borrado original.
--
-- Cambio no destructivo (una función y un índice nuevos; no toca datos ni columnas):
--   * marcar_borrado_reaplicado(p_tenant_id, p_recurso, p_recurso_id, p_motivo) devuelve el id de la fila de
--     auditoría. SECURITY DEFINER, search_path vacío, EXECUTE solo para purge_job (el rol con el que el script
--     reaplica los borrados). El actor queda como 'system'.
--   * p_recurso es 'end_customers' (una persona anonimizada: el recurso debe existir en ese negocio) o 'tenants'
--     (un negocio purgado: p_recurso_id es el propio negocio). Cualquier otro valor, un dato nulo o vacío, un
--     negocio o recurso inexistente o un recurso de otro negocio se rechazan con un error de base de código
--     claro; nunca se escribe una fila incompleta.
--   * Idempotente: el mismo borrado (negocio + recurso + id) deja una sola fila 'reaplicado'. Llamarla de nuevo
--     devuelve el id de la fila existente sin escribir otra. Un lock de transacción por borrado serializa las
--     llamadas concurrentes y un índice único parcial hace imposible el duplicado aunque el lock fallara.
--   * Códigos de error (SQLSTATE): 22023 parámetro nulo, vacío o inválido; P0002 negocio o recurso inexistente.
--   * No cruza negocios: opera con el negocio recibido como contexto (FORCE RLS aplica al dueño) y restituye el
--     contexto anterior al terminar; si falla, la transacción entera se revierte.
--   * El motivo se recorta a 200 caracteres y no debe llevar datos personales. En metadata solo queda el motivo.
--
-- Cómo volver atrás (sin pérdida de datos de negocio; las filas 'reaplicado' ya escritas quedan en audit_log, que
-- es solo-agregar):
--   drop function public.marcar_borrado_reaplicado(uuid, text, uuid, text);
--   drop index public.audit_log_reaplicado_uq;

create unique index audit_log_reaplicado_uq
  on public.audit_log (tenant_id, entity, entity_id)
  where action = 'reaplicado';

create function public.marcar_borrado_reaplicado(
  p_tenant_id uuid,
  p_recurso text,
  p_recurso_id uuid,
  p_motivo text
)
returns uuid
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_recurso text := nullif(btrim(coalesce(p_recurso, '')), '');
  v_motivo text := left(nullif(btrim(coalesce(p_motivo, '')), ''), 200);
  v_actor_id uuid := nullif(current_setting('app.current_actor_id', true), '')::uuid;
  v_contexto_previo text := current_setting('app.current_tenant_id', true);
  v_existe boolean;
  v_id uuid;
begin
  if p_tenant_id is null or v_recurso is null or p_recurso_id is null or v_motivo is null then
    raise exception 'marcar_borrado_reaplicado: negocio, recurso, id del recurso y motivo son obligatorios'
      using errcode = 'invalid_parameter_value';
  end if;
  if v_recurso not in ('end_customers', 'tenants') then
    raise exception 'marcar_borrado_reaplicado: recurso no soportado: %', left(v_recurso, 50)
      using errcode = 'invalid_parameter_value';
  end if;
  if v_recurso = 'tenants' and p_recurso_id <> p_tenant_id then
    raise exception 'marcar_borrado_reaplicado: el recurso de un negocio purgado es el propio negocio'
      using errcode = 'invalid_parameter_value';
  end if;

  -- Un borrado a la vez: las llamadas concurrentes por el mismo borrado se serializan y la segunda ve la fila.
  perform pg_advisory_xact_lock(hashtextextended(
    'reaplicado:' || p_tenant_id::text || ':' || v_recurso || ':' || p_recurso_id::text, 0));

  -- Con FORCE RLS el dueño queda sujeto a las policies: se opera con el negocio en contexto (sin capacidad de
  -- cruce) y se restituye el contexto anterior antes de salir.
  perform set_config('app.current_tenant_id', p_tenant_id::text, true);

  select exists (select 1 from public.tenants t where t.id = p_tenant_id) into v_existe;
  if not v_existe then
    raise exception 'marcar_borrado_reaplicado: el negocio no existe' using errcode = 'no_data_found';
  end if;
  if v_recurso = 'end_customers' then
    select exists (select 1 from public.end_customers e
                    where e.id = p_recurso_id and e.tenant_id = p_tenant_id) into v_existe;
    if not v_existe then
      raise exception 'marcar_borrado_reaplicado: el recurso no existe en ese negocio' using errcode = 'no_data_found';
    end if;
  end if;

  select a.id into v_id
    from public.audit_log a
   where a.tenant_id = p_tenant_id and a.action = 'reaplicado' and a.entity = v_recurso and a.entity_id = p_recurso_id
   limit 1;
  if v_id is null then
    v_id := public.audit_log_append(p_tenant_id, 'system', v_actor_id, 'reaplicado', v_recurso, p_recurso_id,
                                    jsonb_build_object('motivo', v_motivo));
  end if;

  perform set_config('app.current_tenant_id', coalesce(v_contexto_previo, ''), true);
  return v_id;
end
$$;

revoke all on function public.marcar_borrado_reaplicado(uuid, text, uuid, text)
  from public, anon, authenticated, service_role;
grant execute on function public.marcar_borrado_reaplicado(uuid, text, uuid, text) to purge_job;
