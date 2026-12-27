-- Buzón de fondo del email de la ficha, para contar los topes de reserva por persona y no por ficha.
--
-- La web identifica a la persona por el email exacto: `ana.perez@gmail.com`, `anaperez@gmail.com` y `ana+1@gmail.com`
-- son tres fichas, pero un solo buzón. `end_customers.email_alias` es una columna generada con la misma regla que el
-- backend web (`web_backend.acceso.email_alias`): minúsculas y sin espacios; se descarta desde el primer `+` del nombre
-- en cualquier dominio; en gmail.com y googlemail.com (que cuentan como gmail.com) tampoco cuentan los puntos; si al
-- descartar no queda nombre se conserva el original. Solo se usa para contar: el email de la ficha no se toca.
--
-- Es una columna generada y no una función a propósito: usa solo funciones internas de Postgres, así que ningún rol
-- que escribe en `end_customers` necesita un permiso nuevo para mantenerla (ni para el índice), y no hay un EXECUTE que
-- se pueda olvidar. Lo único que hace falta es que `web_reservas` pueda leerla (SELECT de la columna).

alter table public.end_customers
  add column if not exists email_alias text
  generated always as (
  case
    when email is null then null
    when substring(lower(regexp_replace(email, '\s', '', 'g')) from '^(.*)@[^@]*$') is null then lower(regexp_replace(email, '\s', '', 'g'))
    else coalesce(nullif((case when (case when substring(lower(regexp_replace(email, '\s', '', 'g')) from '@([^@]*)$') in ('gmail.com', 'googlemail.com') then 'gmail.com' else substring(lower(regexp_replace(email, '\s', '', 'g')) from '@([^@]*)$') end) = 'gmail.com' then replace(split_part(substring(lower(regexp_replace(email, '\s', '', 'g')) from '^(.*)@[^@]*$'), '+', 1), '.', '') else split_part(substring(lower(regexp_replace(email, '\s', '', 'g')) from '^(.*)@[^@]*$'), '+', 1) end), ''), substring(lower(regexp_replace(email, '\s', '', 'g')) from '^(.*)@[^@]*$')) || '@' || (case when substring(lower(regexp_replace(email, '\s', '', 'g')) from '@([^@]*)$') in ('gmail.com', 'googlemail.com') then 'gmail.com' else substring(lower(regexp_replace(email, '\s', '', 'g')) from '@([^@]*)$') end)
  end
  ) stored;

create index if not exists end_customers_tenant_email_alias_idx
  on public.end_customers (tenant_id, email_alias)
  where email_alias is not null;

grant select (email_alias) on public.end_customers to web_reservas;
