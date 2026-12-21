import { afterEach, describe, expect, it, vi } from "vitest";
import { esUrlHttps, irAUrlExterna } from "./navegacion";

describe("navegacion", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("esUrlHttps acepta solo https", () => {
    expect(esUrlHttps("https://accounts.google.com/o/oauth2")).toBe(true);
    for (const url of ["http://x.com", "javascript:alert(1)", "data:text/html,x", "//x.com", "no es una url", ""]) {
      expect(esUrlHttps(url), url).toBe(false);
    }
  });

  it("irAUrlExterna navega a una URL https", () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { assign });
    irAUrlExterna("https://accounts.google.com/o/oauth2");
    expect(assign).toHaveBeenCalledWith("https://accounts.google.com/o/oauth2");
  });

  it("irAUrlExterna rechaza lo que no sea https y no navega", () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { assign });
    for (const url of ["http://x.com", "javascript:alert(1)", "data:text/html,x", "relativa/ruta", ""]) {
      expect(() => irAUrlExterna(url), url).toThrow();
    }
    expect(assign).not.toHaveBeenCalled();
  });
});
