import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend } from "../test/falsoBackend";
import { asignarPack, crearTurno } from "./turnos";
import { crearServicio, crearProfesional } from "./catalogo";
import { crearCliente } from "./clientes";
import { invitarStaff } from "./staff";
import { claveNueva, reiniciarClavesPendientes } from "./idempotencia";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const PACK = { end_customer_id: "c1", service_id: "s1", total_sessions: 5 };

beforeEach(() => {
  reiniciarClavesPendientes();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("claveNueva", () => {
  it("es un UUID v4, también sin randomUUID", () => {
    expect(claveNueva()).toMatch(UUID);
    const original = crypto.randomUUID;
    Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true });
    try {
      expect(claveNueva()).toMatch(UUID);
    } finally {
      Object.defineProperty(crypto, "randomUUID", { value: original, configurable: true });
    }
  });
});

describe("altas con Idempotency-Key", () => {
  it.each([
    ["servicio", "/servicios", () => crearServicio({ name: "Corte", duration_minutes: 30, price: 100, is_active: true })],
    ["profesional", "/profesionales", () => crearProfesional({ name: "Ana", is_active: true })],
    ["cliente", "/clientes", () => crearCliente({ phone: "+5491155500101", name: "Cli", extra_data: {} })],
    ["turno", "/turnos", () => crearTurno({ end_customer_id: "c", service_id: "s", professional_id: "p", start_at: "2030-01-01T10:00:00-03:00" })],
    ["pack", "/packs", () => asignarPack(PACK)],
    ["invitación", "/staff/invitaciones", () => invitarStaff("a@ejemplo.invalid", "Ana Pérez", ["view_bookings"])],
  ])("el alta de %s manda una clave UUID", async (_nombre, ruta, alta) => {
    const backend = instalarBackend({ [`POST ${ruta}`]: [{ status: 201, cuerpo: { id: "x" } }] });
    await alta();
    expect(backend.llamadas).toHaveLength(1);
    expect(backend.llamadas[0]?.claveIdempotencia).toMatch(UUID);
  });

  it("un doble clic (dos pedidos iguales a la vez) lleva la misma clave", async () => {
    const backend = instalarBackend({ "POST /packs": [{ status: 201, cuerpo: { id: "p1" } }] });
    await Promise.all([asignarPack(PACK), asignarPack(PACK)]);
    const [a, b] = backend.llamadas;
    expect(a?.claveIdempotencia).toBeDefined();
    expect(a?.claveIdempotencia).toBe(b?.claveIdempotencia);
  });

  it("un reintento tras un corte de red lleva la misma clave", async () => {
    const backend = instalarBackend({
      "POST /packs": [{ status: 503, cuerpo: { detail: { codigo: "resultado_incierto" } } }, { status: 201, cuerpo: { id: "p1" } }],
    });
    await expect(asignarPack(PACK)).rejects.toMatchObject({ estado: 503 });
    await asignarPack(PACK);
    expect(backend.llamadas[0]?.claveIdempotencia).toBe(backend.llamadas[1]?.claveIdempotencia);
  });

  it("un fetch rechazado de verdad (sin conexión, estado 0) también se reintenta con la misma clave", async () => {
    const backend = instalarBackend({ "POST /packs": [{ status: 201, cuerpo: { id: "p1" } }] });
    const conBackend = globalThis.fetch;
    const clavesIntentadas: (string | null)[] = [];
    let intento = 0;
    vi.stubGlobal("fetch", (entrada: RequestInfo | URL, init?: RequestInit) => {
      intento += 1;
      clavesIntentadas.push(new Headers(init?.headers).get("Idempotency-Key"));
      if (intento === 1) return Promise.reject(new TypeError("Failed to fetch"));
      return conBackend(entrada, init);
    });
    await expect(asignarPack(PACK)).rejects.toMatchObject({ estado: 0, codigo: "sin_conexion" });
    await asignarPack(PACK);
    expect(clavesIntentadas[0]).toMatch(UUID);
    expect(clavesIntentadas[1]).toBe(clavesIntentadas[0]);
    expect(backend.llamadas[0]?.claveIdempotencia).toBe(clavesIntentadas[0]);
  });

  it("un pedido todavía en curso (409 pedido_en_curso) se reintenta con la misma clave", async () => {
    const backend = instalarBackend({
      "POST /packs": [{ status: 409, cuerpo: { detail: { codigo: "pedido_en_curso" } } }, { status: 201, cuerpo: { id: "p1" } }],
    });
    await expect(asignarPack(PACK)).rejects.toMatchObject({ codigo: "pedido_en_curso" });
    await asignarPack(PACK);
    expect(backend.llamadas[0]?.claveIdempotencia).toBe(backend.llamadas[1]?.claveIdempotencia);
  });

  it("tras un alta lograda, el siguiente pedido igual es otro alta con otra clave", async () => {
    const backend = instalarBackend({ "POST /packs": [{ status: 201, cuerpo: { id: "p1" } }] });
    await asignarPack(PACK);
    await asignarPack(PACK);
    expect(backend.llamadas[0]?.claveIdempotencia).not.toBe(backend.llamadas[1]?.claveIdempotencia);
  });

  it("tras un rechazo por el contenido (422), el pedido corregido o repetido lleva otra clave", async () => {
    const backend = instalarBackend({
      "POST /packs": [{ status: 422, cuerpo: { detail: { codigo: "datos_invalidos" } } }, { status: 201, cuerpo: { id: "p1" } }],
    });
    await expect(asignarPack(PACK)).rejects.toMatchObject({ estado: 422 });
    await asignarPack(PACK);
    expect(backend.llamadas[0]?.claveIdempotencia).not.toBe(backend.llamadas[1]?.claveIdempotencia);
  });

  it("un pedido con otro contenido lleva otra clave", async () => {
    const backend = instalarBackend({ "POST /packs": [{ status: 201, cuerpo: { id: "p1" } }] });
    await Promise.all([asignarPack(PACK), asignarPack({ ...PACK, total_sessions: 6 })]);
    expect(backend.llamadas[0]?.claveIdempotencia).not.toBe(backend.llamadas[1]?.claveIdempotencia);
  });
});

describe("un reintento que no llega a resolverse conserva la clave", () => {
  const sinRespuesta = (status: number, codigo: string) => ({ status, cuerpo: { detail: { codigo } } });

  it.each([
    [429, "demasiados_pedidos"],
    [403, "sin_permiso"],
  ])("tras un alta dudosa, un %i no la descarta: el intento siguiente no puede duplicarla", async (status, codigo) => {
    const backend = instalarBackend({
      "POST /packs": [sinRespuesta(503, "resultado_incierto"), sinRespuesta(status, codigo), { status: 201, cuerpo: { id: "p1" } }],
    });
    await expect(asignarPack(PACK)).rejects.toMatchObject({ estado: 503 });
    await expect(asignarPack(PACK)).rejects.toMatchObject({ estado: status });
    await asignarPack(PACK);
    const claves = backend.llamadas.map((l) => l.claveIdempotencia);
    expect(claves).toHaveLength(3);
    expect(new Set(claves).size).toBe(1);
  });

  it("un rechazo por el contenido después de la duda sí la descarta", async () => {
    const backend = instalarBackend({
      "POST /packs": [
        sinRespuesta(503, "resultado_incierto"),
        sinRespuesta(429, "demasiados_pedidos"),
        sinRespuesta(422, "datos_invalidos"),
        { status: 201, cuerpo: { id: "p1" } },
      ],
    });
    for (const estado of [503, 429, 422]) await expect(asignarPack(PACK)).rejects.toMatchObject({ estado });
    await asignarPack(PACK);
    expect(backend.llamadas[3]?.claveIdempotencia).not.toBe(backend.llamadas[0]?.claveIdempotencia);
  });
});
