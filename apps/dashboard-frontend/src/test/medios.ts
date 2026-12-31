import { vi } from "vitest";

/** Simula el ancho de la ventana para `matchMedia` (sin esto la app se ve como en un celular: ver setup.ts). */
export function conAncho(px: number) {
  vi.stubGlobal("matchMedia", (consulta: string) => ({
    matches: px >= Number(/min-width:\s*(\d+)px/.exec(consulta)?.[1] ?? Infinity),
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
}
