-- Qué pasó con el último cambio de horario que pidió el cliente: aprobado, rechazado o vencido (§2.12, §7.1).
--
-- Hasta ahora la propuesta (starts_at_propuesto, ends_at_propuesto, cambio_pendiente_expira_at) se limpiaba al
-- resolverse y no quedaba nada que mostrarle a la persona. Se agregan dos columnas a bookings:
--   cambio_resultado     'aprobado' | 'rechazado' | 'vencido'
--   cambio_resuelto_at   cuándo (en 'vencido', el momento en que venció la propuesta, no el del job que la revirtió)
--
-- Columnas y no una tabla aparte: es un dato de a uno por turno (solo el último), que se lee siempre junto con el
-- turno. Así quedan la misma política RLS forzada, la misma retención y la misma purga del negocio que el turno, sin
-- tabla, grants ni políticas nuevas, y unir fichas lo lleva con el turno.
--
-- Las escribe SOLO el disparador `bookings_resultado_cambio`, para todos los canales (panel, web, bot y job de
-- vencimiento). Ningún rol gana privilegios: el disparador escribe `new`, y aunque los roles que ya actualizan la
-- tabla nombren estas columnas, lo que manden se ignora (solo se admite borrarlas, las dos en null).
--   resolución de una propuesta   'aprobado' (el horario pasa a ser el propuesto), 'vencido' (el original y la
--                                 propuesta ya había vencido) o 'rechazado' (el original, sin haber vencido)
--   pedido nuevo, movimiento (otro horario u otro profesional) o turno que deja de estar 'confirmed'   se borran
-- Por eso un resultado guardado describe siempre el horario vigente. Los cambios resueltos antes de esta migración no
-- muestran nada. Cuánto tiempo se ve lo decide quien lee (la web de reservas: 7 días o hasta que el turno termine).
--
-- Datos personales: anonimizar una ficha borra el resultado de sus turnos (los confirmados se conservan), y una
-- propuesta que se resuelva después ya no lo guarda.
--
-- Bloqueo: columnas nulas sin valor por defecto (solo catálogo) y restricciones `not valid`, que se exigen en toda
-- escritura desde ahora sin recorrer la tabla; las filas existentes las cumplen porque nacen con las dos en null.
--
-- Migración no destructiva: dos columnas nulas, dos restricciones, dos funciones y dos disparadores nuevos.
-- Volver atrás (primero la versión anterior del backend web, que no lee las columnas):
-- drop trigger bookings_borrar_resultado_al_anonimizar on public.end_customers;
-- drop function public.borrar_resultados_de_cambio_de_ficha_anonimizada();
-- drop trigger bookings_resultado_cambio on public.bookings; drop function public.bookings_resultado_cambio();
-- alter table public.bookings drop column cambio_resultado, drop column cambio_resuelto_at;

alter table public.bookings
  add column cambio_resultado text null,
  add column cambio_resuelto_at timestamptz null,
  add constraint bookings_cambio_resultado_valido
    check (cambio_resultado in ('aprobado', 'rechazado', 'vencido')) not valid,
  add constraint bookings_cambio_resultado_completo
    check ((cambio_resultado is null) = (cambio_resuelto_at is null)
           and (cambio_resultado is null or (status = 'confirmed' and starts_at_propuesto is null))) not valid;

create function public.bookings_resultado_cambio()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  -- Corre antes que bookings_transiciones_estado (orden alfabético), así que mira el estado nuevo y no la limpieza
  -- que hace ese disparador.
  if tg_op = 'INSERT' or new.status <> 'confirmed' or new.starts_at_propuesto is not null then
    new.cambio_resultado := null;
    new.cambio_resuelto_at := null;
  elsif old.starts_at_propuesto is not null then
    if new.professional_id = old.professional_id and new.time_range = old.time_range then
      if old.cambio_pendiente_expira_at <= now() then
        new.cambio_resultado := 'vencido';
        new.cambio_resuelto_at := old.cambio_pendiente_expira_at;
      else
        new.cambio_resultado := 'rechazado';
        new.cambio_resuelto_at := now();
      end if;
    elsif new.professional_id = old.professional_id
          and new.time_range = tstzrange(old.starts_at_propuesto, old.ends_at_propuesto) then
      new.cambio_resultado := 'aprobado';
      new.cambio_resuelto_at := now();
    else
      new.cambio_resultado := null;
      new.cambio_resuelto_at := null;
    end if;
    -- un turno confirmado de una ficha ya anonimizada se conserva: su propuesta se resuelve sin dejar resultado
    if exists (select 1 from public.end_customers ec
                where ec.tenant_id = new.tenant_id and ec.id = new.end_customer_id and ec.deleted_at is not null) then
      new.cambio_resultado := null;
      new.cambio_resuelto_at := null;
    end if;
  elsif new.time_range is distinct from old.time_range or new.professional_id is distinct from old.professional_id then
    new.cambio_resultado := null;
    new.cambio_resuelto_at := null;
  elsif new.cambio_resultado is not null or new.cambio_resuelto_at is not null then
    new.cambio_resultado := old.cambio_resultado;
    new.cambio_resuelto_at := old.cambio_resuelto_at;
  end if;
  return new;
end
$$;

revoke all on function public.bookings_resultado_cambio() from public, anon, authenticated, service_role;

create trigger bookings_resultado_cambio
  before insert or update of status, time_range, professional_id, starts_at_propuesto, ends_at_propuesto,
                             cambio_pendiente_expira_at, cambio_resultado, cambio_resuelto_at
  on public.bookings
  for each row execute function public.bookings_resultado_cambio();

create function public.borrar_resultados_de_cambio_de_ficha_anonimizada()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.tenant_id::text, true);
  update public.bookings b
     set cambio_resultado = null,
         cambio_resuelto_at = null
   where b.tenant_id = new.tenant_id
     and b.end_customer_id = new.id
     and b.cambio_resultado is not null;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

revoke all on function public.borrar_resultados_de_cambio_de_ficha_anonimizada()
  from public, anon, authenticated, service_role;

create trigger bookings_borrar_resultado_al_anonimizar
  after update of deleted_at on public.end_customers
  for each row
  when (new.deleted_at is not null)
  execute function public.borrar_resultados_de_cambio_de_ficha_anonimizada();
