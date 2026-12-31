import { afterEach, describe, expect, it, vi } from "vitest";
import { abrirWhatsapp, esUrlHttps, irAUrlExterna } from "./navegacion";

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

  it("abrirWhatsapp abre wa.me en otra pestaña, sin referencia a esta, con el texto codificado", () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    abrirWhatsapp("+54 9 11 5550-0101", "Hola Juana & cía: #1 \ud800");
    expect(open).toHaveBeenCalledExactlyOnceWith(
      "https://wa.me/5491155500101?text=Hola%20Juana%20%26%20c%C3%ADa%3A%20%231%20%EF%BF%BD",
      "_blank",
      "noopener,noreferrer",
    );
  });

  it("abrirWhatsapp no cambia de destino aunque el teléfono traiga otra cosa, y sin dígitos no abre nada", () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    abrirWhatsapp("//evil.example/54", "x");
    expect(open.mock.calls[0]![0]).toBe("https://wa.me/54?text=x");
    expect(() => abrirWhatsapp("javascript:alert", "x")).toThrow();
    expect(open).toHaveBeenCalledTimes(1);
  });
});
