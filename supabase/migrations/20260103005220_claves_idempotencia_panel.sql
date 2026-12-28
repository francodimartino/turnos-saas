-- Idempotencia de las altas del panel: una clave por intento de alta.
--
-- Problema: si la respuesta de un alta se pierde (corte de red, doble clic) y la persona vuelve a intentar, el alta se
-- hacía dos veces (dos packs, dos servicios, dos clientes, dos turnos). Ahora cada intento lleva una clave que genera
-- quien usa el panel (cabecera `Idempotency-Key`, un UUID); si el alta ya se hizo con esa clave y el mismo pedido, el
-- reintento recibe la misma respuesta y no crea nada. Es el mismo esquema que las reservas de la web pública
-- (`claves_reserva_web`), con la respuesta guardada en la tabla porque las altas del panel devuelven formas distintas.
--
-- Tabla `claves_idempotencia_panel`:
--   * una fila por clave: negocio, usuario de Auth del panel que la usó (`auth_user_id`, el de la sesión), la clave (un UUID en minúsculas), la operación
--     (`pack`, `turno`, `servicio`, `profesional`, `cliente` o `invitacion`), la huella del pedido (HMAC-SHA256 en
--     hexadecimal con un secreto del servicio que la base no ve: no permite volver a los datos) y, cuando el alta terminó, el estado HTTP y la respuesta JSON.
--   * la clave primaria es (negocio, usuario de Auth, clave): la misma clave de otra persona del negocio no se mezcla. No hay clave foránea a
--     `tenant_users`: la sesión conoce el id de Auth, no el de la fila de staff, y la retención de 24 horas y la purga del
--     negocio ya limpian la tabla.
--   * `toma` identifica cada vez que alguien toma la clave (una nueva o una retomada). Guardar la respuesta y soltar la clave
--     exigen la `toma` propia: un pedido que otro retomó por haber tardado demasiado no pisa ni borra la clave del nuevo.
--   * se inserta con `ON CONFLICT DO NOTHING` en la MISMA transacción que hace el alta: si dos pedidos con la misma
--     clave llegan a la vez, el segundo espera a que el primero cierre; si confirma, el segundo ve la fila y recibe su
--     respuesta; si se deshace, la toma. Las altas con un paso externo (la invitación espera a la Auth Admin API)
--     toman la clave en una transacción corta aparte, con `estado_http` y `respuesta` nulos mientras el pedido está en
--     curso, y los completan al terminar o borran la fila si el alta falla (`respuesta is null`).
--   * `estado_http` y `respuesta` van juntos: los dos nulos (en curso) o los dos con valor (2xx).
--   * RLS con aislamiento por negocio y FORCE. Sin contexto de negocio no se ve ni se escribe nada.
--   * se borra cuando el negocio entra en purga o queda purgado (disparador sobre
--     `tenants.status`, que fija el contexto del negocio de la fila mientras borra y lo deja como estaba).
--
-- Privilegios: el rol del panel (`dashboard_service`) puede leer, insertar y borrar claves, y actualizar solo el estado,
-- la respuesta, la fecha de creación y la `toma` (las dos últimas, para retomar un pedido que quedó en curso). Ningún otro rol de la
-- aplicación tiene acceso. El dueño de la tabla solo la ve sin contexto de negocio con la capacidad de la purga.
--
-- Retención: 24 horas desde la creación. Cada alta con clave borra las vencidas de su negocio (el servicio ejecuta
-- `delete ... where tenant_id = $1 and created_at < now() - interval '24 hours'`), y la clave vencida nunca cuenta
-- porque se borra antes de reclamarla. Además, la poda global que corre el job de vencimiento (migración
-- 20260103005290) borra las vencidas de todos los negocios, haya o no altas. Anonimizar una ficha, por cualquier camino, borra las claves
-- cuya respuesta menciona a la persona (un disparador sobre `end_customers`, migración 20260103005320), y la purga del
-- negocio las borra todas.
--
-- No es destructiva: crea una tabla, una función y un disparador. No toca datos existentes.
--
-- Volver atrás: drop trigger claves_idempotencia_panel_borrar_al_purgar on public.tenants;
-- drop function public.borrar_claves_idempotencia_panel_de_tenant_purgado(); drop table public.claves_idempotencia_panel;

create table public.claves_idempotencia_panel (
  tenant_id uuid not null references public.tenants (id) on delete cascade,
  auth_user_id uuid not null,
  clave text not null check (clave ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
  operacion text not null check (operacion in ('pack', 'turno', 'servicio', 'profesional', 'cliente', 'invitacion')),
  huella text not null check (huella ~ '^[0-9a-f]{64}$'),
  estado_http smallint null check (estado_http between 200 and 299),
  respuesta jsonb null,
  toma uuid not null default gen_random_uuid(),
  created_at timestamptz not null default now(),
  primary key (tenant_id, auth_user_id, clave),
  constraint claves_idempotencia_panel_respuesta_completa check ((estado_http is null) = (respuesta is null))
);

create index claves_idempotencia_panel_creada_idx on public.claves_idempotencia_panel (tenant_id, created_at);

alter table public.claves_idempotencia_panel enable row level security;
alter table public.claves_idempotencia_panel force row level security;

create policy tenant_isolation on public.claves_idempotencia_panel
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
  with check (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

-- Solo el dueño de la tabla, y solo mientras corre una función con la capacidad de la purga (docs/force-rls.md).
create policy dueno_cruza_negocios on public.claves_idempotencia_panel
  using (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.claves_idempotencia_panel'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  )
  with check (
    pg_has_role(current_user, (select c.relowner from pg_class c where c.oid = 'public.claves_idempotencia_panel'::regclass), 'USAGE')
    and current_setting('application_name', true) = any ('{cruza_negocios:purga}'::text[])
  );

revoke all on public.claves_idempotencia_panel from public, anon, authenticated, service_role;
grant select, insert, delete on public.claves_idempotencia_panel to dashboard_service;
grant update (estado_http, respuesta, created_at, toma) on public.claves_idempotencia_panel to dashboard_service;

-- ---------------------------------------------------------------------------
-- Purga del negocio: no sobrevive ninguna clave (la respuesta puede llevar datos del negocio).
-- SECURITY DEFINER: quien purga no tiene grants acá. Fija el contexto del negocio de la fila mientras borra y lo deja
-- como estaba; no cruza negocios.
-- ---------------------------------------------------------------------------
create function public.borrar_claves_idempotencia_panel_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_previo text := current_setting('app.current_tenant_id', true);
begin
  perform set_config('app.current_tenant_id', new.id::text, true);
  delete from public.claves_idempotencia_panel c where c.tenant_id = new.id;
  perform set_config('app.current_tenant_id', coalesce(v_previo, ''), true);
  return null;
end
$$;

revoke all on function public.borrar_claves_idempotencia_panel_de_tenant_purgado()
  from public, anon, authenticated, service_role;

create trigger claves_idempotencia_panel_borrar_al_purgar
  after update of status on public.tenants
  for each row
  when (new.status in ('purging', 'purged') and old.status is distinct from new.status)
  execute function public.borrar_claves_idempotencia_panel_de_tenant_purgado();
