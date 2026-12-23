/**
 * Nombres que no pueden ser el slug de un negocio: son rutas de la propia web o nombres técnicos.
 * Misma lista que `slug_reservado()` de la base y que `SLUGS_RESERVADOS` de `platform_admin`
 * (ARCHITECTURE.md §2.12): un test de pytest compara las tres y falla si difieren.
 */
export const SLUGS_RESERVADOS: readonly string[] = [
  "admin",
  "admin-api",
  "afip",
  "agendemos",
  "anses",
  "api",
  "app",
  "arca",
  "argentina",
  "assets",
  "ayuda",
  "banco",
  "banco-ciudad",
  "banco-credicoop",
  "banco-galicia",
  "banco-macro",
  "banco-nacion",
  "banco-patagonia",
  "banco-provincia",
  "banco-santander",
  "bancos",
  "bbva",
  "belo",
  "blog",
  "bot",
  "brubank",
  "contacto",
  "cuenta",
  "cuenta-dni",
  "cuentadni",
  "dashboard",
  "docs",
  "galicia",
  "gobierno",
  "health",
  "hsbc",
  "icbc",
  "lemon",
  "login",
  "logout",
  "mercado-pago",
  "mercadolibre",
  "mercadopago",
  "mi-argentina",
  "miargentina",
  "modo",
  "naranja-x",
  "naranjax",
  "pago",
  "pagos",
  "pami",
  "panel",
  "personal-pay",
  "precios",
  "prex",
  "privacidad",
  "registro",
  "renaper",
  "reservas",
  "reservas-api",
  "santander",
  "seguridad",
  "soporte",
  "static",
  "status",
  "supervielle",
  "terminos",
  "uala",
  "verificacion",
  "verificar",
  "webhook",
  "webhooks",
  "www",
];

/**
 * Formato de un slug de negocio: minúsculas y números separados por guiones sueltos (ni al borde ni dobles). Es el
 * `PATRON_SLUG` del web-backend; un test de pytest lo compara.
 */
const FORMATO_SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/** Largo máximo que acepta el web-backend (`MAX_LARGO_SLUG`); más largo es 422 y ningún negocio puede tenerlo. */
export const MAX_LARGO_SLUG = 100;

export type TipoDeRuta = "reservado" | "invalido" | "negocio";

/** Qué es el primer tramo de la ruta: un nombre reservado, algo que no puede ser un slug, o un posible negocio. */
export function clasificarSlug(slug: string): TipoDeRuta {
  if (SLUGS_RESERVADOS.includes(slug)) return "reservado";
  if (slug.length > MAX_LARGO_SLUG || !FORMATO_SLUG.test(slug)) return "invalido";
  return "negocio";
}
