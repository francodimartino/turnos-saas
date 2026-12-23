-- Amplía la lista de slugs reservados: nombres que sirven para hacerse pasar por un tercero de confianza.
--
-- Suma bancos, entidades públicas (ARCA, ANSES, Mi Argentina), billeteras virtuales y los nombres de confianza
-- (seguridad, verificacion, pagos, ...). Un negocio que ya tenga uno de estos slugs lo conserva: la lista solo se
-- consulta al dar de alta un negocio o al cambiar su slug.
--
-- La lista vive también en platform_admin.slugs_reservados (código) y en el web-frontend; un test las compara.

create or replace function public.slug_reservado(p_slug text)
returns boolean
language sql
immutable
set search_path = ''
as $$
  select p_slug = any (array[
    'admin', 'admin-api', 'afip', 'agendemos', 'anses', 'api', 'app', 'arca', 'argentina', 'assets', 'ayuda',
    'banco', 'banco-ciudad', 'banco-credicoop', 'banco-galicia', 'banco-macro', 'banco-nacion',
    'banco-patagonia', 'banco-provincia', 'banco-santander', 'bancos', 'bbva', 'belo', 'blog', 'bot', 'brubank',
    'contacto', 'cuenta', 'cuenta-dni', 'cuentadni', 'dashboard', 'docs', 'galicia', 'gobierno', 'health',
    'hsbc', 'icbc', 'lemon', 'login', 'logout', 'mercado-pago', 'mercadolibre', 'mercadopago', 'mi-argentina',
    'miargentina', 'modo', 'naranja-x', 'naranjax', 'pago', 'pagos', 'pami', 'panel', 'personal-pay', 'precios',
    'prex', 'privacidad', 'registro', 'renaper', 'reservas', 'reservas-api', 'santander', 'seguridad',
    'soporte', 'static', 'status', 'supervielle', 'terminos', 'uala', 'verificacion', 'verificar', 'webhook',
    'webhooks', 'www'
  ]::text[])
$$;

revoke all on function public.slug_reservado(text) from public, anon, authenticated, service_role;
