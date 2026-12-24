import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorApi } from "../api/cliente";
import { instalarBackend, sesionDe } from "../test/falsoBackend";
import { AccionCancelada, ProveedorReautenticacion, useReautenticar } from "./Reautenticacion";
import { ProveedorSesion, useSesion } from "./SesionContext";

afterEach(() => {
  vi.unstubAllGlobals();
});

const OK_MFA = { cuerpo: { expira_en: 3600, siguiente_paso: "listo" } };

function pideTotp() {
  return new ErrorApi(403, "reautenticacion_requerida", "Hace falta verificar un código TOTP");
}

/** Simula la página recién recargada: la sesión se resuelve solo con `GET /auth/sesion`. */
function Probador({ accion }: { accion: () => Promise<string> }) {
  const reautenticar = useReautenticar();
  const { estado } = useSesion();
  return (
    <button
      type="button"
      disabled={estado.estado !== "activa"}
      onClick={() => {
        void reautenticar(accion).then(
          (r) => document.body.setAttribute("data-resultado", r),
          (e: unknown) =>
            document.body.setAttribute("data-resultado", e instanceof AccionCancelada ? "cancelada" : "error"),
        );
      }}
    >
      Ejecutar
    </button>
  );
}

async function montarTrasRecarga(accion: () => Promise<string>) {
  document.body.removeAttribute("data-resultado");
  render(
    <ProveedorSesion>
      <ProveedorReautenticacion>
        <Probador accion={accion} />
      </ProveedorReautenticacion>
    </ProveedorSesion>,
  );
  const boton = screen.getByRole("button", { name: "Ejecutar" });
  await waitFor(() => expect(boton).toBeEnabled());
  return boton;
}

describe("reautenticar tras recargar la página", () => {
  it("ventana vencida: verifica el código con el factor que trae /auth/sesion, sin pedir ingresar de nuevo", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "POST /auth/mfa/verificar": [OK_MFA],
    });
    const accion = vi.fn().mockRejectedValueOnce(pideTotp()).mockResolvedValueOnce("hecho");
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(backend.llamadas.find((l) => l.clave === "POST /auth/mfa/verificar")?.cuerpo).toEqual({
      factor_id: "factor-sesion",
      codigo: "123456",
    });
    expect(accion).toHaveBeenCalledTimes(2);
  });

  it("ventana vigente: la acción sale directo, sin diálogo ni verificación", async () => {
    const backend = instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
    });
    const accion = vi.fn().mockResolvedValue("hecho");
    await userEvent.click(await montarTrasRecarga(accion));
    await waitFor(() => expect(document.body).toHaveAttribute("data-resultado", "hecho"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("sin factor (null): explica que hay que volver a ingresar y no verifica nada", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: null })] });
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(vi.fn().mockRejectedValue(pideTotp())));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cerrá sesión");
    expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
    expect(backend.cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("sesión vencida al verificar: avisa y lleva al ingreso, sin repetir la acción", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "sesion_vencida", mensaje: "Sesión vencida" } } },
      ],
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("La sesión venció");
    expect(screen.getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument();
    expect(accion).toHaveBeenCalledTimes(1);
  });

  it("código incorrecto: no repite la acción y conserva el diálogo para reintentar", async () => {
    instalarBackend({
      "GET /auth/sesion": [sesionDe({ aal: "aal2", factor_mfa_id: "factor-sesion" })],
      "POST /auth/mfa/verificar": [
        { status: 401, cuerpo: { detail: { codigo: "codigo_invalido", mensaje: "El código es incorrecto" } } },
      ],
    });
    const accion = vi.fn().mockRejectedValue(pideTotp());
    const usuario = userEvent.setup();
    await usuario.click(await montarTrasRecarga(accion));
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "000000");
    await usuario.click(screen.getByRole("button", { name: "Verificar y continuar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("El código es incorrecto");
    expect(screen.getByRole("button", { name: "Verificar y continuar" })).toBeEnabled();
    expect(accion).toHaveBeenCalledTimes(1);
  });
});
