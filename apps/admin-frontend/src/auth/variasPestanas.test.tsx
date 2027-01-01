/**
 * Dos pestañas del mismo navegador comparten las cookies. La primera es la pantalla montada; la segunda, otra copia de
 * los módulos que ingresa y sale con el código real.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorApi, solicitar } from "../api/cliente";
import { entregar, instalarCanal, vaciarCanal } from "../test/canalFalso";
import { ProveedorSesion, useSesion } from "./SesionContext";

instalarCanal();

interface Respuesta {
  status?: number;
  cuerpo?: unknown;
}

const SIN_SESION: Respuesta = { status: 401, cuerpo: { detail: { codigo: "no_autenticado" } } };

/** De quién son las cookies del navegador. */
let quien: string | null;
/** Ingresó y todavía no completó el segundo factor. */
let faltaMfa: boolean;
let llamadas: string[];

beforeEach(() => {
  quien = "ana";
  faltaMfa = false;
  llamadas = [];
  vaciarCanal();
  window.localStorage.clear();
  vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
    llamadas.push(clave);
    const r = responder(clave, init?.body);
    const status = r.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(r.cuerpo ?? {}), { status });
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  mostrar("visible");
});

function responder(clave: string, cuerpo: unknown): Respuesta {
  if (clave === "POST /auth/login") {
    quien = (JSON.parse(String(cuerpo)) as { email: string }).email.split("@")[0] ?? null;
    return { cuerpo: { siguiente_paso: "listo" } };
  }
  if (clave === "POST /auth/logout") {
    quien = null;
    return { status: 204 };
  }
  if (clave === "POST /auth/mfa/verificar") faltaMfa = false;
  if (quien === null) return SIN_SESION;
  if (clave === "GET /auth/sesion") {
    if (faltaMfa) return { status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } };
    return { cuerpo: { user_id: quien, aal: "aal2", factor_mfa_id: "factor-1" } };
  }
  return {};
}

const cuantas = (clave: string) => llamadas.filter((l) => l === clave).length;

function Pantalla() {
  const { estado } = useSesion();
  if (estado.estado !== "activa") return <p data-testid="estado">{estado.estado}</p>;
  return (
    <div key={estado.sesion.userId}>
      <p data-testid="estado">{estado.sesion.userId}</p>
      <input aria-label="Motivo" />
    </div>
  );
}

async function primeraPestana() {
  render(
    <ProveedorSesion>
      <Pantalla />
    </ProveedorSesion>,
  );
  await waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent("ana"));
  await userEvent.setup().type(screen.getByLabelText("Motivo"), "a medio escribir");
}

/** Otra copia de los módulos: su propio estado de sesión, las mismas cookies y el mismo `localStorage`. */
async function segundaPestana() {
  vi.resetModules();
  const auth = await import("../api/auth");
  return {
    ingresar: (nombre: string) => act(async () => void (await auth.login(`${nombre}@n.com`, "clave"))),
    salir: () => act(() => auth.cerrarSesion()),
    verificar: () => act(async () => void (await auth.verificarMfa("f", "123456"))),
  };
}

function mostrar(estado: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", { value: estado, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

const llegaElAviso = () => act(async () => entregar());
const enPantalla = (texto: string) => waitFor(() => expect(screen.getByTestId("estado")).toHaveTextContent(texto));
const guardar = () => solicitar("/tenants", { metodo: "POST", cuerpo: {} }).catch((e: unknown) => e);

describe("dos pestañas del panel de administración", () => {
  it("ingresa otra persona: la pantalla pasa a su sesión y no queda lo escrito", async () => {
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();

    await enPantalla("berta");
    expect(screen.getByLabelText("Motivo")).toHaveValue("");
  });

  it("cierra sesión: la pantalla vuelve al ingreso", async () => {
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.salir();
    await llegaElAviso();

    await enPantalla("anonima");
  });

  it("con el segundo factor a medias no se guarda nada ni se pierde la pantalla; al completarlo, sigue", async () => {
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("ana");
    faltaMfa = true;
    await llegaElAviso();
    await act(async () => {
      expect(await guardar()).toMatchObject({ codigo: "mfa_requerida" });
    });
    expect(cuantas("POST /tenants")).toBe(0);

    await otra.verificar();
    await llegaElAviso();
    await act(async () => {
      await guardar();
    });
    expect(cuantas("POST /tenants")).toBe(1);
    expect(screen.getByLabelText("Motivo")).toHaveValue("a medio escribir");
  });

  it("sin aviso, lo primero que se intenta guardar no sale", async () => {
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await act(async () => {
      expect(await guardar()).toBeInstanceOf(ErrorApi);
    });

    expect(cuantas("POST /tenants")).toBe(0);
    await enPantalla("berta");
  });

  it("la pestaña dormida comprueba al volver a verse, y sin cambios no pide nada", async () => {
    await primeraPestana();
    const antes = llamadas.length;
    act(() => mostrar("hidden"));
    act(() => mostrar("visible"));
    expect(llamadas.length).toBe(antes);

    act(() => mostrar("hidden"));
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    act(() => mostrar("visible"));
    await enPantalla("berta");
  });
});
