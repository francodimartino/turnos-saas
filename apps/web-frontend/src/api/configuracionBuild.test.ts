// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import configuracion from "../../vite.config";

const CLAVE_REAL = "0x4AAAAAAABkMYinukE8nzYS";

/** Evalúa la configuración de Vite como lo hace `vite build` (modo `production`) o `vite` (modo `development`). */
function configurar(modo: string) {
  const fn = configuracion as (entorno: { mode: string; command: "build" | "serve" }) => unknown;
  return fn({ mode: modo, command: modo === "production" ? "build" : "serve" });
}

function entorno(clave: string, vercel = "") {
  vi.stubEnv("VITE_API_URL", "https://reservas-api.agendemos.ar");
  vi.stubEnv("VITE_TURNSTILE_SITE_KEY", clave);
  vi.stubEnv("VERCEL", vercel);
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("build de producción", () => {
  it("falla con un mensaje claro si falta VITE_TURNSTILE_SITE_KEY", () => {
    entorno("");
    expect(() => configurar("production")).toThrow(/Falta VITE_TURNSTILE_SITE_KEY/);
  });

  it("falla si la clave son solo espacios", () => {
    entorno("   ");
    expect(() => configurar("production")).toThrow(/Falta VITE_TURNSTILE_SITE_KEY/);
  });

  it("falla si la clave tiene espacios en el medio", () => {
    entorno("0x4AAAA 0x4BBBB");
    expect(() => configurar("production")).toThrow(/espacios/);
  });

  it("compila con una clave cargada", () => {
    entorno(CLAVE_REAL);
    expect(() => configurar("production")).not.toThrow();
  });

  it("compila con la clave de prueba de Cloudflare fuera de Vercel (CI y verificación local)", () => {
    entorno("1x00000000000000000000AA");
    expect(() => configurar("production")).not.toThrow();
  });

  it("en Vercel rechaza una clave de prueba: nunca se publica una que siempre pasa", () => {
    entorno("1x00000000000000000000AA", "1");
    expect(() => configurar("production")).toThrow(/de prueba/);
  });

  it("en Vercel compila con una clave real", () => {
    entorno(CLAVE_REAL, "1");
    expect(() => configurar("production")).not.toThrow();
  });
});

describe("desarrollo y tests", () => {
  it.each(["development", "test"])("el modo %s no exige la clave", (modo) => {
    entorno("");
    expect(() => configurar(modo)).not.toThrow();
  });

  it("el modo desarrollo tampoco exige la clave en Vercel", () => {
    entorno("", "1");
    expect(() => configurar("development")).not.toThrow();
  });
});
