import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { aceptarInvitacion } from "../api/auth";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AceptarInvitacion } from "./AceptarInvitacion";

vi.mock("../auth/useContinuarTrasLogin", () => ({ useContinuarTrasLogin: () => vi.fn() }));

vi.mock("../auth/SesionContext", () => ({ useSesion: () => ({ recargar: vi.fn() }) }));

vi.mock("../api/auth", () => ({ aceptarInvitacion: vi.fn().mockResolvedValue({}) }));

afterEach(() => {
  vi.mocked(aceptarInvitacion).mockClear();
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

describe.each([
  ["enlace nuevo, en el fragmento", "/invitacion#token_hash=abc123&type=invite"],
  ["enlace ya enviado, en la query", "/invitacion?token_hash=abc123&type=invite"],
])("AceptarInvitacion: %s", (_caso, enlace) => {
  it("canjea el token y lo saca de la barra sin sumar entradas al historial", async () => {
    window.history.replaceState(null, "", enlace);
    const entradas = window.history.length;
    const usuario = userEvent.setup();
    montar(enlace);

    await screen.findByLabelText("Contraseña nueva");
    expect(window.location.href).not.toContain("abc123");
    expect(window.location.pathname).toBe("/invitacion");
    expect(window.history.length).toBe(entradas);

    await usuario.type(screen.getByLabelText("Contraseña nueva"), "una frase bien larga");
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), "una frase bien larga");
    await usuario.click(screen.getByRole("button", { name: "Crear mi cuenta" }));
    expect(aceptarInvitacion).toHaveBeenCalledWith("abc123", "una frase bien larga", undefined);
  });
});

describe("AceptarInvitacion: enlace sin token", () => {
  it.each(["/invitacion", "/invitacion#token_hash=", "/invitacion#type=invite", "/invitacion?token_hash="])(
    "avisa que %s no es válido",
    (enlace) => {
      window.history.replaceState(null, "", enlace);
      montar(enlace);

      expect(screen.getByRole("alert")).toHaveTextContent("El enlace de invitación no es válido");
      expect(screen.queryByLabelText("Contraseña nueva")).not.toBeInTheDocument();
    },
  );
});
