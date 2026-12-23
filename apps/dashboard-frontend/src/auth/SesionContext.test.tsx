import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, SIN_SESION } from "../test/falsoBackend";
import { reiniciarEstadoDeRefresh } from "../api/cliente";
import { ProveedorSesion, useSesion } from "./SesionContext";

function Sonda() {
  const { estado, factorMfaId, definirPasoMfa, recordarFactorMfa, salir } = useSesion();
  return (
    <div>
      <p data-testid="estado">{estado.estado}</p>
      <p data-testid="factor">{factorMfaId ?? "ninguno"}</p>
      <button onClick={() => definirPasoMfa({ paso: "verificar", factorId: "factor-9" })}>verificar</button>
      <button onClick={() => definirPasoMfa({ paso: "enrolar" })}>enrolar</button>
      <button onClick={() => definirPasoMfa(null)}>limpiar paso</button>
      <button onClick={() => recordarFactorMfa("factor-7")}>recordar</button>
      <button onClick={() => void salir().catch(() => undefined)}>salir</button>
    </div>
  );
}

const SESION = "GET /auth/sesion";
const SALIR = "POST /auth/logout";

afterEach(() => {
  vi.unstubAllGlobals();
  reiniciarEstadoDeRefresh();
});

async function montar(extra: Parameters<typeof instalarBackend>[0] = {}) {
  const backend = instalarBackend({ [SESION]: [sesionDe({ is_owner: false, aal: "aal1" })], ...extra });
  render(
    <ProveedorSesion>
      <Sonda />
    </ProveedorSesion>,
  );
  await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("activa"));
  return backend;
}

describe("SesionContext: factorMfaId", () => {
  it("arranca sin factor", async () => {
    await montar();
    expect(screen.getByTestId("factor")).toHaveTextContent("ninguno");
  });

  it("se recuerda al pasar al paso de verificar el TOTP", async () => {
    await montar();
    await userEvent.setup().click(screen.getByRole("button", { name: "verificar" }));
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-9");
  });

  it("enrolar o limpiar el paso no borra ni cambia el factor ya recordado", async () => {
    const u = userEvent.setup();
    await montar();
    await u.click(screen.getByRole("button", { name: "verificar" }));
    await u.click(screen.getByRole("button", { name: "enrolar" }));
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-9");
    await u.click(screen.getByRole("button", { name: "limpiar paso" }));
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-9");
  });

  it("se puede recordar un factor directamente y un paso nuevo lo reemplaza", async () => {
    const u = userEvent.setup();
    await montar();
    await u.click(screen.getByRole("button", { name: "recordar" }));
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-7");
    await u.click(screen.getByRole("button", { name: "verificar" }));
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-9");
  });

  it("se borra al cerrar la sesión", async () => {
    const u = userEvent.setup();
    await montar({ [SALIR]: [{ status: 204 }] });
    await u.click(screen.getByRole("button", { name: "verificar" }));
    await u.click(screen.getByRole("button", { name: "salir" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    expect(screen.getByTestId("factor")).toHaveTextContent("ninguno");
  });

  it("se borra al cerrar la sesión aunque el servidor falle", async () => {
    const u = userEvent.setup();
    await montar({ [SALIR]: [{ status: 500, cuerpo: { detail: { codigo: "error_interno", mensaje: "x" } } }] });
    await u.click(screen.getByRole("button", { name: "verificar" }));
    await u.click(screen.getByRole("button", { name: "salir" }));
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    expect(screen.getByTestId("factor")).toHaveTextContent("ninguno");
  });

  it("se borra cuando la sesión se pierde (el refresh falla en cualquier petición)", async () => {
    const u = userEvent.setup();
    await montar({
      "POST /auth/refrescar": [SIN_SESION],
      "GET /cualquier-cosa": [SIN_SESION],
    });
    await u.click(screen.getByRole("button", { name: "verificar" }));
    expect(screen.getByTestId("factor")).toHaveTextContent("factor-9");
    const { solicitar } = await import("../api/cliente");
    await act(async () => {
      await solicitar("/cualquier-cosa").catch(() => undefined);
    });
    await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("anonima"));
    expect(screen.getByTestId("factor")).toHaveTextContent("ninguno");
  });
});
