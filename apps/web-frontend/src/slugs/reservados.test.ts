import { describe, expect, it } from "vitest";
import { clasificarSlug, MAX_LARGO_SLUG, SLUGS_RESERVADOS } from "./reservados";

describe("slugs reservados", () => {
  it("incluye los nombres de la landing y los técnicos", () => {
    for (const nombre of ["privacidad", "precios", "contacto", "terminos", "admin", "app", "api", "login"]) {
      expect(SLUGS_RESERVADOS).toContain(nombre);
    }
  });

  it("reserva los nombres que suplantan a bancos, entidades públicas, billeteras y servicios de confianza", () => {
    const suplantables = [
      "banco-nacion",
      "bbva",
      "arca",
      "anses",
      "mi-argentina",
      "mercadopago",
      "uala",
      "soporte",
      "seguridad",
      "verificacion",
      "pagos",
      "login",
    ];
    for (const nombre of suplantables) expect(clasificarSlug(nombre)).toBe("reservado");
  });

  it("no repite nombres y todos tienen formato de slug", () => {
    expect(new Set(SLUGS_RESERVADOS).size).toBe(SLUGS_RESERVADOS.length);
    for (const nombre of SLUGS_RESERVADOS) expect(clasificarSlug(nombre)).not.toBe("invalido");
  });

  it("un reservado nunca es un negocio", () => {
    for (const nombre of SLUGS_RESERVADOS) expect(clasificarSlug(nombre)).toBe("reservado");
  });

  it("distingue un posible negocio de algo que no puede ser un slug", () => {
    expect(clasificarSlug("barberia-del-centro")).toBe("negocio");
    expect(clasificarSlug("estudio2")).toBe("negocio");
    for (const malo of ["Barberia", "con espacio", "-guion", "guion-", "dos--guiones", "a_b", "ñandú"]) {
      expect(clasificarSlug(malo)).toBe("invalido");
    }
  });

  it("el largo máximo es el del backend: 100 caracteres sí, 101 no", () => {
    expect(MAX_LARGO_SLUG).toBe(100);
    expect(clasificarSlug("a".repeat(100))).toBe("negocio");
    expect(clasificarSlug("a".repeat(101))).toBe("invalido");
  });

  it("un slug con acento codificado en la URL, con mayúsculas o con guiones mal puestos es inválido", () => {
    for (const malo of [decodeURIComponent("caf%C3%A9"), "Cafe", "a--b", "-a", "a-", "a b", "a/b", ""]) {
      expect(clasificarSlug(malo)).toBe("invalido");
    }
  });
});
