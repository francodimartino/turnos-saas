-- Plataforma: anticipación máxima de reserva como configuración del negocio.
--
-- El trigger tenants_validar_settings suma la clave entera opcional:
--   settings.booking_max_advance_days  entero 1..365  default 90  días hacia adelante hasta los que un cliente puede reservar
-- Si la clave está y no cumple (otro tipo, un null JSON, un decimal, fuera de rango) se rechaza con check_violation
-- (23514). El default NO se guarda en la base: lo aplica el dominio cuando la clave falta. La migración es idempotente
-- (create or replace) y no toca datos: un negocio sin la clave sigue sin ella.
--
-- Solo se reemplaza el cuerpo de una función de trigger (no SECURITY DEFINER, sin cambio de grants ni de firma).

create or replace function public.tenants_validar_settings()
returns trigger
language plpgsql
set search_path = ''
as $$
declare
  v_valor jsonb;
  v_num numeric;
  v_clave text;
  v_min int;
  v_max int;
  v_texto text;
begin
  -- (clave, mínimo, máximo) de cada setting entero opcional.
  for v_clave, v_min, v_max in
    values ('booking_approval_timeout_hours', 1, 168),
           ('booking_max_advance_days', 1, 365),
           ('booking_max_active_per_customer', 1, 50),
           ('booking_max_per_hour', 1, 60),
           ('booking_min_notice_minutes', 0, 1440),
           ('cancelacion_plazo_horas', 0, 720)
  loop
    if new.settings ? v_clave then
      v_valor := new.settings -> v_clave;
      if jsonb_typeof(v_valor) is distinct from 'number' then
        raise exception 'settings.% debe ser un entero entre % y %', v_clave, v_min, v_max
          using errcode = 'check_violation';
      end if;
      v_num := (v_valor #>> '{}')::numeric;
      if v_num <> trunc(v_num) or v_num < v_min or v_num > v_max then
        raise exception 'settings.% debe ser un entero entre % y %', v_clave, v_min, v_max
          using errcode = 'check_violation';
      end if;
    end if;
  end loop;

  -- Colores de la marca: texto '#RRGGBB'.
  for v_clave in select unnest(array['color_principal', 'color_secundario'])
  loop
    if new.settings ? v_clave then
      v_valor := new.settings -> v_clave;
      if jsonb_typeof(v_valor) is distinct from 'string'
         or (v_valor #>> '{}') !~ '^#[0-9A-Fa-f]{6}$' then
        raise exception 'settings.% debe ser un color #RRGGBB', v_clave
          using errcode = 'check_violation';
      end if;
    end if;
  end loop;

  -- Logo: solo un objeto del propio tenant en el bucket, con un nombre único por subida
  -- (<id del tenant>/logo-<32 hexadecimales>.png|jpg|webp), sin rutas que escapen de su carpeta.
  if new.settings ? 'logo_ruta' then
    v_valor := new.settings -> 'logo_ruta';
    v_texto := case when jsonb_typeof(v_valor) = 'string' then v_valor #>> '{}' end;
    if v_texto is null
       or v_texto !~ ('^' || new.id::text || '/logo-[0-9a-f]{32}[.](png|jpg|webp)$') then
      raise exception 'settings.logo_ruta debe ser <tenant>/logo-<id>.png, .jpg o .webp del propio tenant'
        using errcode = 'check_violation';
    end if;
  end if;
  return new;
end
$$;
