import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { EMAIL_SEGURIDAD } from "./contacto";
import { DIAS_MINIMOS_DE_VIGENCIA, leerCampos, validarSecurityTxt } from "./test/securityTxt";

const RAIZ = join(import.meta.dirname, "..");
const SECURITY_TXT = readFileSync(join(RAIZ, "public", ".well-known", "security.txt"), "utf8");
const SECURITY_MD = readFileSync(join(RAIZ, "..", "..", "SECURITY.md"), "utf8");
const MS_POR_DIA = 24 * 60 * 60 * 1000;

const BUENO = [
  "Contact: mailto:seguridad@agendemos.ar",
  "Expires: 2030-01-01T00:00:00.000Z",
  "Preferred-Languages: es, en",
].join("\n");
const AHORA = new Date("2026-12-18T00:00:00Z");

describe("security.txt publicado", () => {
  it("cumple los campos obligatorios y vence a más de 60 días", () => {
    expect(validarSecurityTxt(SECURITY_TXT, new Date())).toEqual([]);
  });

  it("su contacto principal es la casilla de seguridad de la constante única", () => {
    expect(leerCampos(SECURITY_TXT).get("contact")?.[0]).toBe(`mailto:${EMAIL_SEGURIDAD}`);
  });

  it("no vence a más de un año (RFC 9116 lo desaconseja)", () => {
    const vence = new Date(leerCampos(SECURITY_TXT).get("expires")?.[0] ?? "");
    expect(vence.getTime() - Date.now()).toBeLessThanOrEqual(366 * MS_POR_DIA);
  });

  it("se sirve como text/plain y la CSP y los demás encabezados globales no cambian de lugar", () => {
    const vercel = JSON.parse(readFileSync(join(RAIZ, "vercel.json"), "utf8")) as {
      headers: { source: string; headers: { key: string; value: string }[] }[];
    };
    const regla = vercel.headers.find((h) => h.source === "/.well-known/security.txt");
    expect(regla?.headers).toEqual([{ key: "Content-Type", value: "text/plain; charset=utf-8" }]);
    expect(vercel.headers.find((h) => h.source === "/(.*)")?.headers.map((h) => h.key)).toContain(
      "Content-Security-Policy",
    );
  });
});

describe("SECURITY.md", () => {
  it("indica la casilla de la constante única como canal principal y el reporte de GitHub como alternativa", () => {
    expect(SECURITY_MD).toContain(EMAIL_SEGURIDAD);
    expect(SECURITY_MD).toMatch(/Report a vulnerability/);
    expect(SECURITY_MD).toMatch(/mientras el repositorio sea público/);
  });

  it("promete respuesta en 72 horas y no ofrece recompensa", () => {
    expect(SECURITY_MD).toMatch(/72 horas/);
    expect(SECURITY_MD).toMatch(/no ofrecemos recompensa/i);
  });
});

describe("validarSecurityTxt", () => {
  it("acepta un archivo correcto", () => {
    expect(validarSecurityTxt(BUENO, AHORA)).toEqual([]);
    expect(validarSecurityTxt(BUENO.replace("\n", "\r\n"), AHORA)).toEqual([]);
  });

  it("un texto vacío o solo con comentarios falla sin lanzar", () => {
    for (const texto of ["", "   \n\n", "# nada"]) {
      expect(validarSecurityTxt(texto, AHORA)).toEqual([
        "falta Contact",
        "falta Expires",
        "falta Preferred-Languages",
      ]);
    }
  });

  it("falla si Expires está a menos de 60 días y acepta el borde exacto", () => {
    const con = (d: Date) => BUENO.replace(/Expires: .*/, `Expires: ${d.toISOString()}`);
    const limite = AHORA.getTime() + DIAS_MINIMOS_DE_VIGENCIA * MS_POR_DIA;
    expect(validarSecurityTxt(con(new Date(limite)), AHORA)).toEqual([]);
    expect(validarSecurityTxt(con(new Date(limite - 1000)), AHORA)).toHaveLength(1);
    expect(validarSecurityTxt(con(new Date(AHORA.getTime() - MS_POR_DIA)), AHORA)).toHaveLength(1);
  });

  it("rechaza fechas inválidas o sin hora y campos duplicados", () => {
    for (const mala of ["mañana", "2030-01-01", "2030-13-45T00:00:00Z", ""]) {
      expect(validarSecurityTxt(BUENO.replace(/Expires: .*/, `Expires: ${mala}`), AHORA).length).toBeGreaterThan(0);
    }
    expect(validarSecurityTxt(`${BUENO}\nExpires: 2031-01-01T00:00:00Z`, AHORA)).toContain(
      "Expires debe aparecer una sola vez",
    );
    expect(validarSecurityTxt(`${BUENO}\nPreferred-Languages: es`, AHORA)).toContain(
      "Preferred-Languages debe aparecer una sola vez",
    );
    expect(validarSecurityTxt(`${BUENO}\nContact: mailto:seguridad@agendemos.ar`, AHORA)).toContain(
      "Contact duplicado",
    );
  });

  it("rechaza contactos y lenguajes mal formados", () => {
    expect(validarSecurityTxt(BUENO.replace("mailto:seguridad@agendemos.ar", "seguridad"), AHORA)).toHaveLength(1);
    expect(validarSecurityTxt(BUENO.replace("es, en", "español!"), AHORA)).toHaveLength(1);
    expect(validarSecurityTxt(BUENO.replace("Contact: mailto:seguridad@agendemos.ar", "Contact:"), AHORA)).toContain(
      "falta Contact",
    );
  });

  it("ignora mayúsculas en los nombres de campo y las líneas sin dos puntos", () => {
    expect(validarSecurityTxt(`${BUENO.toUpperCase().replace("MAILTO:SEGURIDAD@AGENDEMOS.AR", "mailto:a@b.ar")}\nbasura`, AHORA)).toEqual([]);
  });
});
