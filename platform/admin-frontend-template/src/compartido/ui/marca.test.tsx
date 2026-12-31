import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { Logo } from "./Logo";
import { Pestana } from "./Pestana";
import { calculado, escribirHoja, fondo } from "../../test/estilos";

const hoja = document.createElement("style");
escribirHoja(hoja, ["tokens.css", "componentes.css"].map((nombre) => readFileSync(join(import.meta.dirname, nombre), "utf8")).join("\n"));
beforeAll(() => document.head.append(hoja));
afterAll(() => hoja.remove());

// Colores de `tokens.css`.
const VIOLETA = "rgb(58, 31, 196)";
const TINTA = "rgb(27, 18, 53)";
const BLANCO = "rgb(255, 255, 255)";

describe("Logo", () => {
  it("se lee como Agendemos y el asterisco va en violeta", () => {
    render(
      <a href="/">
        <Logo />
      </a>,
    );
    const enlace = screen.getByRole("link", { name: "Agendemos" });
    expect(enlace).toHaveTextContent("agendemos\u2733");
    const asterisco = enlace.querySelector(".ui-logo-asterisco")!;
    expect(asterisco.closest("[aria-hidden]")).toHaveAttribute("aria-hidden", "true");
    // `--ui-acento` es el violeta (o el color del negocio, con contraste suficiente para leerse).
    expect(calculado(asterisco, "color")).toBe(VIOLETA);
  });
});

describe("Pestana", () => {
  it("marca la pantalla actual, mide 44 px y se recorre con el teclado", async () => {
    render(
      <MemoryRouter initialEntries={["/turnos"]}>
        <Pestana s={{ ruta: "/", etiqueta: "Hoy" }} />
        <Pestana s={{ ruta: "/turnos", etiqueta: "Agenda" }} />
      </MemoryRouter>,
    );
    const hoy = screen.getByRole("link", { name: "Hoy" });
    const agenda = screen.getByRole("link", { name: "Agenda" });
    expect(agenda).toHaveAttribute("aria-current", "page");
    expect(hoy).not.toHaveAttribute("aria-current");
    expect(fondo(agenda)).toBe(TINTA);
    expect(calculado(agenda, "color")).toBe(BLANCO);
    expect(calculado(hoy, "color")).toBe(VIOLETA);
    for (const pestana of [hoy, agenda]) expect(calculado(pestana, "min-height")).toBe("44px");
    await userEvent.tab();
    expect(hoy).toHaveFocus();
  });
});
