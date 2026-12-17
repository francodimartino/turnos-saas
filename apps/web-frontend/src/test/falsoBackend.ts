import { vi } from "vitest";
import type { Esquemas } from "../api/tipos";

export const ORIGEN_API = "https://reservas-api.test";

export interface RespuestaFalsa {
  status?: number;
  cuerpo?: unknown;
  /** Headers extra de la respuesta (por ejemplo `Retry-After`). */
  headers?: Record<string, string>;
}

/** Puede devolver una promesa para retener la respuesta y observar el estado en vuelo. */
export type ManejadorFalso = (url: string) => RespuestaFalsa | Promise<RespuestaFalsa>;

export interface Llamada {
  clave: string;
  /** Dirección completa pedida, con query. */
  url: string;
  credentials: RequestCredentials | undefined;
  headers: Headers;
}

/**
 * Reemplaza `fetch` por un web-backend simulado. Las claves son "METODO /ruta". Un manejador puede ser una función o
 * una lista de respuestas que se consumen en orden (la última se repite). Una ruta sin manejador responde 404 con la
 * forma de error del backend.
 */
export function instalarBackend(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]>) {
  const llamadas: Llamada[] = [];
  const contadores: Record<string, number> = {};

  const falso = vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const url = String(entrada);
    const clave = `${init?.method ?? "GET"} ${new URL(url).pathname}`;
    llamadas.push({ clave, url, credentials: init?.credentials, headers: new Headers(init?.headers) });

    const manejador = rutas[clave];
    if (!manejador) return respuesta({ status: 404, cuerpo: { detail: { codigo: "no_disponible", mensaje: "Este negocio no está disponible." } } });
    let r: RespuestaFalsa;
    if (typeof manejador === "function") {
      r = await manejador(url);
    } else {
      const i = contadores[clave] ?? 0;
      contadores[clave] = i + 1;
      r = manejador[Math.min(i, manejador.length - 1)] ?? {};
    }
    return respuesta(r);
  });
  vi.stubGlobal("fetch", falso);
  return { llamadas, cuantas: (clave: string) => llamadas.filter((l) => l.clave === clave).length };
}

function respuesta(r: RespuestaFalsa): Response {
  const status = r.status ?? 200;
  if (status === 204) return new Response(null, { status });
  return new Response(JSON.stringify(r.cuerpo ?? {}), { status, headers: { "Content-Type": "application/json", ...r.headers } });
}

/** Un negocio como lo devuelve `GET /negocios/{slug}` (campos de `NegocioOut`). */
export function negocioDePrueba(cambios: Partial<Esquemas["NegocioOut"]> = {}): Esquemas["NegocioOut"] {
  return {
    nombre: "Barbería del Centro",
    slug: "barberia-del-centro",
    logo: null,
    color_principal: "#0B4F8A",
    color_secundario: "#F5A623",
    direccion: "Belgrano 1234, Rosario",
    zona_horaria: "America/Argentina/Buenos_Aires",
    servicios: [
      {
        id: "8a0f2f0e-3b8e-4c43-9b53-1d6c5c1f7a10",
        nombre: "Corte de pelo",
        duracion_minutos: 30,
        precio: 8500,
        profesionales: ["5c1b0f1e-7d44-4a52-8f0a-2a9b3e6d4c21"],
      },
    ],
    profesionales: [
      { id: "5c1b0f1e-7d44-4a52-8f0a-2a9b3e6d4c21", nombre: "Lucía Fernández", servicios: ["8a0f2f0e-3b8e-4c43-9b53-1d6c5c1f7a10"] },
    ],
    ...cambios,
  };
}

/** El 404 que el backend da a un slug inexistente, dado de baja o suspendido. */
export const NO_DISPONIBLE: RespuestaFalsa = {
  status: 404,
  cuerpo: { detail: { codigo: "no_disponible", mensaje: "Este negocio no está disponible." } },
};
