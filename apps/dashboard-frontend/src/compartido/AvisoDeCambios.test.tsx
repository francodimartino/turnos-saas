import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AvisoDeCambios } from "./AvisoDeCambios";

function montar(hayCambios: boolean, alTocar = vi.fn()) {
  render(
    <MemoryRouter initialEntries={["/formulario"]}>
      <Routes>
        <Route
          path="/formulario"
          element={
            <>
              <AvisoDeCambios hayCambios={hayCambios} />
              <Link to="/otra" onClick={alTocar}>
                Ir a otra
              </Link>
            </>
          }
        />
        <Route path="/otra" element={<p>Otra pantalla</p>} />
      </Routes>
    </MemoryRouter>,
  );
  return alTocar;
}

const cerrarPestana = () => {
  const evento = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(evento);
  return evento.defaultPrevented;
};

describe("aviso de cambios sin guardar", () => {
  it("sin cambios se navega sin preguntar y la pestaña se cierra sin aviso", async () => {
    montar(false);
    expect(cerrarPestana()).toBe(false);
    await userEvent.setup().click(screen.getByRole("link", { name: "Ir a otra" }));
    expect(screen.getByText("Otra pantalla")).toBeInTheDocument();
  });

  it("con cambios pregunta, y Seguir editando se queda y devuelve el foco", async () => {
    const alTocar = montar(true);
    const u = userEvent.setup();
    const enlace = screen.getByRole("link", { name: "Ir a otra" });
    await u.click(enlace);
    expect(screen.getByRole("alertdialog")).toHaveAccessibleName("Tenés cambios sin guardar.");
    expect(screen.getByRole("button", { name: "Seguir editando" })).toHaveFocus();
    // Lo que el enlace hace además de navegar (cerrar el menú) ocurre igual.
    expect(alTocar).toHaveBeenCalledTimes(1);
    await u.click(screen.getByRole("button", { name: "Seguir editando" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.queryByText("Otra pantalla")).not.toBeInTheDocument();
    expect(enlace).toHaveFocus();
  });

  it("el foco no sale de la hoja y Escape la cierra", async () => {
    montar(true);
    const u = userEvent.setup();
    await u.click(screen.getByRole("link", { name: "Ir a otra" }));
    await u.tab();
    expect(screen.getByRole("button", { name: "Salir igual" })).toHaveFocus();
    await u.tab();
    expect(screen.getByRole("button", { name: "Seguir editando" })).toHaveFocus();
    await u.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Salir igual" })).toHaveFocus();
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("Salir igual navega y tocar el velo no", async () => {
    montar(true);
    const u = userEvent.setup();
    await u.click(screen.getByRole("link", { name: "Ir a otra" }));
    fireEvent.click(document.querySelector(".aviso-cambios-velo")!);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await u.click(screen.getByRole("link", { name: "Ir a otra" }));
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(screen.getByText("Otra pantalla")).toBeInTheDocument();
  });

  it("con cambios, cerrar o recargar la pestaña pregunta", () => {
    montar(true);
    expect(cerrarPestana()).toBe(true);
  });
});
