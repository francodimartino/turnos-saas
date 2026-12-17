import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Reglas de ARCHITECTURE.md §3.1.5 y §6.1 que no deben romperse sin que falle algo. */

const RAIZ = join(import.meta.dirname, "..");

function archivos(dir: string): string[] {
  return readdirSync(dir).flatMap((nombre) => {
    const ruta = join(dir, nombre);
    return statSync(ruta).isDirectory() ? archivos(ruta) : [ruta];
  });
}

const fuentes = archivos(join(RAIZ, "src")).filter(
  (f) => /\.(ts|tsx)$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.includes(`${join("src", "test")}`),
);

describe("restricciones de seguridad del frontend", () => {
  it("no importa ningún paquete de Supabase ni lo declara como dependencia", () => {
    const paquete = JSON.parse(readFileSync(join(RAIZ, "package.json"), "utf8")) as {
      dependencies?: Record<string, string>;
      devDependencies?: Record<string, string>;
    };
    const declaradas = Object.keys({ ...paquete.dependencies, ...paquete.devDependencies });
    expect(declaradas.filter((d) => d.includes("supabase"))).toEqual([]);
    for (const f of fuentes) {
      expect(readFileSync(f, "utf8"), f).not.toMatch(/from\s+["']@?supabase|require\(["']@?supabase/);
    }
  });

  it("no usa localStorage ni sessionStorage", () => {
    for (const f of fuentes) {
      expect(readFileSync(f, "utf8"), f).not.toMatch(/localStorage|sessionStorage/);
    }
  });

  it("las únicas variables VITE_ son el origen del backend y el DSN público de Sentry", () => {
    for (const f of [...fuentes, join(RAIZ, ".env.example")]) {
      const usadas = readFileSync(f, "utf8").match(/VITE_[A-Z0-9_]+/g) ?? [];
      for (const v of usadas) expect(["VITE_API_URL", "VITE_SENTRY_DSN"], `${v} en ${f}`).toContain(v);
    }
  });

  it("la CSP es exactamente la esperada: el propio origen, el backend de la web, el logo en Supabase Storage y el envío de errores a Sentry", () => {
    const vercel = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { headers: { key: string; value: string }[] }[];
    };
    const csp = vercel.headers
      .flatMap((h) => h.headers)
      .find((h) => h.key === "Content-Security-Policy")?.value;
    expect(csp).toBe(
      "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https://tpbvxikgynwqvwsrjuyx.supabase.co; font-src 'self'; " +
        "connect-src 'self' https://reservas-api.agendemos.ar https://*.ingest.us.sentry.io; " +
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    );
    expect(csp).not.toMatch(/unsafe-/);
  });

  it("img-src admite un único host externo y exacto (el bucket público de logos), sin comodines ni https: abierto", () => {
    const vercel = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { headers: { key: string; value: string }[] }[];
    };
    const csp = vercel.headers.flatMap((h) => h.headers).find((h) => h.key === "Content-Security-Policy")?.value ?? "";
    const imagenes = csp
      .split(";")
      .map((d) => d.trim().split(/\s+/))
      .find(([nombre]) => nombre === "img-src")!
      .slice(1);
    expect(imagenes.filter((v) => v.startsWith("'") || v.endsWith(":"))).toEqual(["'self'", "data:"]);
    const externos = imagenes.filter((v) => !v.startsWith("'") && !v.endsWith(":"));
    expect(externos).toHaveLength(1);
    expect(externos[0]).toMatch(/^https:\/\/[a-z0-9]{20}\.supabase\.co$/);
  });
});
