import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { Logo } from "./Logo";
import { Pestana } from "./Pestana";

const hoja = document.createElement("style");
hoja.textContent = readFileSync(join(import.meta.dirname, "componentes.css"), "utf8");
beforeAll(() => document.head.append(hoja));
afterAll(() => hoja.remove());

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
    expect(getComputedStyle(asterisco).color).toBe("var(--ui-acento)");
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
    expect(getComputedStyle(agenda).getPropertyValue("background")).toBe("var(--tinta)");
    expect(getComputedStyle(agenda).color).toBe("var(--blanco)");
    expect(getComputedStyle(hoy).color).toBe("var(--ui-acento)");
    for (const pestana of [hoy, agenda]) expect(getComputedStyle(pestana).minHeight).toBe("2.75rem");
    await userEvent.tab();
    expect(hoy).toHaveFocus();
  });
});
