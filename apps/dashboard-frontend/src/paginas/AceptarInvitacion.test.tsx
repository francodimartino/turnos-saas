import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AceptarInvitacion } from "./AceptarInvitacion";

vi.mock("../auth/useContinuarTrasLogin", () => ({ useContinuarTrasLogin: () => vi.fn() }));

afterEach(() => {
  window.history.replaceState(null, "", "/");
});

function montar(ruta: string) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <AceptarInvitacion />
    </MemoryRouter>,
  );
}

describe("AceptarInvitacion: el token no queda en la URL", () => {
  it("borra token_hash de la URL apenas lo lee, sin perder el formulario ni otros parámetros", async () => {
    window.history.replaceState(null, "", "/invitacion?token_hash=abc123&otro=1");
    montar("/invitacion?token_hash=abc123&otro=1");

    expect(await screen.findByLabelText("Contraseña nueva")).toBeInTheDocument();
    expect(window.location.search).not.toContain("token_hash");
    expect(window.location.search).toBe("?otro=1");
    expect(window.location.href).not.toContain("abc123");
  });

  it("deja la URL limpia (sin '?') cuando token_hash era lo único", async () => {
    window.history.replaceState(null, "", "/invitacion?token_hash=abc123");
    montar("/invitacion?token_hash=abc123");

    await screen.findByLabelText("Contraseña nueva");
    expect(window.location.search).toBe("");
    expect(window.location.pathname).toBe("/invitacion");
  });
});
