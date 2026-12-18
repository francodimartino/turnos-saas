import { describe, expect, it } from "vitest";
import { instalarBackend, retenida } from "./falsoBackend";

describe("retenida", () => {
  it("soltar espera a que el pedido llegue y recién entonces lo responde", async () => {
    const r = retenida();
    const b = instalarBackend({ "GET /negocios/x": r.manejar });
    let soltada = false;
    const soltando = r.soltar({ cuerpo: { ok: 1 } }).then(() => (soltada = true));
    await Promise.resolve();
    expect(soltada).toBe(false);
    const pedido = fetch("https://reservas-api.test/negocios/x").then((x) => x.json());
    await soltando;
    expect(soltada).toBe(true);
    expect(await pedido).toEqual({ ok: 1 });
    expect(b.cuantas("GET /negocios/x")).toBe(1);
  });

  it("fallar espera a que el pedido llegue y recién entonces hace fallar el fetch", async () => {
    const r = retenida();
    instalarBackend({ "GET /negocios/x": r.manejar });
    let fallo: unknown = null;
    const fallando = r.fallar().then(() => "fallado");
    const pedido = fetch("https://reservas-api.test/negocios/x").catch((e: unknown) => (fallo = e));
    expect(await fallando).toBe("fallado");
    await pedido;
    expect(fallo).toBeInstanceOf(TypeError);
  });

  it("el pedido no se responde mientras no se suelta", async () => {
    const r = retenida();
    instalarBackend({ "GET /negocios/x": r.manejar });
    let respondido = false;
    const pedido = fetch("https://reservas-api.test/negocios/x").then(() => (respondido = true));
    await r.llego;
    await Promise.resolve();
    expect(respondido).toBe(false);
    await r.soltar();
    await pedido;
    expect(respondido).toBe(true);
  });
});
