import { instalarBackend, sesionDe } from "../../test/falsoBackend";

/** Datos compartidos por los tests de Clientes. */
export const OWNER = sesionDe({ is_owner: true, aal: "aal2" });

export const VISITAS_DE_FILA = { ultima_visita: null, proximo_turno: null, para_recuperar: false };
export const VISITAS_DE_FICHA = { ...VISITAS_DE_FILA, visitas: 0, intervalo_dias: null };

/** El backend simulado, con los packs y servicios que pide toda ficha (vacíos salvo que el test diga otra cosa). */
export function instalarClientes(rutas: Parameters<typeof instalarBackend>[0]) {
  return instalarBackend({
    "GET /auth/sesion": [OWNER],
    "GET /local/settings": [{ cuerpo: { settings: {} } }],
    "GET /packs": [{ cuerpo: { packs: [], limite: 200, offset: 0 } }],
    "GET /servicios": [{ cuerpo: { servicios: [] } }],
    ...rutas,
  });
}
