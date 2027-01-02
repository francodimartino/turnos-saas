/**
 * Dos pestañas del mismo navegador comparten las cookies. La primera es la pantalla montada; la segunda, otra copia de
 * los módulos que ingresa y sale con el código real.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { login, verificarMfa } from "../api/auth";
import { ErrorApi, solicitar } from "../api/cliente";
import { entregar, instalarCanal, vaciarCanal } from "../test/canalFalso";
import { RutaProtegida } from "./RutaProtegida";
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
/** Cuentas que no son administradoras de la plataforma. */
let ajenas: string[];
let llamadas: string[];
/** Devuelve la respuesta que hay que esperar en lugar de la inmediata, o `null`. */
let retener: (clave: string) => Promise<Respuesta> | null;
/** Todo lo que llegó a mostrar la primera pestaña. */
let mostrados: string[];
let recargar: () => Promise<unknown>;

beforeEach(() => {
  quien = "ana";
  faltaMfa = false;
  ajenas = [];
  llamadas = [];
  retener = () => null;
  mostrados = [];
  vaciarCanal();
  window.localStorage.clear();
  vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
    llamadas.push(clave);
    const r = await (retener(clave) ?? responder(clave, init?.body));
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
    if (ajenas.includes(quien)) return { status: 403, cuerpo: { detail: { codigo: "sin_acceso_admin" } } };
    return { cuerpo: { user_id: quien, aal: "aal2", factor_mfa_id: "factor-1" } };
  }
  return {};
}

const cuantas = (clave: string) => llamadas.filter((l) => l === clave).length;

function Pantalla() {
  const { estado, recargar: volverALeer } = useSesion();
  useEffect(() => {
    recargar = volverALeer;
  });
  mostrados.push(estado.estado === "activa" ? estado.sesion.userId : estado.estado);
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

/** Retiene el pedido número `cual` a `clave` hasta que se lo suelte. */
function reteniendo(clave: string, cual: number) {
  let soltar: ((r: Respuesta) => void) | undefined;
  let veces = 0;
  retener = (pedida) => (pedida === clave && ++veces === cual ? new Promise((ok) => (soltar = ok)) : null);
  return async (r: Respuesta) => {
    await waitFor(() => expect(soltar).toBeDefined());
    await act(async () => soltar?.(r));
  };
}

const deAna: Respuesta = { cuerpo: { user_id: "ana", aal: "aal2", factor_mfa_id: "factor-1" } };

type Otra = Awaited<ReturnType<typeof segundaPestana>>;
const AVISOS: [string, () => Promise<unknown>][] = [
  ["el canal", llegaElAviso],
  ["el almacenamiento", () => act(async () => void window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" })))],
];
const CAMBIOS: [string, (otra: Otra) => Promise<unknown>, string][] = [
  ["ingresa otra persona", (otra) => otra.ingresar("berta"), "berta"],
  ["sale", (otra) => otra.salir(), "anonima"],
];

function montar() {
  render(
    <ProveedorSesion>
      <Pantalla />
    </ProveedorSesion>,
  );
}

describe.each(AVISOS)("el aviso llega por %s mientras se lee de quién es la sesión", (_canal, avisar) => {
  it.each(CAMBIOS)("en la carga inicial, si %s, la respuesta anterior no se usa", async (_n, cambiar, queda) => {
    const responderTarde = reteniendo("GET /auth/sesion", 1);
    montar();
    await waitFor(() => expect(cuantas("GET /auth/sesion")).toBe(1));
    await cambiar(await segundaPestana());
    await avisar();
    await responderTarde(deAna);

    await enPantalla(queda);
    expect(mostrados).not.toContain("ana");
    expect(cuantas("POST /tenants")).toBe(0);
  });

  it.each(CAMBIOS)("tras el ingreso propio, si %s, la respuesta anterior no se usa", async (_n, cambiar, queda) => {
    quien = null;
    const responderTarde = reteniendo("GET /auth/sesion", 2);
    montar();
    await enPantalla("anonima");
    await act(async () => void (await login("ana@n.com", "clave")));
    let lectura: Promise<unknown> = Promise.resolve();
    act(() => void (lectura = recargar()));
    await waitFor(() => expect(cuantas("GET /auth/sesion")).toBe(2));
    await cambiar(await segundaPestana());
    await avisar();
    await responderTarde(deAna);
    await act(async () => void (await lectura));

    await enPantalla(queda);
    expect(mostrados).not.toContain("ana");
  });
});

describe("dos pestañas del panel de administración", () => {
  it("una respuesta pendiente de la persona anterior no se entrega", async () => {
    const responderTarde = reteniendo("GET /tenants", 1);
    await primeraPestana();
    const pedido = solicitar("/tenants").then(
      () => "entregada",
      () => "descartada",
    );
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();
    await responderTarde({ cuerpo: [] });

    expect(await pedido).toBe("descartada");
  });

  it("la que llega antes de saber de quién es la sesión espera y se descarta", async () => {
    let soltarTurnos: ((r: Respuesta) => void) | undefined;
    let soltarSesion: ((r: Respuesta) => void) | undefined;
    let cargas = 0;
    retener = (clave) => {
      if (clave === "GET /tenants") return new Promise((ok) => (soltarTurnos = ok));
      if (clave === "GET /auth/sesion" && ++cargas === 2) return new Promise((ok) => (soltarSesion = ok));
      return null;
    };
    await primeraPestana();
    let resultado = "en el aire";
    const pedido = solicitar("/tenants").then(
      () => (resultado = "entregada"),
      () => (resultado = "descartada"),
    );
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    await llegaElAviso();
    await act(async () => soltarTurnos?.({ cuerpo: [] }));
    expect(resultado).toBe("en el aire");

    await act(async () => soltarSesion?.({ cuerpo: { user_id: "berta", aal: "aal2" } }));
    await pedido;
    expect(resultado).toBe("descartada");
  });

  it("a mitad del segundo factor propio, si otra pestaña ingresó, el código no sale", async () => {
    quien = null;
    montar();
    await enPantalla("anonima");
    await act(async () => void (await login("ana@n.com", "clave")));
    await (await segundaPestana()).ingresar("berta");
    await llegaElAviso();
    await act(async () => {
      await expect(verificarMfa("f", "123456")).rejects.toMatchObject({ codigo: "sesion_cambiada" });
    });

    expect(cuantas("POST /auth/mfa/verificar")).toBe(0);
  });

  it("una comprobación rechazada que quedó vieja se repite sola", async () => {
    const responderTarde = reteniendo("GET /auth/sesion", 2);
    await primeraPestana();
    const otra = await segundaPestana();
    await otra.ingresar("berta");
    faltaMfa = true;
    await llegaElAviso();
    await otra.verificar();
    await llegaElAviso();
    await responderTarde({ status: 403, cuerpo: { detail: { codigo: "mfa_requerida" } } });

    await enPantalla("berta");
  });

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

describe.each([...AVISOS, ["la vuelta a la pestaña", async () => act(() => (mostrar("hidden"), mostrar("visible")))]] as const)(
  "el aviso llega por %s con la pantalla de acceso denegado",
  (_via, avisar) => {
    async function sinAcceso() {
      ajenas = ["ana", "carla"];
      render(
        <MemoryRouter>
          <ProveedorSesion>
            <Routes>
              <Route path="/login" element={<p>Ingreso</p>} />
              <Route element={<RutaProtegida />}>
                <Route index element={<Pantalla />} />
              </Route>
            </Routes>
          </ProveedorSesion>
        </MemoryRouter>,
      );
      await screen.findByRole("heading", { name: "Sin acceso" });
      return segundaPestana();
    }

    it("si ingresa quien administra, pasa a su sesión y ya no ofrece cerrar ninguna", async () => {
      const otra = await sinAcceso();
      await otra.ingresar("berta");
      await avisar();

      await enPantalla("berta");
      expect(screen.queryByRole("button", { name: "Cerrar sesión" })).not.toBeInTheDocument();
      expect(cuantas("POST /auth/logout")).toBe(0);
      expect(quien).toBe("berta");
    });

    it("si sale, vuelve al ingreso", async () => {
      const otra = await sinAcceso();
      await otra.salir();
      await avisar();

      expect(await screen.findByText("Ingreso")).toBeInTheDocument();
    });

    it("si ingresa otra cuenta sin acceso, sigue denegado tras volver a leer", async () => {
      const otra = await sinAcceso();
      await otra.ingresar("carla");
      const antes = cuantas("GET /auth/sesion");
      await avisar();

      await waitFor(() => expect(cuantas("GET /auth/sesion")).toBeGreaterThan(antes));
      expect(await screen.findByRole("heading", { name: "Sin acceso" })).toBeInTheDocument();
    });
  },
);

/** Las dos formas en que una pestaña abierta se entera de que su cuenta dejó de administrar. */
const PERDIDAS_DEL_ROL: [string, () => Promise<unknown>][] = [
  [
    "al renovar el acceso vencido",
    async () => {
      retener = (clave) => (clave === "GET /tenants" ? Promise.resolve(SIN_SESION) : null);
      await act(async () => void (await solicitar("/tenants").catch(() => undefined)));
      retener = () => null;
    },
  ],
  [
    "al volver a ingresar en otra pestaña",
    async () => {
      await (await segundaPestana()).ingresar("ana");
      await llegaElAviso();
    },
  ],
];

describe.each(PERDIDAS_DEL_ROL)("la cuenta pierde el rol con la pestaña abierta y se entera %s", (_como, perderElRol) => {
  it.each([...AVISOS, ["la vuelta a la pestaña", async () => act(() => (mostrar("hidden"), mostrar("visible")))]] as const)(
    "avisado por %s de que ingresó otra sin segundo factor, no queda el botón que le cerraría la sesión",
    async (_via, avisar) => {
      render(
        <MemoryRouter>
          <ProveedorSesion>
            <Routes>
              <Route path="/login" element={<p>Ingreso</p>} />
              <Route element={<RutaProtegida />}>
                <Route index element={<Pantalla />} />
              </Route>
            </Routes>
          </ProveedorSesion>
        </MemoryRouter>,
      );
      await enPantalla("ana");
      ajenas = ["ana"];
      await perderElRol();
      await screen.findByRole("heading", { name: "Sin acceso" });

      const otra = await segundaPestana();
      faltaMfa = true;
      await otra.ingresar("berta");
      await avisar();

      expect(await screen.findByText("Ingreso")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Cerrar sesión" })).not.toBeInTheDocument();
      expect(cuantas("POST /auth/logout")).toBe(0);
      expect(quien).toBe("berta");
    },
  );
});

/**
 * Avisa en el mismo commit en que aparece «Sin acceso»: el observador corre antes de que React ejecute los efectos de
 * ese dibujo. La otra pestaña deja las cookies y la marca, como en un ingreso.
 */
function avisarApenasAparece(alIngresar: () => void) {
  const observador = new MutationObserver(() => {
    if (!screen.queryByRole("heading", { name: "Sin acceso" })) return;
    observador.disconnect();
    alIngresar();
    window.localStorage.setItem("marca-de-sesion", "otro-ingreso");
    window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" }));
  });
  observador.observe(document.body, { childList: true, subtree: true });
}

describe("un aviso apenas aparece la pantalla de acceso denegado", () => {
  it("no se pierde: se vuelve a leer y pasa a la sesión de quien ingresó", async () => {
    ajenas = ["ana"];
    avisarApenasAparece(() => (quien = "berta"));
    render(
      <MemoryRouter>
        <ProveedorSesion>
          <Routes>
            <Route element={<RutaProtegida />}>
              <Route index element={<Pantalla />} />
            </Route>
          </Routes>
        </ProveedorSesion>
      </MemoryRouter>,
    );

    await enPantalla("berta");
    expect(screen.queryByRole("button", { name: "Cerrar sesión" })).not.toBeInTheDocument();
  });
});
