-- Web de reservas (§2.12): duración de la sesión. Vence a los 14 días sin uso o a los 30 días desde que se creó,
-- aunque se use todos los días. Migración aditiva: una columna, un check y una función de lectura.
--
-- 1) sesiones_web.ultimo_uso_at: cuándo se usó por última vez. Las sesiones que ya existen se migran con el último
--    uso igual a su creación (no se les regala tiempo ni se les quita el que tienen); las nuevas nacen con now().
--    El check impide un último uso anterior a la creación. El relleno es un ALTER COLUMN ... USING (reescribe cada fila
--    desde su created_at y, al ser DDL, no depende del contexto de negocio) y no un UPDATE: con FORCE RLS un UPDATE sin
--    contexto no vería ninguna fila, y desactivar FORCE ni siquiera un instante está permitido.
-- 2) sesion_web_vigente(...): única definición de "la sesión vale" (no revocada, con expira_at por delante, con menos
--    de 14 días sin uso y con menos de 30 días desde la creación). SECURITY INVOKER: quien la llama sigue sujeto a
--    la RLS de la tabla; solo la ejecuta web_reservas.
-- 3) web_reservas puede actualizar ultimo_uso_at (la lectura de la sesión lo renueva a lo sumo una vez por hora).
--    created_at sigue sin ser escribible, así el máximo de 30 días no se estira. La verificación del código
--    (codigo_verificado_at) es independiente: ver o borrar datos sigue exigiendo un código reciente.

alter table public.sesiones_web add column if not exists ultimo_uso_at timestamptz null;

alter table public.sesiones_web alter column ultimo_uso_at type timestamptz using created_at;

alter table public.sesiones_web
  alter column ultimo_uso_at set default now(),
  alter column ultimo_uso_at set not null,
  add constraint sesiones_web_ultimo_uso_check check (ultimo_uso_at >= created_at);

create function public.sesion_web_vigente(
  p_created_at timestamptz,
  p_ultimo_uso_at timestamptz,
  p_expira_at timestamptz,
  p_revocada_at timestamptz
)
returns boolean
language sql
stable
security invoker
set search_path = ''
as $$
  select p_revocada_at is null
     and p_expira_at > now()
     and p_ultimo_uso_at + interval '14 days' > now()
     and p_created_at + interval '30 days' > now()
$$;

revoke all on function public.sesion_web_vigente(timestamptz, timestamptz, timestamptz, timestamptz)
  from public, anon, authenticated, service_role;
grant execute on function public.sesion_web_vigente(timestamptz, timestamptz, timestamptz, timestamptz)
  to web_reservas;

grant update (ultimo_uso_at) on public.sesiones_web to web_reservas;
