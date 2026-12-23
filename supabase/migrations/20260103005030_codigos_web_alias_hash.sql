-- Topes de pedidos de código por email "de fondo": dos escrituras del mismo buzón (juan+1@gmail.com, j.u.a.n@gmail.com,
-- JUAN@googlemail.com) cuentan como una sola. Migración aditiva: una columna nullable, su índice y un privilegio.
--
-- `alias_hash` es el HMAC-SHA-256 (clave del servicio, con negocio y dominio propios) del email normalizado: minúsculas,
-- sin espacios, sin lo que va después de '+' y, en gmail.com y googlemail.com, sin puntos. El email normalizado no se
-- guarda en ningún lado, solo este hash, así que no hay más datos personales que antes. `email_hash` (la identidad con
-- la que se canjea el código) no cambia.
--   * Los pedidos anteriores a esta migración quedan sin `alias_hash`: el tope por email los sigue contando por su
--     `email_hash` hasta que salgan de la ventana de una hora.
--   * La web puede insertar la columna, no actualizarla.
--
-- Volver atrás: drop index codigos_web_alias_idx; alter table public.codigos_web drop column alias_hash;

alter table public.codigos_web
  add column alias_hash text null check (alias_hash is null or alias_hash ~ '^[0-9a-f]{64}$');

create index codigos_web_alias_idx on public.codigos_web (tenant_id, alias_hash, created_at desc)
  where alias_hash is not null;

grant insert (alias_hash) on public.codigos_web to web_reservas;
