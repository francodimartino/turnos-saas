import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it, vi } from "vitest";
import { recordarInvitacion } from "./auth/invitacionPendiente";

/** Reglas de ARCHITECTURE.md §3.1.5 que no deben romperse sin que falle algo: el navegador no habla con Supabase. */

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

  it("no usa localStorage ni sessionStorage para la sesión", () => {
    // Ninguna excepción guarda credenciales: el negocio de la pestaña, la invitación que falta aceptar, la vista de la
    // agenda y la marca al azar del aviso entre pestañas. Cada una puede usar solo su almacenamiento, y solo en su archivo.
    const permitidos: Record<string, RegExp> = {
      [join("src", "api", "negocioActivo.ts")]: /localStorage/,
      [join("src", "api", "avisoDeSesion.ts")]: /sessionStorage/,
      [join("src", "auth", "invitacionPendiente.ts")]: /sessionStorage/,
      [join("src", "paginas", "turnos", "preferenciasLocales.ts")]: /sessionStorage/,
    };
    for (const f of fuentes) {
      const excepcion = Object.entries(permitidos).find(([ruta]) => f.endsWith(ruta));
      const prohibido = excepcion ? excepcion[1] : /localStorage|sessionStorage/;
      expect(readFileSync(f, "utf8").replace(/\/\*[\s\S]*?\*\//g, ""), f).not.toMatch(prohibido);
    }
  });

  it("las preferencias locales solo guardan la vista de la agenda", () => {
    const codigo = readFileSync(join(RAIZ, "src", "paginas", "turnos", "preferenciasLocales.ts"), "utf8");
    expect(codigo.match(/localStorage\.setItem\([^)]*\)/g)).toEqual(["localStorage.setItem(CLAVE_VISTA, vista)"]);
  });

  it("localStorage solo lo usan el aviso entre pestañas, la invitación pendiente y las preferencias, y la invitación guarda su id por 2 horas", () => {
    const sinComentarios = (f: string) => readFileSync(f, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const usan = fuentes.filter((f) => /localStorage/.test(sinComentarios(f)));
    expect(usan.map((f) => relative(RAIZ, f).replaceAll("\\", "/")).sort()).toEqual([
      "src/api/avisoDeSesion.ts",
      "src/auth/invitacionPendiente.ts",
      "src/paginas/turnos/preferenciasLocales.ts",
    ]);

    vi.spyOn(Date, "now").mockReturnValue(1_000_000);
    const id = "cccccccc-0000-4000-8000-000000000003";
    recordarInvitacion(id);
    expect(Object.entries({ ...window.localStorage })).toEqual([
      ["invitacion-pendiente", JSON.stringify({ id, vence: 1_000_000 + 2 * 60 * 60 * 1000 })],
    ]);
  });

  it("las únicas variables VITE_ son la URL del API, el DSN público de Sentry y la site key pública de Turnstile", () => {
    const permitidas = new Set(["VITE_API_URL", "VITE_SENTRY_DSN", "VITE_TURNSTILE_SITE_KEY"]);
    for (const f of [...fuentes, join(RAIZ, ".env.example")]) {
      const usadas = readFileSync(f, "utf8").match(/VITE_[A-Z0-9_]+/g) ?? [];
      for (const v of usadas) expect(permitidas.has(v), `${v} en ${f}`).toBe(true);
    }
  });

  it("la CSP es exactamente la esperada: el propio origen, su backend, Turnstile (solo script y frame) y el envío de errores a Sentry, sin unsafe-*", () => {
    const config = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { headers: { key: string; value: string }[] }[];
    };
    const csp = config.headers.flatMap((h) => h.headers).find((h) => h.key === "Content-Security-Policy")?.value;
    expect(csp).toBe(
      "default-src 'self'; script-src 'self' https://challenges.cloudflare.com; frame-src https://challenges.cloudflare.com; style-src 'self'; img-src 'self' data: blob: https://tpbvxikgynwqvwsrjuyx.supabase.co; font-src 'self'; " +
        "connect-src 'self' https://api.agendemos.ar https://*.ingest.us.sentry.io; " +
        "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    );
    expect(csp).not.toMatch(/unsafe-/);
    expect(csp).not.toMatch(/connect-src[^;]*\shttps:(\s|;|$)/);
  });

  it("fija HSTS por un año con subdominios, nosniff, no-referrer, X-Frame-Options y una CSP sin base ni objetos", () => {
    const vercel = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { headers: { key: string; value: string }[] }[];
    };
    const h = Object.fromEntries(vercel.headers.flatMap((x) => x.headers).map((x) => [x.key, x.value]));
    expect(h["Strict-Transport-Security"]).toBe("max-age=31536000; includeSubDomains");
    expect(h["X-Content-Type-Options"]).toBe("nosniff");
    expect(h["X-Frame-Options"]).toBe("DENY");
    expect(h["Referrer-Policy"]).toBe("no-referrer");
    const csp = h["Content-Security-Policy"] ?? "";
    expect(csp).toContain("base-uri 'none'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("frame-ancestors 'none'");
  });

  it("Turnstile solo está permitido en script-src y frame-src, sin aflojar el resto", () => {
    const config = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { headers: { key: string; value: string }[] }[];
    };
    const csp = config.headers.flatMap((h) => h.headers).find((h) => h.key === "Content-Security-Policy")?.value ?? "";
    const directivas = Object.fromEntries(
      csp.split(";").map((d) => {
        const [nombre = "", ...valores] = d.trim().split(/\s+/);
        return [nombre, valores];
      }),
    ) as Record<string, string[]>;
    const CF = "https://challenges.cloudflare.com";
    expect(directivas["script-src"]).toEqual(["'self'", CF]);
    expect(directivas["frame-src"]).toEqual([CF]);
    for (const nombre of ["default-src", "style-src", "img-src", "font-src", "connect-src"]) {
      expect(directivas[nombre], nombre).not.toContain(CF);
    }
    expect(directivas["frame-ancestors"]).toEqual(["'none'"]);
  });

  it("img-src admite un único host externo y exacto (el bucket público de logos), sin comodines ni https: abierto", () => {
    const config = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { headers: { key: string; value: string }[] }[];
    };
    const csp = config.headers.flatMap((h) => h.headers).find((h) => h.key === "Content-Security-Policy")?.value ?? "";
    const imagenes = csp
      .split(";")
      .map((d) => d.trim().split(/\s+/))
      .find(([nombre]) => nombre === "img-src")!
      .slice(1);
    expect(imagenes.filter((v) => v.startsWith("'") || v.endsWith(":"))).toEqual(["'self'", "data:", "blob:"]);
    const externos = imagenes.filter((v) => !v.startsWith("'") && !v.endsWith(":"));
    expect(externos).toHaveLength(1);
    expect(externos[0]).toMatch(/^https:\/\/[a-z0-9]{20}\.supabase\.co$/);
  });
});
