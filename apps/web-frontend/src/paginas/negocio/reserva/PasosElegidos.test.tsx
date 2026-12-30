import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { negocioConEquipo } from "../../../test/falsoBackend";
import { PasosElegidos } from "./PasosElegidos";

const negocio = negocioConEquipo();
const servicio = negocio.servicios[0]!;
const ZONA = "America/Argentina/Buenos_Aires";

function mostrar(profesionales: string[], inicio = "2026-12-18T10:00:00-03:00") {
  render(<PasosElegidos negocio={negocio} servicio={servicio} horario={{ inicio, fin: inicio, profesionales }} zona={ZONA} />);
}

const paso = (nombre: string) => within(screen.getByRole("region", { name: nombre }));

describe("pasos ya elegidos", () => {
  it("muestra servicio, profesional y día y hora, sin botones para cambiarlos", () => {
    const profesional = negocio.profesionales[0]!;
    mostrar([profesional.id]);
    expect(paso("Servicio").getByText(new RegExp(servicio.nombre))).toBeInTheDocument();
    expect(paso("Profesional").getByText(profesional.nombre)).toBeInTheDocument();
    expect(paso("Día y hora").getByText(/18 de diciembre.*10:00/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("con varios profesionales libres en ese horario los nombra como disponibles", () => {
    const equipo = negocio.profesionales.slice(0, 2);
    mostrar(equipo.map((p) => p.id));
    expect(paso("Disponibles").getByText(equipo.map((p) => p.nombre).join(", "))).toBeInTheDocument();
  });

  it("con un instante que no se entiende no muestra el día y la hora", () => {
    mostrar([negocio.profesionales[0]!.id], "no-es-una-fecha");
    expect(screen.queryByRole("region", { name: "Día y hora" })).not.toBeInTheDocument();
  });
});
