export interface Seccion {
  ruta: string;
  etiqueta: string;
  /** Trazo del ícono (`<path d>` en una caja de 24 px). Es decorativo: el nombre lo da la etiqueta. */
  icono: string;
}

/** Registro de secciones del panel: las pantallas de administración se suman acá. */
export const SECCIONES: readonly Seccion[] = [
  { ruta: "/", etiqueta: "Inicio", icono: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" },
  { ruta: "/tenants", etiqueta: "Negocios", icono: "M4 10h16v10H4zM3 10l2-6h14l2 6M10 20v-5h4v5" },
  { ruta: "/notificaciones", etiqueta: "Notificaciones", icono: "M6 16V11a6 6 0 1 1 12 0v5l2 2H4zM10 21h4" },
  { ruta: "/configuracion", etiqueta: "Configuración", icono: "M4 7h10M18 7h2M16 5v4M4 17h2M10 17h10M8 15v4" },
];
