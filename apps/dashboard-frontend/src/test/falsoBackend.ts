import { act, waitFor } from "@testing-library/react";
import { expect, vi } from "vitest";

export interface RespuestaFalsa {
  status?: number;
  cuerpo?: unknown;
  /** Headers extra de la respuesta (por ejemplo `Retry-After`). */
  headers?: Record<string, string>;
}

/** Puede devolver una promesa para retener la respuesta y observar el estado en vuelo. */
export type ManejadorFalso = (cuerpo: unknown, url: string) => RespuestaFalsa | Promise<RespuestaFalsa>;

export interface Llamada {
  clave: string;
  /** Ruta con query string, para verificar filtros. */
  url: string;
  cuerpo: unknown;
  credentials: RequestCredentials | undefined;
  /** `Content-Type` enviado (los cuerpos binarios no se parsean: se guardan en `cuerpo` como `Blob`). */
  tipoContenido: string | undefined;
  /** Valor de `Idempotency-Key` enviado, si lo hubo. */
  claveIdempotencia: string | undefined;
  cabeceras: Headers;
}

/**
 * Lo que la Agenda pide de paso (los huecos del día y las notas del turno elegido): vacío, salvo que el test diga otra
 * cosa.
 */
function porOmision(clave: string): RespuestaFalsa[] | undefined {
  // Desactivar una cuenta mira si alguien atiende con ella.
  if (clave === "GET /profesionales") return [{ cuerpo: [] }];
  if (clave === "GET /agenda") return [{ cuerpo: { profesionales: [] } }];
  // Lo piden las pantallas sin negocio y Mi cuenta: sin invitaciones pendientes, salvo que el test diga otra cosa.
  if (clave === "GET /auth/invitaciones") return [{ cuerpo: { invitaciones: [] } }];
  if (/^GET \/turnos\/[^/]+$/.test(clave)) return [{ cuerpo: { notas: null } }];
  return undefined;
}

/**
 * Reemplaza `fetch` por un dashboard-backend simulado. Las claves son "METODO /ruta". Un manejador puede ser una
 * función o una lista de respuestas que se consumen en orden (la última se repite).
 */
export function instalarBackend(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]>) {
  const llamadas: Llamada[] = [];
  const contadores: Record<string, number> = {};

  const falso = vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const ruta = new URL(String(entrada), "http://localhost").pathname;
    const clave = `${init?.method ?? "GET"} ${ruta}`;
    const cuerpo: unknown =
      typeof init?.body === "string" ? JSON.parse(init.body) : init?.body instanceof Blob ? init.body : undefined;
    const cabeceras = new Headers(init?.headers);
    const tipoContenido = cabeceras.get("Content-Type") ?? undefined;
    const claveIdempotencia = cabeceras.get("Idempotency-Key") ?? undefined;
    llamadas.push({ clave, url: String(entrada), cuerpo, credentials: init?.credentials, tipoContenido, claveIdempotencia, cabeceras });

    const manejador = rutas[clave] ?? porOmision(clave);
    if (!manejador) return new Response(JSON.stringify({ detail: "no existe" }), { status: 404 });
    let r: RespuestaFalsa;
    if (typeof manejador === "function") {
      r = await manejador(cuerpo, String(entrada));
    } else {
      const i = contadores[clave] ?? 0;
      contadores[clave] = i + 1;
      r = manejador[Math.min(i, manejador.length - 1)] ?? {};
    }
    const status = r.status ?? 200;
    if (status === 204) return new Response(null, { status });
    return new Response(JSON.stringify(r.cuerpo ?? {}), { status, headers: { "Content-Type": "application/json", ...r.headers } });
  });
  vi.stubGlobal("fetch", falso);
  return { llamadas, cuantas: (clave: string) => llamadas.filter((l) => l.clave === clave).length };
}

/**
 * Una respuesta que se suelta a mano. `responder` espera a que el pedido haya llegado al backend antes de contestar,
 * así el test no depende de cuánto tarde en llegar.
 */
export function retenida() {
  let soltar: ((r: RespuestaFalsa) => void) | undefined;
  return {
    manejador: () => new Promise<RespuestaFalsa>((ok) => (soltar = ok)),
    async responder(r: RespuestaFalsa) {
      await waitFor(() => expect(soltar).toBeDefined());
      await act(async () => soltar?.(r));
    },
  };
}

export const SIN_SESION: RespuestaFalsa = {
  status: 401,
  cuerpo: { detail: { codigo: "no_autenticado", mensaje: "Sesión inválida o expirada" } },
};

export function sesionDe(datos: {
  is_owner: boolean;
  aal: "aal1" | "aal2";
  permisos?: string[];
  factor_mfa_id?: string | null;
}): RespuestaFalsa {
  return { cuerpo: { user_id: "u-1", tenant_id: "t-1", ...datos } };
}
