import { act } from "@testing-library/react";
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
export type ManejadorFalso = (url: string, cuerpo: unknown) => RespuestaFalsa | Promise<RespuestaFalsa>;

export interface Llamada {
  clave: string;
  /** Dirección completa pedida, con query. */
  url: string;
  credentials: RequestCredentials | undefined;
  headers: Headers;
  /** Cuerpo JSON enviado (`undefined` si no hubo). */
  cuerpo: unknown;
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
    const cuerpo: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    llamadas.push({ clave, url, credentials: init?.credentials, headers: new Headers(init?.headers), cuerpo });

    const manejador = rutas[clave];
    if (!manejador) return respuesta({ status: 404, cuerpo: { detail: { codigo: "no_disponible", mensaje: "Este negocio no está disponible." } } });
    let r: RespuestaFalsa;
    if (typeof manejador === "function") {
      r = await Promise.race([manejador(url, cuerpo), alCancelar(init?.signal)]);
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

/** Como el `fetch` real, un pedido cancelado (por quien llama o por el tiempo máximo) se rechaza con un `AbortError`. */
function alCancelar(senal: AbortSignal | null | undefined): Promise<never> {
  return new Promise((_, rechazo) => {
    const cortar = () => rechazo(new DOMException("Cancelado", "AbortError"));
    if (senal?.aborted) cortar();
    else senal?.addEventListener("abort", cortar, { once: true });
  });
}

/** Un pedido que el backend simulado nunca contesta: solo termina cuando se agota el tiempo máximo. */
export const SIN_RESPUESTA: ManejadorFalso = () => new Promise<RespuestaFalsa>(() => undefined);

/** Hace que el tiempo máximo de un pedido (15 s) venza enseguida, sin esperar. Se deshace con `vi.restoreAllMocks()`. */
export function acortarTiempoMaximo(): void {
  const real = globalThis.setTimeout.bind(globalThis);
  vi.spyOn(globalThis, "setTimeout").mockImplementation(((f: () => void, ms?: number, ...resto: unknown[]) =>
    real(f, ms === 15_000 ? 1 : ms, ...resto)) as unknown as typeof setTimeout);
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
        articulo: "un",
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

/**
 * Un pedido cuya respuesta el test retiene: el manejador (`manejar`) deja pendiente el pedido y avisa que llegó, y
 * `soltar` espera a que haya llegado antes de responderlo. Así nunca se suelta una respuesta que todavía no se pidió, y el
 * test no depende de cuánto tarda la pantalla en hacer el pedido.
 */
export interface Retenida {
  /** Se usa como manejador de la ruta; devuelve la respuesta cuando el test la suelta. */
  manejar: () => Promise<RespuestaFalsa>;
  /** Se cumple cuando el pedido llegó al backend simulado. */
  llego: Promise<void>;
  /** Espera a que el pedido llegue y recién ahí lo responde (por defecto, 200 con cuerpo vacío). */
  soltar: (respuesta?: RespuestaFalsa) => Promise<void>;
  /** Espera a que el pedido llegue y recién ahí lo hace fallar como una caída de la red (el `fetch` se rechaza). */
  fallar: (error?: Error) => Promise<void>;
}

export function retenida(): Retenida {
  // Los ejecutores de las promesas corren al crearlas: las tres funciones quedan asignadas antes de usarse.
  let avisar!: () => void;
  let responder!: (r: RespuestaFalsa) => void;
  let rechazar!: (e: Error) => void;
  const llego = new Promise<void>((r) => (avisar = r));
  const pendiente = new Promise<RespuestaFalsa>((resolver, rechazo) => {
    responder = resolver;
    rechazar = rechazo;
  });
  return {
    manejar: () => {
      avisar();
      return pendiente;
    },
    llego,
    soltar: async (respuesta = {}) => {
      await llego;
      responder(respuesta);
    },
    fallar: async (error = new TypeError("Failed to fetch")) => {
      await llego;
      rechazar(error);
    },
  };
}

/**
 * Deja que la pantalla procese lo que ya llegó: cede un turno completo del bucle de eventos (no espera un tiempo) y vacía el
 * trabajo pendiente de React. Sirve para afirmar que algo NO apareció después de soltar una respuesta tardía.
 */
export async function asentar(): Promise<void> {
  for (let i = 0; i < 2; i++) {
    await act(async () => {
      await new Promise<void>((resolver) => {
        const canal = new MessageChannel();
        canal.port1.onmessage = () => {
          canal.port1.close();
          resolver();
        };
        canal.port2.postMessage(null);
      });
    });
  }
}

/** El 404 que el backend da a un slug inexistente, dado de baja o suspendido. */
export const NO_DISPONIBLE: RespuestaFalsa = {
  status: 404,
  cuerpo: { detail: { codigo: "no_disponible", mensaje: "Este negocio no está disponible." } },
};

/** Un horario libre como lo devuelve el backend: inicio y fin con el desfase de Buenos Aires (-03:00). */
export function huecoDePrueba(inicio: string, minutos = 30): Esquemas["HuecoOut"] {
  const fin = new Date(new Date(inicio).getTime() + minutos * 60_000 - 3 * 3_600_000).toISOString().replace(/\.\d{3}Z$/, "-03:00");
  return { inicio, fin };
}

/** Un `GET /negocios/{slug}/huecos` con esos inicios (por ejemplo `"2026-12-18T10:00:00-03:00"`). */
export function huecosDePrueba(inicios: readonly string[], zona = "America/Argentina/Buenos_Aires"): Pick<Esquemas["HuecosNegocioOut"], "zona_horaria" | "huecos"> {
  return { zona_horaria: zona, huecos: inicios.map((i) => huecoDePrueba(i)) };
}

/** Un `GET /negocios/{slug}/huecos` de la página del negocio: además dice si la ventana llegó al último día reservable. */
export function huecosNegocioDePrueba(
  inicios: readonly string[],
  limite: { limiteAlcanzado: boolean; ultimaFecha: string } = { limiteAlcanzado: false, ultimaFecha: "2027-03-22" },
): Esquemas["HuecosNegocioOut"] {
  return { ...huecosDePrueba(inicios), limite_alcanzado: limite.limiteAlcanzado, ultima_fecha: limite.ultimaFecha };
}

/** El error que el backend da con `{detail: {codigo, mensaje}}`. */
export function errorDePrueba(status: number, codigo: string, headers?: Record<string, string>): RespuestaFalsa {
  return { status, cuerpo: { detail: { codigo, mensaje: "Mensaje del servidor." } }, headers };
}

export const IDS = {
  lucia: "5c1b0f1e-7d44-4a52-8f0a-2a9b3e6d4c21",
  mateo: "6d2c1a2f-8e55-4b63-9a1b-3b0c4f7e5d32",
  sofia: "7e3d2b30-9f66-4c74-8b2c-4c1d508f6e43",
  corte: "8a0f2f0e-3b8e-4c43-9b53-1d6c5c1f7a10",
  color: "9b1a3a1f-4c9f-4d54-8c64-2e7d6d2a8b21",
  peinado: "ac2b4b20-5da0-4e65-9d75-3f8e7e3b9c32",
  sinEquipo: "bd3c5c31-6eb1-4f76-8e86-4a9f8f4cad43",
} as const;

/** Un negocio con tres profesionales y cuatro servicios: uno con un solo profesional y otro sin ninguno. */
export function negocioConEquipo(cambios: Partial<Esquemas["NegocioOut"]> = {}): Esquemas["NegocioOut"] {
  return negocioDePrueba({
    servicios: [
      { id: IDS.corte, nombre: "Corte de pelo", articulo: "un", duracion_minutos: 30, precio: 8500, profesionales: [IDS.lucia, IDS.mateo] },
      { id: IDS.color, nombre: "Color", articulo: "un", duracion_minutos: 90, precio: 24000.5, profesionales: [IDS.lucia] },
      { id: IDS.peinado, nombre: "Peinado", articulo: "un", duracion_minutos: 60, precio: 0, profesionales: [IDS.mateo, IDS.sofia] },
      { id: IDS.sinEquipo, nombre: "Masaje", articulo: "un", duracion_minutos: 45, precio: 12000, profesionales: [] },
    ],
    profesionales: [
      { id: IDS.lucia, nombre: "Lucía Fernández", servicios: [IDS.corte, IDS.color] },
      { id: IDS.mateo, nombre: "Mateo Ruiz", servicios: [IDS.corte, IDS.peinado] },
      { id: IDS.sofia, nombre: "Sofía Paz", servicios: [IDS.peinado] },
    ],
    ...cambios,
  });
}
