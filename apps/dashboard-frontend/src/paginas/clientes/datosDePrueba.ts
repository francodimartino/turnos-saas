import { waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { expect } from "vitest";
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

/** Lo que anticipa `GET /clientes/{id}/unir`. */
export const ANTICIPO = (email: string | null, en_conflicto = false) => ({ cuerpo: { email, en_conflicto } });

/** Elige la ficha que queda y espera a que "Unir fichas" se pueda tocar. */
export async function elegirFicha(u: UserEvent, hoja: HTMLElement, cual: RegExp) {
  await u.click(within(hoja).getByRole("radio", { name: cual }));
  await waitFor(() => expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeEnabled());
}
