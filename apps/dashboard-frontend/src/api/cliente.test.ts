import { describe, expect, it, vi } from "vitest";
import { ErrorApi, registrarAlPerderSesion, reiniciarEstadoDeRefresh, solicitar, recordarPersona } from "./cliente";
import { instalarBackend, SIN_SESION } from "../test/falsoBackend";

const OK = { cuerpo: { dato: 1 } };

describe("ErrorApi.reintentarEnSeg", () => {
  it.each([
    ["30", 30],
    [undefined, null],
    ["abc", null],
    ["0", null],
  ])("con Retry-After %s vale %s", async (cabecera, esperado) => {
    instalarBackend({
      "GET /a": [
        {
          status: 429,
          cuerpo: { detail: { codigo: "demasiados_intentos" } },
          headers: cabecera === undefined ? {} : { "Retry-After": cabecera },
        },
      ],
    });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 429, reintentarEnSeg: esperado });
  });
});

describe("solicitar: 422 de validación", () => {
  it("un 422 de dominio conserva su código y su mensaje", async () => {
    instalarBackend({
      "PATCH /x": [
        {
          status: 422,
          cuerpo: { detail: { codigo: "parametros_invalidos", mensaje: "Los parámetros del pedido no son válidos." } },
        },
      ],
    });
    await expect(solicitar("/x", { metodo: "PATCH", cuerpo: {} })).rejects.toMatchObject({
      estado: 422,
      codigo: "parametros_invalidos",
      message: "Los parámetros del pedido no son válidos.",
    });
  });

  it("un 422 con otra forma (lista) no se interpreta: mensaje genérico", async () => {
    instalarBackend({
      "PATCH /x": [{ status: 422, cuerpo: { detail: [{ loc: ["body", "a"], msg: "a fuera de rango" }] } }],
    });
    await expect(solicitar("/x", { metodo: "PATCH", cuerpo: {} })).rejects.toMatchObject({
      estado: 422,
      codigo: "datos_invalidos",
      message: "Revisá los datos ingresados",
    });
  });
});

describe("solicitar: 422 sin cuerpo JSON válido", () => {
  it.each([
    ["vacío", ""],
    ["no JSON", "<html>error</html>"],
  ])("un 422 con cuerpo %s da el mensaje genérico y solo lanza ErrorApi", async (_nombre, texto) => {
    const fetchFalso = vi.fn().mockResolvedValue(new Response(texto, { status: 422 }));
    vi.stubGlobal("fetch", fetchFalso);
    try {
      const error = await solicitar("/x", { metodo: "PATCH", cuerpo: {} }).catch((e: unknown) => e);
      expect(error).toBeInstanceOf(ErrorApi);
      expect(error).toMatchObject({ estado: 422, codigo: "datos_invalidos", message: "Revisá los datos ingresados" });
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("solicitar: renovación ante 401", () => {
  it("ante un 401 llama una vez a /auth/refrescar y reintenta la petición original una vez", async () => {
    const backend = instalarBackend({
      "GET /turnos": [SIN_SESION, OK],
      "POST /auth/refrescar": [{ cuerpo: { expira_en: 3600 } }],
    });
    await expect(solicitar("/turnos")).resolves.toEqual({ dato: 1 });
    expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
    expect(backend.cuantas("GET /turnos")).toBe(2);
  });

  it("reintenta también las peticiones que no son GET", async () => {
    // Lo que escribe solo se repite si se sabe de quién es la pestaña.
    recordarPersona("u-1");
    const backend = instalarBackend({
      "POST /turnos": [SIN_SESION, OK],
      "GET /auth/sesion": [{ cuerpo: { user_id: "u-1" } }],
      "POST /auth/refrescar": [{}],
    });
    await solicitar("/turnos", { metodo: "POST", cuerpo: { a: 1 } });
    expect(backend.llamadas.filter((l) => l.clave === "POST /turnos").map((l) => l.cuerpo)).toEqual([{ a: 1 }, { a: 1 }]);
  });

  it("con 3 peticiones en paralelo que reciben 401 hace un único refresh", async () => {
    const backend = instalarBackend({
      "GET /a": [SIN_SESION, OK],
      "GET /b": [SIN_SESION, OK],
      "GET /c": [SIN_SESION, OK],
      "POST /auth/refrescar": [{}],
    });
    await Promise.all([solicitar("/a"), solicitar("/b"), solicitar("/c")]);
    expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
    expect(backend.cuantas("GET /a") + backend.cuantas("GET /b") + backend.cuantas("GET /c")).toBe(6);
  });

  it("si el refresh falla devuelve el error original, avisa a la app y no entra en bucle", async () => {
    const backend = instalarBackend({ "GET /a": [SIN_SESION], "GET /b": [SIN_SESION], "POST /auth/refrescar": [SIN_SESION] });
    const alPerder = vi.fn();
    registrarAlPerderSesion(alPerder);
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 401, codigo: "no_autenticado" });
    expect(alPerder).toHaveBeenCalledTimes(1);
    expect(backend.cuantas("GET /a")).toBe(1);
    // Mientras la sesión esté perdida no se vuelve a pegarle al refresh.
    await expect(solicitar("/b")).rejects.toBeInstanceOf(ErrorApi);
    expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
  });

  const TOPE_DE_REFRESCO = {
    status: 429,
    cuerpo: { detail: { codigo: "demasiados_intentos" } },
    headers: { "Retry-After": "30" },
  };

  it("un 429 del refresh sale como 429, no se reintenta y no da la sesión por perdida", async () => {
    const backend = instalarBackend({
      "GET /a": [SIN_SESION, SIN_SESION, { cuerpo: {} }],
      "POST /auth/refrescar": [TOPE_DE_REFRESCO, {}],
    });
    const alPerder = vi.fn();
    registrarAlPerderSesion(alPerder);
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 429, reintentarEnSeg: 30 });
    expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
    expect(backend.cuantas("GET /a")).toBe(1);
    expect(alPerder).not.toHaveBeenCalled();
    // La petición siguiente vuelve a refrescar.
    await expect(solicitar("/a")).resolves.toEqual({});
    expect(backend.cuantas("POST /auth/refrescar")).toBe(2);
  });

  it("las peticiones que comparten la renovación reciben todas el 429", async () => {
    const backend = instalarBackend({
      "GET /a": [SIN_SESION],
      "GET /b": [SIN_SESION],
      "GET /c": [SIN_SESION],
      "POST /auth/refrescar": [TOPE_DE_REFRESCO],
    });
    const alPerder = vi.fn();
    registrarAlPerderSesion(alPerder);
    const resultados = await Promise.allSettled([solicitar("/a"), solicitar("/b"), solicitar("/c")]);
    for (const r of resultados) expect(r).toMatchObject({ status: "rejected", reason: { estado: 429, reintentarEnSeg: 30 } });
    expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
    expect(alPerder).not.toHaveBeenCalled();
  });

  it("después de un 429, un 401 del refresh sí cierra la sesión", async () => {
    instalarBackend({ "GET /a": [SIN_SESION], "POST /auth/refrescar": [TOPE_DE_REFRESCO, SIN_SESION] });
    const alPerder = vi.fn();
    registrarAlPerderSesion(alPerder);
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 429 });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 401 });
    expect(alPerder).toHaveBeenCalledTimes(1);
  });

  it("si el segundo intento también da 401 no vuelve a refrescar", async () => {
    const backend = instalarBackend({ "GET /a": [SIN_SESION], "POST /auth/refrescar": [{}] });
    await expect(solicitar("/a")).rejects.toMatchObject({ estado: 401 });
    expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
    expect(backend.cuantas("GET /a")).toBe(2);
  });

  it.each([
    ["POST", "/auth/login"],
    ["POST", "/auth/mfa/verificar"],
    ["POST", "/auth/mfa/enrolar"],
  ] as const)("%s %s no dispara refresh", async (metodo, ruta) => {
    const backend = instalarBackend({ [`${metodo} ${ruta}`]: [SIN_SESION], "POST /auth/refrescar": [{}] });
    await expect(solicitar(ruta, { metodo })).rejects.toMatchObject({ estado: 401 });
    expect(backend.cuantas("POST /auth/refrescar")).toBe(0);
  });
});

describe("solicitar: cabeceras extra", () => {
  it("las manda junto al tipo de contenido y las conserva al reintentar tras renovar la sesión", async () => {
    // Lo que escribe solo se repite si se sabe de quién es la pestaña.
    recordarPersona("u-1");
    const envios: Array<Headers> = [];
    const original = globalThis.fetch;
    let intento = 0;
    globalThis.fetch = (async (entrada: RequestInfo | URL, init?: RequestInit) => {
      if (String(entrada).endsWith("/auth/refrescar")) return new Response("{}", { status: 200 });
      if (String(entrada).endsWith("/auth/sesion")) return new Response('{"user_id":"u-1"}', { status: 200 });
      envios.push(new Headers(init?.headers));
      intento += 1;
      return intento === 1 ? new Response("{}", { status: 401 }) : new Response('{"ok":true}', { status: 200 });
    }) as typeof fetch;
    try {
      await solicitar("/a", { metodo: "POST", cuerpo: { x: 1 }, cabeceras: { "Idempotency-Key": "k-1" } });
    } finally {
      globalThis.fetch = original;
      reiniciarEstadoDeRefresh();
    }
    expect(envios).toHaveLength(2);
    for (const h of envios) {
      expect(h.get("Idempotency-Key")).toBe("k-1");
      expect(h.get("Content-Type")).toBe("application/json");
    }
  });
});

it("con el token vencido, la lista de invitaciones renueva la sesión y se vuelve a pedir", async () => {
  const backend = instalarBackend({
    "GET /auth/invitaciones": [SIN_SESION, OK],
    "POST /auth/refrescar": [{}],
  });
  await expect(solicitar("/auth/invitaciones")).resolves.toEqual({ dato: 1 });
  expect(backend.cuantas("POST /auth/refrescar")).toBe(1);
  expect(backend.cuantas("GET /auth/invitaciones")).toBe(2);
});
