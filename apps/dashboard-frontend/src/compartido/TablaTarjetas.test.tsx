import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EstadoDeCarga } from "./EstadoDeCarga";
import { TablaTarjetas } from "./TablaTarjetas";

describe("TablaTarjetas", () => {
  const filas = [{ clave: "s-1", celdas: ["Corte", "30 min", <button type="button">Editar Corte</button>] }];

  it("cada dato lleva el nombre de su columna; el título y las acciones no", () => {
    render(<TablaTarjetas columnas={["Nombre", "Duración", "Acciones"]} filas={filas} conAcciones />);
    const [titulo, duracion, acciones] = screen.getAllByRole("cell");
    expect(titulo).not.toHaveAttribute("data-columna");
    expect(duracion).toHaveAttribute("data-columna", "Duración");
    expect(acciones).not.toHaveAttribute("data-columna");
    expect(within(acciones!).getByRole("button", { name: "Editar Corte" })).toBeInTheDocument();
    expect(screen.getAllByRole("columnheader").map((c) => c.textContent)).toEqual(["Nombre", "Duración", "Acciones"]);
  });

  it("sin columna de acciones, la última celda también se rotula", () => {
    render(<TablaTarjetas columnas={["Servicio", "Modo"]} filas={[{ clave: 1, celdas: ["Corte", "Automática"] }]} />);
    expect(screen.getByRole("cell", { name: "Automática" })).toHaveAttribute("data-columna", "Modo");
  });
});

describe("EstadoDeCarga", () => {
  const pintar = (datos: string) => <p>{datos}</p>;

  it("muestra la carga, el error con reintento y los datos", () => {
    const reintentar = vi.fn();
    const { rerender } = render(
      <EstadoDeCarga carga={{ estado: "cargando" }} reintentar={reintentar}>
        {pintar}
      </EstadoDeCarga>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Cargando…");

    rerender(
      <EstadoDeCarga carga={{ estado: "error", mensaje: "Falló la carga" }} reintentar={reintentar}>
        {pintar}
      </EstadoDeCarga>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Falló la carga");
    screen.getByRole("button", { name: "Reintentar" }).click();
    expect(reintentar).toHaveBeenCalledOnce();

    rerender(
      <EstadoDeCarga carga={{ estado: "lista", datos: "Listo" }} reintentar={reintentar}>
        {pintar}
      </EstadoDeCarga>,
    );
    expect(screen.getByText("Listo")).toBeInTheDocument();
  });
});

describe("estilos de las pantallas de gestión", () => {
  it("no escribe colores ni sombras a mano: salen de los tokens", () => {
    const css = readFileSync(join(import.meta.dirname, "panelDeGestion.css"), "utf8");
    expect(css).not.toMatch(/#[0-9a-f]{3,8}\b|\b(rgb|rgba|hsl|hsla)\(/i);
    for (const sombra of css.match(/box-shadow:[^;]+/g) ?? []) expect(sombra).toMatch(/var\(--ui-sombra|none/);
  });
});
