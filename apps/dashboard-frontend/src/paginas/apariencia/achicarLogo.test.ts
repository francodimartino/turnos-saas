import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { achicarLogo } from "./achicarLogo";

const MB = 1024 * 1024;
const FIRMAS = {
  "image/png": [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0],
  "image/jpeg": [0xff, 0xd8, 0xff, 0xe0, 0, 0, 0, 0, 0, 0, 0, 0],
  "image/webp": [0x52, 0x49, 0x46, 0x46, 0, 0, 0, 0, 0x57, 0x45, 0x42, 0x50],
} as const;
type Tipo = keyof typeof FIRMAS;

const archivo = (tipo: Tipo, declarado: string = tipo) => new File([new Uint8Array(FIRMAS[tipo])], "logo", { type: declarado });

interface Pedido {
  ancho: number;
  alto: number;
  tipo: string;
  calidad: number | undefined;
}

/** jsdom no decodifica ni dibuja: se reemplazan el decodificador y el lienzo del navegador. */
function navegador(ancho: number, alto: number, salida: (p: Pedido) => Blob | null = (p) => new Blob(["x"], { type: p.tipo })) {
  const close = vi.fn();
  const decodificar = vi.fn(async () => ({ width: ancho, height: alto, close }));
  vi.stubGlobal("createImageBitmap", decodificar);
  const dibujar = vi.fn();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage: dibujar } as never);
  const pedidos: Pedido[] = [];
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (this: HTMLCanvasElement, listo, tipo, calidad) {
    const pedido = { ancho: this.width, alto: this.height, tipo: tipo ?? "image/png", calidad: calidad as number | undefined };
    pedidos.push(pedido);
    listo(salida(pedido));
  });
  return { close, decodificar, dibujar, pedidos };
}

beforeEach(() => vi.restoreAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe("achicarLogo", () => {
  it.each([
    [2048, 2048],
    [2048, 10],
    [8, 8],
  ])("lo que mide %i x %i ya entra: se sube el mismo archivo", async (ancho, alto) => {
    const n = navegador(ancho, alto);
    const original = archivo("image/png");
    expect(await achicarLogo(original)).toBe(original);
    expect(n.pedidos).toEqual([]);
    expect(n.close).toHaveBeenCalled();
  });

  it.each([
    [4096, 4096, 2048, 2048],
    [4096, 1000, 2048, 500],
    [1500, 3000, 1024, 2048],
    [2049, 1, 2048, 1],
  ])("lleva %i x %i a %i x %i", async (ancho, alto, nuevoAncho, nuevoAlto) => {
    const n = navegador(ancho, alto);
    await achicarLogo(archivo("image/png"));
    expect(n.pedidos).toMatchObject([{ ancho: nuevoAncho, alto: nuevoAlto }]);
    expect(n.dibujar).toHaveBeenCalledWith(expect.anything(), 0, 0, nuevoAncho, nuevoAlto);
    expect(n.close).toHaveBeenCalled();
  });

  it("decodifica aplicando la orientación de la foto y sin convertir los colores, como el servidor", async () => {
    const n = navegador(4096, 4096);
    const original = archivo("image/jpeg");
    await achicarLogo(original);
    expect(n.decodificar).toHaveBeenCalledWith(original, { imageOrientation: "from-image", colorSpaceConversion: "none" });
  });

  it.each(["image/png", "image/jpeg", "image/webp"] as const)("mantiene el formato %s", async (tipo) => {
    navegador(4096, 4096);
    expect((await achicarLogo(archivo(tipo))).type).toBe(tipo);
  });

  it("decide el formato por los bytes: un PNG que dice ser JPG no pierde la transparencia", async () => {
    navegador(4096, 4096);
    expect((await achicarLogo(archivo("image/png", "image/jpeg"))).type).toBe("image/png");
  });

  it("si el navegador no escribe WebP, acepta el PNG que devuelve", async () => {
    navegador(4096, 4096, () => new Blob(["x"], { type: "image/png" }));
    expect((await achicarLogo(archivo("image/webp"))).type).toBe("image/png");
  });

  it("lo de más de 4096 px no se achica: lo rechaza el servidor, como siempre", async () => {
    const n = navegador(4097, 10);
    const original = archivo("image/png");
    expect(await achicarLogo(original)).toBe(original);
    expect(n.pedidos).toEqual([]);
  });

  it("si el navegador no puede abrirla, la manda como está y decide el servidor", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn().mockRejectedValue(new Error("no decodifica")));
    const original = archivo("image/png");
    expect(await achicarLogo(original)).toBe(original);
  });

  it("en un JPG que no entra en 1 MB baja primero la calidad", async () => {
    const n = navegador(4096, 4096, (p) => new Blob([new Uint8Array((p.calidad ?? 1) > 0.9 ? MB + 1 : MB)], { type: p.tipo }));
    expect((await achicarLogo(archivo("image/jpeg"))).size).toBe(MB);
    expect(n.pedidos.map((p) => p.ancho)).toEqual([2048, 2048]);
    expect(n.pedidos[1]?.calidad).toBeLessThan(n.pedidos[0]?.calidad ?? 0);
  });

  it("en un PNG que no entra en 1 MB baja las dimensiones", async () => {
    const n = navegador(4096, 2048, (p) => new Blob([new Uint8Array(p.ancho > 1600 ? MB + 1 : 10)], { type: p.tipo }));
    await achicarLogo(archivo("image/png"));
    expect(n.pedidos.map((p) => [p.ancho, p.alto])).toEqual([
      [2048, 1024],
      [1536, 768],
    ]);
  });

  it("falla si nunca entra en 1 MB", async () => {
    navegador(4096, 4096, (p) => new Blob([new Uint8Array(MB + 1)], { type: p.tipo }));
    await expect(achicarLogo(archivo("image/png"))).rejects.toThrow();
  });

  it("falla si el lienzo no devuelve la imagen", async () => {
    const n = navegador(4096, 4096, () => null);
    await expect(achicarLogo(archivo("image/png"))).rejects.toThrow();
    expect(n.close).toHaveBeenCalled();
  });

  it("falla si el navegador no da un lienzo", async () => {
    navegador(4096, 4096);
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    await expect(achicarLogo(archivo("image/png"))).rejects.toThrow();
  });
});
