-- Web de reservas (§2.12): momento del último código verificado de cada sesión, para exigir una verificación reciente
-- antes de ver o borrar los propios datos, y ligar a la ficha los códigos pedidos antes de que existiera.
-- Migración aditiva: una columna con valor por defecto y privilegios nuevos para el rol de la web.
--
-- 1) sesiones_web.codigo_verificado_at: nace con la sesión (el código que la abrió es la primera verificación) y la web
--    la actualiza cuando la persona verifica un código nuevo. Las sesiones que ya existen quedan con la hora de la
--    migración: la persona tendrá que verificar un código para ver o borrar sus datos, que es lo seguro.
-- 2) web_reservas puede actualizar esa columna (no se inserta: la pone el valor por defecto) y codigos_web.end_customer_id
--    (la web liga a la ficha los códigos que se pidieron para su email antes de que la ficha existiera, así el
--    borrado de la ficha los borra todos). Ningún otro privilegio cambia.

alter table public.sesiones_web
  add column if not exists codigo_verificado_at timestamptz not null default now();

grant update (codigo_verificado_at) on public.sesiones_web to web_reservas;
grant update (end_customer_id) on public.codigos_web to web_reservas;
