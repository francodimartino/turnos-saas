/** Con el segundo factor a medias, otra pestaña ingresa o sale: el paso se abandona solo, con el QR y la clave. */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { enrolarMfa, login } from "../api/auth";
import { entregar, instalarCanal, vaciarCanal } from "../test/canalFalso";
import { ProveedorSesion } from "./SesionContext";

instalarCanal();

const CLAVE_TOTP = "CLAVE-DE-ANA";
const ALTA = { factor_id: "factor-1", qr_code: "data:image/svg+xml;utf8,qr", secret: CLAVE_TOTP, uri: "" };

let paso: "enrolar_mfa" | "verificar_mfa";
let llamadas: string[];
/** Suelta la respuesta del alta cuando `retenerAlta` es verdadero. */
let retenerAlta: boolean;
let soltarAlta: (() => void) | undefined;

beforeEach(() => {
  paso = "enrolar_mfa";
  llamadas = [];
  retenerAlta = false;
  soltarAlta = undefined;
  vaciarCanal();
  window.localStorage.clear();
  vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
    llamadas.push(clave);
    const json = (status: number, cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status });
    if (clave === "POST /auth/login") return json(200, { siguiente_paso: paso, factor_id: "factor-1" });
    if (clave === "POST /auth/logout") return new Response(null, { status: 204 });
    if (clave === "POST /auth/mfa/enrolar") {
      if (retenerAlta) await new Promise<void>((ok) => (soltarAlta = ok));
      return json(200, ALTA);
    }
    return json(401, { detail: { codigo: "no_autenticado" } });
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  mostrar("visible");
});

function mostrar(estado: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", { value: estado, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

const AVISOS: [string, () => Promise<unknown>][] = [
  ["el canal", () => act(async () => entregar())],
  ["el almacenamiento", () => act(async () => void window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" })))],
  ["la vuelta a la pestaña", () => act(async () => (mostrar("hidden"), mostrar("visible")))],
];

/** La otra pestaña: otra copia de los módulos, con las mismas cookies. */
async function otraPestana() {
  vi.resetModules();
  const auth = await import("../api/auth");
  return {
    ingresa: () => act(async () => void (await auth.login("berta@n.com", "clave"))),
    sale: () => act(() => auth.cerrarSesion()),
  };
}
const CAMBIOS: [string, (otra: Awaited<ReturnType<typeof otraPestana>>) => Promise<unknown>][] = [
  ["otra ingresa", (otra) => otra.ingresa()],
  ["otra sale", (otra) => otra.sale()],
];

/** El panel entero, ingresado hasta la pantalla del segundo factor. */
async function hastaElSegundoFactor() {
  render(
    <MemoryRouter initialEntries={["/login"]}>
      <ProveedorSesion>
        <App />
      </ProveedorSesion>
    </MemoryRouter>,
  );
  const usuario = userEvent.setup();
  await usuario.type(await screen.findByLabelText("Email"), "ana@n.com");
  await usuario.type(screen.getByLabelText("Contraseña"), "clave-de-ana");
  await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
  await screen.findByLabelText("Código de 6 dígitos");
}

const enElIngreso = async () => {
  expect(await screen.findByRole("button", { name: "Ingresar" })).toBeInTheDocument();
  expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
};

describe.each(AVISOS)("el aviso llega por %s con el segundo factor propio a medias", (_via, avisar) => {
  it.each(CAMBIOS)("en el alta, si %s, el QR y la clave desaparecen sin tocar nada", async (_n, cambiar) => {
    await hastaElSegundoFactor();
    expect(await screen.findByText(CLAVE_TOTP)).toBeInTheDocument();

    await cambiar(await otraPestana());
    await avisar();

    await enElIngreso();
    expect(document.body.innerHTML).not.toContain(CLAVE_TOTP);
    expect(screen.queryByRole("img", { name: "Código QR para la app autenticadora" })).not.toBeInTheDocument();
  });

  it.each(CAMBIOS)("al pedir el código, si %s, vuelve al ingreso", async (_n, cambiar) => {
    paso = "verificar_mfa";
    await hastaElSegundoFactor();

    await cambiar(await otraPestana());
    await avisar();

    await enElIngreso();
  });
});

describe("el segundo factor propio", () => {
  it("el ingreso de esta pestaña no lo descarta: ni al volver a verse ni con su propia marca", async () => {
    await hastaElSegundoFactor();
    await screen.findByText(CLAVE_TOTP);
    for (const [, avisar] of AVISOS) await avisar();
    await act(async () => void window.dispatchEvent(new Event("pageshow")));

    expect(screen.getByText(CLAVE_TOTP)).toBeInTheDocument();
    expect(llamadas.filter((l) => l === "POST /auth/mfa/enrolar")).toHaveLength(1);
  });

  it("un alta que responde después del aviso no entrega la clave", async () => {
    retenerAlta = true;
    await login("ana@n.com", "clave");
    const pedido = enrolarMfa().then(
      () => "entregada",
      (e: unknown) => (e as { codigo: string }).codigo,
    );
    await (await otraPestana()).ingresa();
    await waitFor(() => expect(soltarAlta).toBeDefined());
    soltarAlta?.();

    expect(await pedido).toBe("sesion_cambiada");
  });
});
