import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorApi, ErrorRed, solicitar, solicitarSinContenido, TIEMPO_MAXIMO_MS } from "./cliente";
import { instalarBackend, ORIGEN_API } from "../test/falsoBackend";
import { ahoraDelServidor } from "./relojDelServidor";

const OK = { cuerpo: { dato: 1 } };

afterEach(() => {
  vi.useRealTimers();
});

describe("pedidos", () => {
  it("van al origen configurado, con la cookie (credentials) y sin Authorization", async () => {
    const backend = instalarBackend({ "GET /a": [OK] });
    await expect(solicitar("/a")).resolves.toEqual({ dato: 1 });
    expect(backend.llamadas[0]).toMatchObject({ url: `${ORIGEN_API}/a`, credentials: "include" });
    expect(backend.llamadas[0]?.headers.has("Authorization")).toBe(false);
  });

  it("arman la query sin los parámetros indefinidos", async () => {
    const backend = instalarBackend({ "GET /a": [OK] });
    await solicitar("/a", { consulta: { desde: "2026-12-20", profesional_id: undefined, hasta: "2026-12-21" } });
    expect(backend.llamadas[0]?.url).toBe(`${ORIGEN_API}/a?desde=2026-12-20&hasta=2026-12-21`);
  });

  it("mandan el cuerpo como JSON", async () => {
    const llamadas: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        llamadas.push([init.method, new Headers(init.headers).get("Content-Type"), init.body]);
        return new Response(JSON.stringify(OK.cuerpo), { status: 200 });
      }),
    );
    await solicitar("/a", { metodo: "POST", cuerpo: { email: "ana@example.com" } });
    expect(llamadas).toEqual([["POST", "application/json", '{"email":"ana@example.com"}']]);
  });

  it("mandan las cabeceras extra junto con la de JSON y sin pisar Authorization", async () => {
    const backend = instalarBackend({ "POST /a": [OK] });
    await solicitar("/a", { metodo: "POST", cuerpo: { x: 1 }, cabeceras: { "Idempotency-Key": "clave-1" } });
    const cabeceras = backend.llamadas[0]?.headers;
    expect(cabeceras?.get("Idempotency-Key")).toBe("clave-1");
    expect(cabeceras?.get("Content-Type")).toBe("application/json");
    expect(cabeceras?.has("Authorization")).toBe(false);
  });

  it("solicitarSinContenido acepta un 204", async () => {
    const backend = instalarBackend({ "DELETE /a": [{ status: 204 }] });
    await expect(solicitarSinContenido("/a", { metodo: "DELETE" })).resolves.toBeUndefined();
    expect(backend.cuantas("DELETE /a")).toBe(1);
  });
});

describe("ErrorApi: las variantes de error del backend", () => {
  it("404 no_disponible trae estado, código y mensaje", async () => {
    instalarBackend({ "GET /a": [{ status: 404, cuerpo: { detail: { codigo: "no_disponible", mensaje: "Este negocio no está disponible." } } }] });
    const e = await solicitar("/a").catch((x: unknown) => x);
    expect(e).toBeInstanceOf(ErrorApi);
    expect(e).toMatchObject({ estado: 404, codigo: "no_disponible", message: "Este negocio no está disponible.", campos: [], horasPlazo: null, slugVigente: null });
  });

  it("422 parametros_invalidos trae los nombres de los campos", async () => {
    instalarBackend({
      "GET /a": [{ status: 422, cuerpo: { detail: { codigo: "parametros_invalidos", mensaje: "Revisá los datos.", campos: ["desde", "hasta"] } } }],
    });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 422, codigo: "parametros_invalidos", campos: ["desde", "hasta"] });
  });

  it("409 fuera_de_plazo trae las horas del plazo", async () => {
    instalarBackend({ "POST /a": [{ status: 409, cuerpo: { detail: { codigo: "fuera_de_plazo", mensaje: "Fuera de plazo.", horas_plazo: 24 } } }] });
    await expect(solicitar("/a", { metodo: "POST" })).rejects.toMatchObject({ estado: 409, codigo: "fuera_de_plazo", horasPlazo: 24 });
  });

  it("409 demasiados_cambios trae el motivo del tope", async () => {
    instalarBackend({ "POST /a": [{ status: 409, cuerpo: { detail: { codigo: "demasiados_cambios", mensaje: "Tope.", motivo: "cliente" } } }] });
    await expect(solicitar("/a", { metodo: "POST" })).rejects.toMatchObject({ estado: 409, codigo: "demasiados_cambios", motivo: "cliente" });
  });

  it("301 slug_redirigido, si llegara hasta acá, trae el slug vigente", async () => {
    instalarBackend({
      "GET /a": [{ status: 301, cuerpo: { detail: { codigo: "slug_redirigido", mensaje: "El negocio cambió su dirección.", slug_vigente: "barberia-nueva" } } }],
    });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 301, codigo: "slug_redirigido", slugVigente: "barberia-nueva" });
  });

  it.each([
    ["30", 30],
    [undefined, null],
    ["abc", null],
    ["0", null],
  ])("429 con Retry-After %s da una espera de %s", async (cabecera, esperado) => {
    instalarBackend({
      "POST /a": [
        {
          status: 429,
          cuerpo: { detail: { codigo: "demasiados_pedidos", mensaje: "Pediste muchos códigos." } },
          headers: cabecera === undefined ? {} : { "Retry-After": cabecera },
        },
      ],
    });
    await expect(solicitar("/a", { metodo: "POST" })).rejects.toMatchObject({ estado: 429, codigo: "demasiados_pedidos", reintentarEnSeg: esperado });
  });

  it("503 con Retry-After también expone la espera", async () => {
    instalarBackend({
      "GET /a": [{ status: 503, cuerpo: { detail: { codigo: "base_no_disponible", mensaje: "Probá en unos segundos." } }, headers: { "Retry-After": "5" } }],
    });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 503, codigo: "base_no_disponible", reintentarEnSeg: 5 });
  });

  it("un JSON de error sin la forma del backend queda como error_desconocido con su estado", async () => {
    instalarBackend({ "GET /a": [{ status: 500, cuerpo: { otra: "cosa" } }] });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 500, codigo: "error_desconocido" });
  });
});

describe("ErrorRed", () => {
  it("fetch que falla (sin red) es sin_conexion", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const e = await solicitar("/a").catch((x: unknown) => x);
    expect(e).toBeInstanceOf(ErrorRed);
    expect(e).toMatchObject({ causa: "sin_conexion" });
  });

  it("un 200 que no es JSON es respuesta_invalida", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>hola</html>", { status: 200 })));
    await expect(solicitar("/a")).rejects.toMatchObject({ name: "ErrorRed", causa: "respuesta_invalida" });
  });

  it("un error del servidor o del proxy que no es JSON es respuesta_invalida", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("Bad Gateway", { status: 502 })));
    await expect(solicitar("/a")).rejects.toMatchObject({ name: "ErrorRed", causa: "respuesta_invalida" });
  });

  it("sin respuesta dentro del tiempo máximo es tiempo_agotado", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_resolver, rechazar) => {
            init.signal?.addEventListener("abort", () => rechazar(new DOMException("abortado", "AbortError")));
          }),
      ),
    );
    const resultado = solicitar("/a").catch((x: unknown) => x);
    await vi.advanceTimersByTimeAsync(TIEMPO_MAXIMO_MS + 1);
    expect(await resultado).toMatchObject({ name: "ErrorRed", causa: "tiempo_agotado" });
  });

  it("cancelar con la señal propia no es un error de red: se propaga la cancelación", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise((_resolver, rechazar) => {
            init.signal?.addEventListener("abort", () => rechazar(new DOMException("abortado", "AbortError")));
          }),
      ),
    );
    const control = new AbortController();
    const resultado = solicitar("/a", { senal: control.signal }).catch((x: unknown) => x);
    control.abort();
    const e = await resultado;
    expect(e).not.toBeInstanceOf(ErrorRed);
    expect(e).toMatchObject({ name: "AbortError" });
  });
});

describe("fecha del servidor", () => {
  const FECHA = "Tue, 22 Dec 2026 18:00:00 GMT";

  it("toma la cabecera Date de una respuesta correcta", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-22T18:00:00Z"));
    instalarBackend({ "GET /a": [{ ...OK, headers: { Date: FECHA } }] });
    await solicitar("/a");
    expect(ahoraDelServidor().toISOString()).toBe("2026-12-22T18:00:00.000Z");
  });

  it("también de una respuesta de error del backend", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-22T18:00:00Z"));
    instalarBackend({ "GET /a": [{ status: 400, cuerpo: { detail: { codigo: "fecha_fuera_de_rango" } }, headers: { Date: FECHA } }] });
    await expect(solicitar("/a")).rejects.toBeInstanceOf(ErrorApi);
    expect(ahoraDelServidor().toISOString()).toBe("2026-12-22T18:00:00.000Z");
  });

  it("sin cabecera Date legible el pedido funciona igual y el reloj queda como estaba", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-11-22T18:00:00Z"));
    instalarBackend({ "GET /a": [OK] });
    await expect(solicitar("/a")).resolves.toEqual({ dato: 1 });
    expect(ahoraDelServidor().toISOString()).toBe("2026-11-22T18:00:00.000Z");
  });
});
