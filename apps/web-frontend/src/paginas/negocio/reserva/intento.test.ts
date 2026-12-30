import { afterEach, describe, expect, it, vi } from "vitest";
import { AlmacenDeIntento, claveNueva, huellaDelPedido, intentoPara } from "./intento";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

const PEDIDO = {
  servicioId: "s1",
  inicio: "2026-12-18T10:00:00-03:00",
  profesional: "p1",
  nombre: "Ana Pérez",
  telefono: "+5491155500101",
  aceptaPolitica: true,
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("claveNueva", () => {
  it("es un UUID v4 y no se repite", () => {
    const claves = new Set(Array.from({ length: 50 }, claveNueva));
    expect(claves.size).toBe(50);
    for (const c of claves) expect(c).toMatch(UUID);
  });

  it("sin randomUUID (página sin contexto seguro) arma un UUID v4 con getRandomValues", () => {
    const real = globalThis.crypto;
    vi.stubGlobal("crypto", { getRandomValues: (b: Uint8Array) => real.getRandomValues(b) });
    const c = claveNueva();
    expect(c).toMatch(UUID);
    expect(claveNueva()).not.toBe(c);
  });
});

describe("huellaDelPedido", () => {
  it("es igual para el mismo pedido", () => {
    expect(huellaDelPedido(PEDIDO)).toBe(huellaDelPedido({ ...PEDIDO, profesional: "p1" }));
  });

  it.each([
    ["el servicio", { servicioId: "s2" }],
    ["el horario", { inicio: "2026-12-18T11:00:00-03:00" }],
    ["el profesional", { profesional: "p2" }],
    ["pasar a cualquiera", { profesional: null }],
    ["el nombre", { nombre: "Ana Paz" }],
    ["el teléfono", { telefono: "+5491155500102" }],
    ["la aceptación", { aceptaPolitica: false }],
  ])("cambia si cambia %s", (_cual, cambio) => {
    expect(huellaDelPedido({ ...PEDIDO, ...cambio })).not.toBe(huellaDelPedido(PEDIDO));
  });

  it("no confunde campos pegados (nombre vacío vs teléfono con ese texto)", () => {
    const a = huellaDelPedido({ ...PEDIDO, nombre: "ab", telefono: "c" });
    const b = huellaDelPedido({ ...PEDIDO, nombre: "a", telefono: "bc" });
    expect(a).not.toBe(b);
  });
});

describe("intentoPara", () => {
  it("sin intento previo crea uno con clave nueva", () => {
    const i = intentoPara(null, "h");
    expect(i.huella).toBe("h");
    expect(i.clave).toMatch(UUID);
  });

  it("con el mismo pedido reutiliza la clave", () => {
    const previo = { huella: "h", clave: claveNueva() };
    expect(intentoPara(previo, "h")).toBe(previo);
  });

  it("con otro pedido genera otra clave", () => {
    const previo = { huella: "h", clave: claveNueva() };
    const nuevo = intentoPara(previo, "otra");
    expect(nuevo.clave).not.toBe(previo.clave);
    expect(nuevo.huella).toBe("otra");
  });
});

describe("AlmacenDeIntento", () => {
  it("repite la clave mientras el pedido es el mismo y la cambia al cambiar", () => {
    const almacen = new AlmacenDeIntento();
    const a = almacen.para("h");
    expect(almacen.para("h")).toBe(a);
    expect(almacen.para("otro")).not.toBe(a);
  });

  it("olvidar hace que el próximo pedido igual lleve otra clave", () => {
    const almacen = new AlmacenDeIntento();
    const a = almacen.para("h");
    almacen.olvidar();
    expect(almacen.para("h")).not.toBe(a);
  });
});
