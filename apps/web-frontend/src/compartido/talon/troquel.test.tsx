import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Troquel } from "./Troquel";

describe("Troquel", () => {
  it("muestra lo que va debajo de la línea de corte", () => {
    render(
      <Troquel>
        <p>Servicio</p>
      </Troquel>,
    );
    expect(screen.getByText("Servicio").parentElement).toHaveClass("talon-troquel");
  });
});
