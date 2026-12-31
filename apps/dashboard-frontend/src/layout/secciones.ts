import type { Seccion } from "./permisos";

/**
 * Secciones del panel, en el orden en que se muestran: las pestañas (`enBarra`) y después lo que va en "Más". Cada
 * pantalla de negocio agrega acá su entrada junto con su ruta, con el `permission_key` que la habilita; no se listan
 * secciones cuyas pantallas todavía no existen.
 */
export const SECCIONES: readonly Seccion[] = [
  { ruta: "/", etiqueta: "Hoy", enBarra: true },
  { ruta: "/turnos", etiqueta: "Agenda", permiso: "view_bookings", enBarra: true },
  { ruta: "/clientes", etiqueta: "Clientes", permiso: "view_bookings", enBarra: true },
  // La lectura del catálogo, la disponibilidad y los datos del local es de cualquier staff: lo que se oculta por
  // permiso son las acciones de cada pantalla (el backend decide igual).
  { ruta: "/servicios", etiqueta: "Servicios" },
  { ruta: "/packs", etiqueta: "Packs", permiso: "view_bookings" },
  { ruta: "/profesionales", etiqueta: "Profesionales" },
  { ruta: "/disponibilidad", etiqueta: "Disponibilidad" },
  { ruta: "/equipo", etiqueta: "Equipo", permiso: "manage_staff" },
  { ruta: "/local", etiqueta: "Datos del local" },
  { ruta: "/apariencia", etiqueta: "Apariencia", permiso: "manage_schedule" },
  { ruta: "/avisos", etiqueta: "Avisos", permiso: "manage_staff" },
  { ruta: "/cancelar-por-email", etiqueta: "Cancelar por email", permiso: ["view_bookings", "approve_bookings"] },
  { ruta: "/cuenta", etiqueta: "Mi cuenta" },
];
