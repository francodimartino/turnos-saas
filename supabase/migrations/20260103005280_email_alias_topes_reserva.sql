-- Buzón de fondo de un email, para contar los topes de reserva por persona y no por ficha.
--
-- La web identifica a la persona por el email exacto: `ana.perez@gmail.com`, `anaperez@gmail.com` y `ana+1@gmail.com`
-- son tres fichas, pero un solo buzón. `public.email_alias(email)` devuelve el buzón de fondo con la misma regla que el
-- backend web (`web_backend.acceso.email_alias`): minúsculas y sin espacios; se descarta desde el primer `+` del nombre
-- en cualquier dominio; en gmail.com y googlemail.com (que cuentan como gmail.com) tampoco cuentan los puntos; si al
-- descartar no queda nombre se conserva el original. Solo se usa para contar: el email de la ficha no se toca.
-- Es inmutable, así que el índice por (negocio, buzón) acelera el conteo por buzón.

create or replace function public.email_alias(p_email text)
returns text
language sql
immutable
strict
parallel safe
set search_path = ''
as $$
  with partes as (
    select
      lower(regexp_replace(p_email, '\s', '', 'g')) as texto
  ),
  separado as (
    select
      texto,
      substring(texto from '^(.*)@[^@]*$') as nombre,
      substring(texto from '@([^@]*)$') as dominio
    from partes
  ),
  base as (
    select
      texto,
      nombre,
      case when dominio in ('gmail.com', 'googlemail.com') then 'gmail.com' else dominio end as dominio
    from separado
  )
  select case
    when nombre is null then texto
    else coalesce(
           nullif(
             case when dominio = 'gmail.com'
                  then replace(split_part(nombre, '+', 1), '.', '')
                  else split_part(nombre, '+', 1)
             end,
             ''),
           nombre
         ) || '@' || dominio
  end
  from base
$$;

create index if not exists end_customers_tenant_email_alias_idx
  on public.end_customers (tenant_id, (public.email_alias(email)))
  where email is not null;
