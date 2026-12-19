-- Idempotencia de las reservas web: una clave por intento de reserva.
-- Migración aditiva: una tabla nueva, dos funciones y un trigger. No toca datos existentes.
--
-- Problema: si la respuesta de una reserva se pierde (corte de red, tiempo agotado después de que la base ya
-- confirmó) y la persona vuelve a intentar, se creaba un segundo turno. Ahora cada intento de reserva lleva una clave
-- única que genera quien reserva; si ese turno ya se creó, el reintento recibe el mismo turno y no crea otro.
--
-- Cómo se usa (en la MISMA transacción que crea el turno, con el contexto del negocio fijado):
--   1) el servicio genera el id del turno y llama reclamar_clave_reserva_web(ficha, clave, huella, id_del_turno);
--   2) si responde 'nueva', inserta el turno con ese id y cierra la transacción: la clave y el turno nacen juntos;
--   3) si responde 'repetida', el turno ya existe: devuelve turno_id sin crear nada;
--   4) si responde 'conflicto', la misma clave se usó con otro pedido (otro servicio u horario): error de dominio,
--      nunca se devuelve el turno anterior.
-- Si el pedido falla después de reclamar la clave (horario ocupado, error), la transacción se deshace entera y la
-- clave desaparece con ella: el reintento arranca limpio. La FK al turno es diferida (se verifica al cerrar la
-- transacción), así que reclamar la clave antes de insertar el turno es válido, pero cerrar la transacción con una
-- clave sin su turno falla: quien reclama la clave tiene que insertar el turno o deshacer la transacción.
--
-- Atomicidad: la clave es la clave primaria (negocio, ficha, clave) y se inserta con ON CONFLICT DO NOTHING. Si dos
-- pedidos llegan a la vez con la misma clave, el segundo espera a que el primero cierre su transacción: si el primero
-- confirma, el segundo ve la clave y recibe su turno ('repetida'); si el primero se deshace, el segundo la toma
-- ('nueva'). Nunca hay dos turnos para una clave.
--
-- Resultados de la función (siempre una fila; ninguna entrada inválida termina en error de base):
--   nueva | repetida | conflicto | clave_invalida | huella_invalida | pedido_invalido | ficha_inexistente |
--   reintentar (no se pudo decidir tras tres vueltas: el servicio pide reintentar).
-- Solo la falta de contexto de negocio es un error (42501), igual que las demás funciones de la web.
--
-- Datos y retención: la tabla guarda ids internos, la clave (un valor aleatorio sin significado) y la huella del
-- pedido (SHA-256 de lo que se pidió: servicio, profesional, horario; no se puede volver al contenido). Se conserva
-- 24 horas desde su creación, que es lo que dura la ventana de reintento. Se cumple de cuatro formas: (a) cada llamada
-- a la función borra las claves de más de 24 horas de TODOS los negocios (con SKIP LOCKED, sin esperar filas que otro
-- pedido tiene tomadas); (b) la clave que se reclama y tiene más de 24 horas se borra antes de mirarla, así que nunca
-- cuenta como repetida; (c) al purgar un negocio se borran todas las suyas; (d) las FK en cascada las borran con la
-- ficha o con el turno. Como la poda (a) corre cuando alguien reserva, en un sistema sin ninguna reserva en horas las
-- claves quedan en la tabla sin contar para nada (la regla (b) las ignora) hasta la próxima reserva de cualquiera.
--
-- Privilegios: ningún rol tiene privilegios sobre la tabla. La web solo ejecuta reclamar_clave_reserva_web (SECURITY
-- DEFINER, search_path vacío); el bot y el panel no ejecutan nada de esto.
--
-- Volver atrás: drop function public.reclamar_clave_reserva_web(uuid, text, text, uuid);
--   drop trigger borrar_claves_reserva_web_al_purgar on public.tenants;
--   drop function public.borrar_claves_reserva_web_de_tenant_purgado(); drop table public.claves_reserva_web;

create table public.claves_reserva_web (
  tenant_id uuid not null,
  end_customer_id uuid not null,
  clave text not null check (clave ~ '^[A-Za-z0-9_-]{8,128}$'),
  booking_id uuid not null,
  huella text not null check (huella ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  primary key (tenant_id, end_customer_id, clave),
  constraint claves_reserva_web_ficha_fkey
    foreign key (tenant_id, end_customer_id) references public.end_customers (tenant_id, id) on delete cascade,
  constraint claves_reserva_web_turno_fkey
    foreign key (tenant_id, booking_id) references public.bookings (tenant_id, id) on delete cascade
    deferrable initially deferred
);

create index claves_reserva_web_created_idx on public.claves_reserva_web (created_at);
create index claves_reserva_web_turno_idx on public.claves_reserva_web (tenant_id, booking_id);

alter table public.claves_reserva_web enable row level security;

create policy tenant_isolation on public.claves_reserva_web
  using (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid);

revoke all on public.claves_reserva_web from public, anon, authenticated, service_role, web_reservas;

create function public.reclamar_clave_reserva_web(
  p_end_customer_id uuid,
  p_clave text,
  p_huella text,
  p_booking_id uuid
)
returns table (resultado text, turno_id uuid)
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_tenant uuid := nullif(current_setting('app.current_tenant_id', true), '')::uuid;
  v_huella_guardada text;
  v_turno uuid;
  v_filas integer;
  v_vuelta integer;
begin
  if v_tenant is null then
    raise exception 'sin contexto de negocio' using errcode = '42501';
  end if;

  if p_clave is null or p_clave !~ '^[A-Za-z0-9_-]{8,128}$' then
    return query select 'clave_invalida'::text, null::uuid;
    return;
  end if;
  if p_huella is null or p_huella !~ '^[0-9a-f]{64}$' then
    return query select 'huella_invalida'::text, null::uuid;
    return;
  end if;
  if p_end_customer_id is null or p_booking_id is null then
    return query select 'pedido_invalido'::text, null::uuid;
    return;
  end if;

  perform 1 from public.end_customers e where e.tenant_id = v_tenant and e.id = p_end_customer_id;
  if not found then
    return query select 'ficha_inexistente'::text, null::uuid;
    return;
  end if;

  -- Retención de 24 horas: se borran las vencidas de todos los negocios (sin esperar las que otro pedido tiene
  -- tomadas) y la clave que se reclama no cuenta si ya venció.
  delete from public.claves_reserva_web c
   where (c.tenant_id, c.end_customer_id, c.clave) in (
     select x.tenant_id, x.end_customer_id, x.clave
       from public.claves_reserva_web x
      where x.created_at < now() - interval '24 hours'
        for update skip locked);
  delete from public.claves_reserva_web c
   where c.tenant_id = v_tenant and c.end_customer_id = p_end_customer_id and c.clave = p_clave
     and c.created_at < now() - interval '24 hours';

  for v_vuelta in 1..3 loop
    insert into public.claves_reserva_web (tenant_id, end_customer_id, clave, booking_id, huella)
    values (v_tenant, p_end_customer_id, p_clave, p_booking_id, p_huella)
    on conflict (tenant_id, end_customer_id, clave) do nothing;
    get diagnostics v_filas = row_count;
    if v_filas = 1 then
      return query select 'nueva'::text, p_booking_id;
      return;
    end if;

    -- Ya existía (si otro pedido la tenía sin cerrar, el insert esperó a que cerrara y ahora la vemos).
    select c.huella, c.booking_id
      into v_huella_guardada, v_turno
      from public.claves_reserva_web c
     where c.tenant_id = v_tenant and c.end_customer_id = p_end_customer_id and c.clave = p_clave;
    if found then
      if v_huella_guardada = p_huella then
        return query select 'repetida'::text, v_turno;
      else
        return query select 'conflicto'::text, null::uuid;
      end if;
      return;
    end if;
    -- La fila desapareció entre el insert y la lectura (la borró otra transacción): se vuelve a intentar.
  end loop;

  return query select 'reintentar'::text, null::uuid;
end
$$;

revoke all on function public.reclamar_clave_reserva_web(uuid, text, text, uuid)
  from public, anon, authenticated, service_role;
grant execute on function public.reclamar_clave_reserva_web(uuid, text, text, uuid) to web_reservas;

-- Al terminar la purga de un negocio no queda ninguna clave suya.
create function public.borrar_claves_reserva_web_de_tenant_purgado()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.claves_reserva_web c where c.tenant_id = new.id;
  return null;
end
$$;

revoke all on function public.borrar_claves_reserva_web_de_tenant_purgado()
  from public, anon, authenticated, service_role;

create trigger borrar_claves_reserva_web_al_purgar
  after update of status on public.tenants
  for each row
  when (new.status = 'purged' and old.status is distinct from 'purged')
  execute function public.borrar_claves_reserva_web_de_tenant_purgado();
