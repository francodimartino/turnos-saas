import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowserRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { ProveedorReautenticacion } from "./auth/Reautenticacion";
import { ProveedorSesion } from "./auth/SesionContext";
import { instalarBackend, sesionDe } from "./test/falsoBackend";

// Cada manera de irse de una pantalla con cambios sin guardar, sobre la app entera y con el historial del navegador.

afterEach(() => vi.unstubAllGlobals());

const NEGOCIOS = [
  { id: "t-1", nombre: "Barbería del Centro", is_owner: true },
  { id: "t-2", nombre: "Estética del Sur", is_owner: true },
];
const SETTINGS = { local_direccion: "Calle 1" };

async function montarEnElLocal() {
  window.history.replaceState(null, "", "/");
  const backend = instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
    "GET /auth/negocios": [{ cuerpo: { negocios: NEGOCIOS } }],
    "GET /local/settings": [{ cuerpo: { settings: SETTINGS } }],
    "PATCH /local/settings": () => ({ cuerpo: { settings: { local_direccion: "Calle 2" } } }),
    "POST /auth/negocios/t-2/entrar": () => ({ status: 500 }),
    "POST /auth/logout": () => ({ status: 204 }),
  });
  const u = userEvent.setup();
  render(
    <BrowserRouter>
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </BrowserRouter>,
  );
  // Se llega a la pantalla navegando, para que haya adónde volver.
  await u.click(await screen.findByRole("button", { name: "Más" }));
  await u.click(screen.getByRole("link", { name: "Datos del local" }));
  const direccion = await screen.findByLabelText("Dirección");
  return { u, backend, direccion };
}

async function escribir(u: ReturnType<typeof userEvent.setup>, campo: HTMLElement) {
  await u.clear(campo);
  await u.type(campo, "Calle 2");
}

const aviso = () => screen.findByRole("alertdialog", { name: "Tenés cambios sin guardar." });
const sinAviso = () => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
/** El historial de jsdom avisa de forma asíncrona. */
const enRuta = (ruta: string) => waitFor(() => expect(window.location.pathname).toBe(ruta));

async function seguirEditando(u: ReturnType<typeof userEvent.setup>) {
  await u.click(screen.getByRole("button", { name: "Seguir editando" }));
  sinAviso();
  expect(screen.getByLabelText("Dirección")).toHaveValue("Calle 2");
}

const salirIgual = (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Salir igual" }));

describe("salidas con cambios sin guardar", () => {
  it("un enlace del panel", async () => {
    const { u, direccion } = await montarEnElLocal();
    await escribir(u, direccion);
    await u.click(screen.getByRole("link", { name: "Volver a Hoy" }));
    await aviso();
    await seguirEditando(u);
    await u.click(screen.getByRole("link", { name: "Volver a Hoy" }));
    await salirIgual(u);
    await enRuta("/");
  });

  it("Atrás: pregunta sin perder lo escrito ni sumar entradas al historial", async () => {
    const { u, direccion } = await montarEnElLocal();
    await escribir(u, direccion);
    const largo = window.history.length;
    window.history.back();
    await aviso();
    await enRuta("/local");
    await seguirEditando(u);
    window.history.back();
    await aviso();
    await enRuta("/local");
    await salirIgual(u);
    await enRuta("/");
    await waitFor(() => expect(screen.queryByLabelText("Dirección")).not.toBeInTheDocument());
    expect(window.history.length).toBe(largo);
    // La entrada de la que se salió sigue adelante: no quedó ninguna de más en el medio.
    window.history.forward();
    await enRuta("/local");
    expect(await screen.findByLabelText("Dirección")).toHaveValue("Calle 1");
    sinAviso();
  });

  it("después de guardar, Atrás vuelve de una sola vez y sin preguntar", async () => {
    const { u, direccion } = await montarEnElLocal();
    await escribir(u, direccion);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    window.history.back();
    await enRuta("/");
    sinAviso();
  });

  it("Cerrar sesión", async () => {
    const { u, backend, direccion } = await montarEnElLocal();
    await escribir(u, direccion);
    const cerrarSesion = async () => {
      await u.click(screen.getByRole("button", { name: "Más" }));
      await u.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    };
    await cerrarSesion();
    await aviso();
    expect(screen.queryByRole("dialog", { name: "Más" })).not.toBeInTheDocument();
    await seguirEditando(u);
    expect(backend.cuantas("POST /auth/logout")).toBe(0);
    await cerrarSesion();
    await salirIgual(u);
    await waitFor(() => expect(backend.cuantas("POST /auth/logout")).toBe(1));
    await enRuta("/login");
  });

  it("el selector de negocio", async () => {
    const { u, backend, direccion } = await montarEnElLocal();
    await escribir(u, direccion);
    const elegirOtro = async () => {
      await u.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
      await u.click(within(screen.getByRole("list", { name: "Tus negocios" })).getByRole("button", { name: "Estética del Sur" }));
    };
    await elegirOtro();
    await aviso();
    await seguirEditando(u);
    expect(backend.cuantas("POST /auth/negocios/t-2/entrar")).toBe(0);
    await elegirOtro();
    await salirIgual(u);
    await waitFor(() => expect(backend.cuantas("POST /auth/negocios/t-2/entrar")).toBe(1));
  });

  it("recargar y cerrar la pestaña", async () => {
    const { u, direccion } = await montarEnElLocal();
    const pregunta = () => {
      const evento = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(evento);
      return evento.defaultPrevented;
    };
    expect(pregunta()).toBe(false);
    await escribir(u, direccion);
    expect(pregunta()).toBe(true);
  });
});
