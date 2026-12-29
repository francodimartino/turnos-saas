import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { Boton } from "./Boton";
import { Campo } from "./Campo";
import { EstadoCargando, EstadoError, EstadoVacio } from "./Estados";
import { MenuDeAcciones } from "./MenuDeAcciones";
import { Chip, Pastilla } from "./Pastilla";
import { Select } from "./Select";
import { Tarjeta } from "./Tarjeta";

// jsdom no calcula el diseño, pero sí la cascada: con la hoja cargada se comprueba el alto táctil de cada control.
const hoja = document.createElement("style");
hoja.textContent = readFileSync(join(import.meta.dirname, "componentes.css"), "utf8");
beforeAll(() => document.head.append(hoja));
afterAll(() => hoja.remove());

const ALTO_TACTIL = "2.75rem"; // 44 px

function alto(elemento: Element): string {
  return getComputedStyle(elemento).minHeight;
}

describe("Boton", () => {
  it.each(["primario", "secundario", "peligro"] as const)("variante %s: nombre, foco y 44 px", async (variante) => {
    const alPulsar = vi.fn();
    render(
      <Boton variante={variante} onClick={alPulsar}>
        Guardar cambios
      </Boton>,
    );
    const boton = screen.getByRole("button", { name: "Guardar cambios" });
    expect(boton).toHaveClass(`ui-boton-${variante}`);
    expect(boton).toHaveAttribute("type", "button");
    expect(alto(boton)).toBe(ALTO_TACTIL);
    await userEvent.tab();
    expect(boton).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(alPulsar).toHaveBeenCalledOnce();
  });

  it("deshabilitado no se enfoca ni responde", async () => {
    const alPulsar = vi.fn();
    render(
      <Boton disabled onClick={alPulsar}>
        Guardar
      </Boton>,
    );
    const boton = screen.getByRole("button", { name: "Guardar" });
    expect(boton).toBeDisabled();
    await userEvent.tab();
    expect(boton).not.toHaveFocus();
    await userEvent.click(boton);
    expect(alPulsar).not.toHaveBeenCalled();
  });
});

describe("Campo y Select", () => {
  it("el campo se nombra con su etiqueta y describe la ayuda y el error", async () => {
    render(<Campo etiqueta="Email" ayuda="Te mandamos un código" error="Revisá el email" />);
    const campo = screen.getByRole("textbox", { name: "Email" });
    expect(campo).toHaveAccessibleDescription("Te mandamos un código Revisá el email");
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Revisá el email");
    expect(alto(campo)).toBe(ALTO_TACTIL);
    await userEvent.tab();
    expect(campo).toHaveFocus();
  });

  it("sin error no se marca como inválido y puede deshabilitarse", () => {
    render(<Campo etiqueta="Nombre" disabled />);
    const campo = screen.getByRole("textbox", { name: "Nombre" });
    expect(campo).not.toHaveAttribute("aria-invalid");
    expect(campo).toBeDisabled();
  });

  it("el select se nombra con su etiqueta, se enfoca, mide 44 px y puede deshabilitarse", async () => {
    const { rerender } = render(
      <Select etiqueta="Profesional">
        <option>Lucía</option>
      </Select>,
    );
    const select = screen.getByRole("combobox", { name: "Profesional" });
    expect(alto(select)).toBe(ALTO_TACTIL);
    await userEvent.tab();
    expect(select).toHaveFocus();
    rerender(
      <Select etiqueta="Profesional" disabled>
        <option>Lucía</option>
      </Select>,
    );
    expect(screen.getByRole("combobox", { name: "Profesional" })).toBeDisabled();
  });
});

describe("Tarjeta, Pastilla y Chip", () => {
  it("la tarjeta con título es una región con ese nombre", () => {
    render(<Tarjeta titulo="Para resolver">Nada pendiente</Tarjeta>);
    expect(screen.getByRole("region", { name: "Para resolver" })).toHaveTextContent("Nada pendiente");
  });

  it("la pastilla dice el estado con texto", () => {
    render(<Pastilla tono="urgente">Vence en 3 h</Pastilla>);
    expect(screen.getByText("Vence en 3 h")).toHaveClass("ui-pastilla-urgente");
  });

  it("el chip informa si está elegido, mide 44 px, se enfoca y puede deshabilitarse", async () => {
    const { rerender } = render(<Chip seleccionado>Lucía</Chip>);
    const chip = screen.getByRole("button", { name: "Lucía", pressed: true });
    expect(alto(chip)).toBe(ALTO_TACTIL);
    await userEvent.tab();
    expect(chip).toHaveFocus();
    rerender(
      <Chip seleccionado={false} disabled>
        Lucía
      </Chip>,
    );
    expect(screen.getByRole("button", { name: "Lucía", pressed: false })).toBeDisabled();
  });
});

describe("MenuDeAcciones", () => {
  function montar(mover = vi.fn(), cancelar = vi.fn()) {
    render(
      <>
        <MenuDeAcciones
          etiqueta="Más acciones de Camila"
          acciones={[
            { etiqueta: "Cancelar turno", alElegir: cancelar, destructiva: true },
            { etiqueta: "Mover", alElegir: mover },
            { etiqueta: "Ver ficha", alElegir: vi.fn(), deshabilitada: true },
          ]}
        />
        <p>Afuera</p>
      </>,
    );
    return screen.getByRole("button", { name: "Más acciones de Camila" });
  }

  it("se abre con el teclado, deja lo destructivo al final y separado, y Escape devuelve el foco", async () => {
    const disparador = montar();
    expect(disparador).toHaveAttribute("aria-expanded", "false");
    await userEvent.tab();
    await userEvent.keyboard("{Enter}");
    expect(disparador).toHaveAttribute("aria-expanded", "true");
    const items = screen.getAllByRole("menuitem");
    expect(items.map((i) => i.textContent)).toEqual(["Mover", "Ver ficha", "Cancelar turno"]);
    expect(screen.getByRole("separator")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Ver ficha" })).toBeDisabled();
    for (const elemento of [disparador, ...items]) expect(alto(elemento)).toBe(ALTO_TACTIL);
    expect(screen.getByRole("menuitem", { name: "Mover" })).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Cancelar turno" })).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Mover" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(disparador).toHaveFocus();
  });

  it("elegir una acción la ejecuta y cierra el menú", async () => {
    const mover = vi.fn();
    const disparador = montar(mover);
    await userEvent.click(disparador);
    await userEvent.click(screen.getByRole("menuitem", { name: "Mover" }));
    expect(mover).toHaveBeenCalledOnce();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("un clic afuera lo cierra", async () => {
    await userEvent.click(montar());
    await userEvent.click(screen.getByText("Afuera"));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });
});

describe("Estados", () => {
  it("vacío explica y ofrece la acción", () => {
    render(
      <EstadoVacio titulo="No tenés nada pendiente" accion={<Boton>Crear turno</Boton>}>
        Las reservas nuevas aparecen acá.
      </EstadoVacio>,
    );
    expect(screen.getByText("No tenés nada pendiente")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Crear turno" })).toBeInTheDocument();
  });

  it("cargando se anuncia", () => {
    render(<EstadoCargando />);
    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");
  });

  it("error se anuncia y permite reintentar", async () => {
    const reintentar = vi.fn();
    render(<EstadoError mensaje="No pudimos cargar los turnos." alReintentar={reintentar} />);
    expect(screen.getByRole("alert")).toHaveTextContent("No pudimos cargar los turnos.");
    const boton = screen.getByRole("button", { name: "Reintentar" });
    expect(alto(boton)).toBe(ALTO_TACTIL);
    await userEvent.tab();
    expect(boton).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(reintentar).toHaveBeenCalledOnce();
  });
});
