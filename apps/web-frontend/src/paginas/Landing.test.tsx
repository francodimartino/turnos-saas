import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { EMAIL_CONTACTO } from "../contacto";
import { Landing } from "./Landing";
import { escribirHoja, pixelesDeRaiz } from "../test/estilos";

const SRC = join(import.meta.dirname, "..");
// `landing.css` va al final: jsdom aplica el atajo `font: inherit` del botón por orden de carga y no por selector (el
// navegador lo resuelve por selector).
const hojas = ["estilos.css", "compartido/ui/tokens.css", "compartido/ui/base.css", "compartido/ui/componentes.css", "compartido/sitio.css", "paginas/landing.css"].map((ruta) => {
  const hoja = document.createElement("style");
  escribirHoja(hoja, readFileSync(join(SRC, ruta), "utf8"));
  return hoja;
});
beforeAll(() => document.head.append(...hojas));
afterAll(() => hojas.forEach((hoja) => hoja.remove()));

const mostrar = () =>
  render(
    <MemoryRouter>
      <Landing />
    </MemoryRouter>,
  );

describe("página de inicio", () => {
  it("tiene un solo h1, el texto de la propuesta y los encabezados en orden", () => {
    mostrar();
    expect(screen.getByRole("heading", { level: 1 })).toHaveAccessibleName("Turnos online para tu negocio.");
    expect(
      screen.getByText(
        "Tus clientes van a poder reservar, cambiar y cancelar solos, desde el celular. Vos te dedicás a atender. Estamos preparando el servicio: todavía no está abierto.",
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("heading").map((h) => h.tagName)).toEqual(["H1", "H2", "H3", "H3", "H3"]);
  });

  it("muestra los tres pasos como una lista numerada, cada uno como un talón", () => {
    mostrar();
    const pasos = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(pasos.map((p) => within(p).getByRole("heading").textContent)).toEqual(["Armás tu negocio", "Compartís tu link", "Tus clientes reservan"]);
    expect(pasos.map((p) => p.querySelector(".ui-talon-pie")!.textContent)).toEqual([
      "Servicios, profesionales y horarios.",
      "agendemos.ar/tu-negocio",
      "Sin crear cuenta ni contraseña.",
    ]);
  });

  it("el botón y el email escrito debajo abren un correo a la casilla de contacto", () => {
    mostrar();
    for (const nombre of ["Sumar mi negocio", EMAIL_CONTACTO]) {
      expect(screen.getByRole("link", { name: nombre })).toHaveAttribute("href", `mailto:${EMAIL_CONTACTO}`);
    }
  });

  it("el botón principal mide 64 px con letra de 19 px y los enlaces sueltos al menos 44 px", () => {
    mostrar();
    const raiz = getComputedStyle(document.documentElement);
    // La raíz del sitio no mide 16 px: los rem de las piezas compartidas se resuelven con la que declara `estilos.css`.
    const base = pixelesDeRaiz();
    expect(base).toBe(17);
    const px = (valor: string): number => {
      const variable = /^var\((--[\w-]+)\)$/.exec(valor);
      if (variable) return px(raiz.getPropertyValue(variable[1]!).trim());
      expect(valor).toMatch(/^[\d.]+(px|rem)$/);
      return parseFloat(valor) * (valor.endsWith("rem") ? base : 1);
    };
    const estilo = (nombre: string) => getComputedStyle(screen.getByRole("link", { name: nombre }));
    expect(px(estilo("Sumar mi negocio").minHeight)).toBe(64);
    expect(px(estilo("Sumar mi negocio").fontSize)).toBe(19);
    for (const nombre of [EMAIL_CONTACTO, "Agendemos", "Política de privacidad"]) expect(px(estilo(nombre).minHeight), nombre).toBeGreaterThanOrEqual(44);
  });

  it("se recorre con el teclado en orden: saltar, marca, botón, email y privacidad", async () => {
    mostrar();
    for (const nombre of ["Saltar al contenido", "Agendemos", "Sumar mi negocio", EMAIL_CONTACTO, "Política de privacidad"]) {
      await userEvent.tab();
      expect(screen.getByRole("link", { name: nombre })).toHaveFocus();
    }
  });
});
