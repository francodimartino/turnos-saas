import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { EMAIL_CONTACTO } from "../contacto";
import { Landing } from "./Landing";

const SRC = join(import.meta.dirname, "..");
const hojas = ["compartido/ui/tokens.css", "compartido/ui/base.css", "compartido/ui/componentes.css", "compartido/sitio.css", "paginas/landing.css"].map((ruta) => {
  const hoja = document.createElement("style");
  hoja.textContent = readFileSync(join(SRC, ruta), "utf8");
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

  it("muestra los tres pasos como una lista numerada, cada uno con su corte de talón", () => {
    mostrar();
    const pasos = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(pasos.map((p) => within(p).getByRole("heading").textContent)).toEqual(["Armás tu negocio", "Compartís tu link", "Tus clientes reservan"]);
    expect(pasos.map((p) => p.querySelector(".talon-troquel")!.textContent)).toEqual([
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

  it("el botón principal mide 64 px y los enlaces sueltos 44 px", () => {
    mostrar();
    const alto = (nombre: string) => getComputedStyle(screen.getByRole("link", { name: nombre })).minHeight;
    const raiz = getComputedStyle(document.documentElement);
    expect(alto("Sumar mi negocio")).toBe("var(--ui-alto-cliente)");
    expect(raiz.getPropertyValue("--ui-alto-cliente")).toBe("4rem");
    for (const nombre of [EMAIL_CONTACTO, "Agendemos", "Política de privacidad"]) expect(alto(nombre), nombre).toBe("var(--ui-alto)");
    expect(raiz.getPropertyValue("--ui-alto")).toBe("2.75rem");
  });

  it("se recorre con el teclado en orden: saltar, marca, botón, email y privacidad", async () => {
    mostrar();
    for (const nombre of ["Saltar al contenido", "Agendemos", "Sumar mi negocio", EMAIL_CONTACTO, "Política de privacidad"]) {
      await userEvent.tab();
      expect(screen.getByRole("link", { name: nombre })).toHaveFocus();
    }
  });
});
