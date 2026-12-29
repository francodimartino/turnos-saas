import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PastillaEstadoTenant } from "./compartido/EstadoTenant";
import { Tabla } from "./compartido/Tabla";
import { tonoDeTurno } from "./paginas/impersonacion/Impersonacion";
import { tonoDeLimpieza } from "./paginas/Notificaciones";

describe("estado del negocio", () => {
  it.each([
    ["active", "Activo", "exito"],
    ["suspended", "Suspendido", "alerta"],
    ["inactive", "De baja", "error"],
    ["purging", "Purgando", "alerta"],
    ["purged", "Purgado", "neutro"],
    ["otro", "otro", "neutro"],
  ])("%s se muestra como %s", (estado, texto, tono) => {
    render(<PastillaEstadoTenant estado={estado} />);
    expect(screen.getByText(texto)).toHaveClass("ui-pastilla", `ui-pastilla-${tono}`);
  });
});

describe("tonos de turnos y limpiezas", () => {
  it("cada estado de turno tiene su tono y lo desconocido queda neutro", () => {
    expect(["pending", "confirmed", "cancelled", "completed", "otro"].map(tonoDeTurno)).toEqual([
      "alerta",
      "exito",
      "error",
      "neutro",
      "neutro",
    ]);
  });

  it("cada resultado de limpieza tiene su tono y lo desconocido queda neutro", () => {
    const acciones = ["failed", "retry_failed", "resolved", "discarded", "otra"].map((a) => `calendar_scrub_${a}`);
    expect(acciones.map(tonoDeLimpieza)).toEqual(["alerta", "error", "exito", "neutro", "neutro"]);
  });
});

describe("Tabla", () => {
  it("cada celda lleva el nombre de su columna para la vista en tarjetas", () => {
    render(<Tabla columnas={["Nombre", "Activo"]} filas={[{ id: "1", celdas: ["Ana", "Sí"] }]} />);
    expect(screen.getAllByRole("columnheader").map((c) => c.textContent)).toEqual(["Nombre", "Activo"]);
    expect(screen.getAllByRole("cell").map((c) => c.getAttribute("data-columna"))).toEqual(["Nombre", "Activo"]);
    expect(screen.getByRole("cell", { name: "Ana" })).toBeInTheDocument();
  });
});
