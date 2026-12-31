import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { instalarBackend, type RespuestaFalsa } from "../test/falsoBackend";
import { montarPantalla } from "../test/montar";
import { TEXTO_POLITICA } from "../compartido/contrasena/politicaContrasena";
import { AceptarInvitacion } from "./AceptarInvitacion";

const continuar = vi.hoisted(() => vi.fn());
vi.mock("../auth/useContinuarTrasLogin", () => ({ useContinuarTrasLogin: () => continuar }));

const RUTA = "POST /auth/invitacion/aceptar";
const OK: RespuestaFalsa = { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } };
const ENLACE = "/invitacion?token_hash=abc";

async function enviarCon(password: string, repetida = password) {
  const u = userEvent.setup();
  montarPantalla(<AceptarInvitacion />, ENLACE);
  await u.type(screen.getByLabelText("Contraseña nueva"), password);
  await u.type(screen.getByLabelText("Repetí la contraseña"), repetida);
  await u.click(screen.getByRole("button", { name: "Crear mi cuenta" }));
}

describe("AceptarInvitacion: política de contraseñas", () => {
  it("muestra el texto de la política", () => {
    instalarBackend({ [RUTA]: [OK] });
    montarPantalla(<AceptarInvitacion />, ENLACE);
    expect(screen.getByText(TEXTO_POLITICA)).toBeInTheDocument();
  });

  it("rechaza 11 caracteres sin llamar al servidor", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    await enviarCon("a".repeat(11));
    expect(await screen.findByRole("alert")).toHaveTextContent("al menos 12 caracteres");
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("acepta justo 12 caracteres", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    await enviarCon("a".repeat(12));
    await waitFor(() => expect(backend.cuantas(RUTA)).toBe(1));
  });

  it("acepta una frase larga sin números ni símbolos", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    await enviarCon("un mate amargo al atardecer");
    await waitFor(() => expect(backend.cuantas(RUTA)).toBe(1));
  });

  it("rechaza más de 128 caracteres", async () => {
    const backend = instalarBackend({ [RUTA]: [OK] });
    await enviarCon("a".repeat(129));
    expect(await screen.findByRole("alert")).toHaveTextContent("más de 128 caracteres");
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("si el servidor rechaza la contraseña dice qué corregir y que hay un plazo para reintentar", async () => {
    const rechazo: RespuestaFalsa = {
      status: 422,
      cuerpo: { detail: { codigo: "contrasena_debil", mensaje: "La contraseña no cumple los requisitos de seguridad" } },
    };
    const backend = instalarBackend({ [RUTA]: [rechazo] });
    await enviarCon("ana.perez.2026x");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("ni contener tu email");
    expect(alerta).toHaveTextContent("15 minutos");
    expect(backend.cuantas(RUTA)).toBe(1);
  });
});
