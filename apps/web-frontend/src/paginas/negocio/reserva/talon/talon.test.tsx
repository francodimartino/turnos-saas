import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Hoja } from "./Hoja";
import { Sello } from "./Sello";
import { Talon } from "./Talon";

describe("Talon y Sello", () => {
  it("muestra hora, fecha y detalle dentro de un artículo con nombre, y el sello se anuncia", () => {
    render(<Talon hora="10:00" fecha="viernes 18 de diciembre" detalle="Color con Lucía" sello={<Sello tipo="agendado" />} />);
    const talon = screen.getByRole("article", { name: "Tu turno" });
    expect(talon).toHaveTextContent("10:00");
    expect(talon).toHaveTextContent("viernes 18 de diciembre");
    expect(talon).toHaveTextContent("Color con Lucía");
    expect(screen.getByRole("status")).toHaveTextContent("AGENDADO");
  });

  it.each([
    ["en-espera", "EN ESPERA"],
    ["hecho", "HECHO"],
    ["confirmado", "CONFIRMADO"],
    ["cancelado", "CANCELADO"],
    ["no-salio", "NO SALIÓ"],
  ] as const)("el sello %s dice %s", (tipo, texto) => {
    render(<Sello tipo={tipo} />);
    expect(screen.getByText(texto)).toBeInTheDocument();
  });
});

describe("Hoja", () => {
  function Pantalla() {
    const [abierta, setAbierta] = useState(false);
    return (
      <>
        <button type="button" onClick={() => setAbierta(true)}>
          Abrir
        </button>
        {abierta && (
          <Hoja titulo="¿A qué hora?" alCerrar={() => setAbierta(false)}>
            <button type="button">10:00</button>
          </Hoja>
        )}
      </>
    );
  }

  it("es un diálogo con título que atrapa el foco y al cerrar lo devuelve", async () => {
    render(<Pantalla />);
    const abrir = screen.getByRole("button", { name: "Abrir" });
    await userEvent.click(abrir);
    expect(screen.getByRole("dialog", { name: "¿A qué hora?" })).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Cerrar" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "10:00" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(abrir).toHaveFocus();
  });

  it("se cierra con 'Cerrar' y tocando el velo, no tocando adentro", async () => {
    render(<Pantalla />);
    await userEvent.click(screen.getByRole("button", { name: "Abrir" }));
    await userEvent.click(screen.getByRole("button", { name: "10:00" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await userEvent.click(document.querySelector(".cliente-velo")!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Abrir" }));
    await userEvent.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("Hoja: lo enfocado desaparece", () => {
  // En la app la hoja se vuelve a dibujar cuando cambia lo que muestra: el estado es de quien la usa.
  function Padre() {
    const [hay, setHay] = useState(true);
    return (
      <Hoja titulo="¿Qué día?" alCerrar={() => {}}>
        {hay && (
          <button type="button" onClick={() => setHay(false)}>
            Reintentar
          </button>
        )}
      </Hoja>
    );
  }

  it("el foco queda en la hoja y no en el body", async () => {
    render(<Padre />);
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(screen.getByRole("dialog")).toHaveFocus();
  });
});
