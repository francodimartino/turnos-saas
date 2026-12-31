import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowserRouter, Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProveedorReautenticacion } from "../../auth/Reautenticacion";
import { ProveedorSesion } from "../../auth/SesionContext";
import { pedirSalida } from "../../compartido/salidas";
import type { RespuestaFalsa } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { instalarClientes, VISITAS_DE_FICHA, VISITAS_DE_FILA } from "./datosDePrueba";
import { PaginaClientes } from "./PaginaClientes";

afterEach(() => vi.unstubAllGlobals());

type Usuario = ReturnType<typeof userEvent.setup>;
type Rutas = Parameters<typeof instalarClientes>[0];

const ANA = {
  ...VISITAS_DE_FILA,
  id: "c-1",
  channel: null,
  phone: "+5491155551234",
  email: "ana@ejemplo.com",
  canales: [],
  name: "Ana Pérez",
  deleted_at: null,
  created_at: "2026-01-01T10:00:00Z",
  sin_cliente_identificable: false,
};
const BETO = { ...ANA, id: "c-2", name: "Beto Gómez", phone: "+5491166660000", email: null };
const FICHA_ANA = { ...VISITAS_DE_FICHA, ...ANA, extra_data: { obra: "OSDE" } };
const SERVICIO = { id: "s-1", name: "Corte de pelo", is_active: true };
const LISTA = (...clientes: unknown[]): RespuestaFalsa => ({ cuerpo: { clientes, limite: 50, offset: 0 } });
const falla = (status: number, codigo: string): RespuestaFalsa => ({
  status,
  cuerpo: { detail: { codigo, mensaje: "TEXTO-DEL-SERVIDOR" } },
});

const RUTAS: Rutas = {
  "GET /local/settings": [{ cuerpo: { settings: { end_customer_extra_fields: [{ key: "obra", label: "Obra social" }] } } }],
  "GET /clientes": [LISTA(ANA, BETO)],
  "GET /clientes/c-1": [{ cuerpo: FICHA_ANA }],
  "GET /clientes/c-2": [{ cuerpo: { ...VISITAS_DE_FICHA, ...BETO, extra_data: {} } }],
  "GET /packs": [{ cuerpo: { packs: [], limite: 200, offset: 0 } }],
  "GET /servicios": [{ cuerpo: [SERVICIO] }],
};

/** Una respuesta que no llega hasta que el test la suelta. */
function retenida(respuesta: RespuestaFalsa) {
  let soltar: () => void = () => undefined;
  const compuerta = new Promise<void>((res) => {
    soltar = res;
  });
  return { manejador: async () => compuerta.then(() => respuesta), soltar: () => soltar() };
}

function montar(rutas: Rutas = {}) {
  const backend = instalarClientes({ ...RUTAS, ...rutas });
  const u = userEvent.setup();
  montarPantalla(<PaginaClientes />);
  return { backend, u };
}

const boton = (nombre: string) => screen.findByRole("button", { name: nombre });
const hojaAbierta = () => screen.getByRole("dialog");
const velo = () => hojaAbierta().parentElement as HTMLElement;
const pregunta = () => screen.queryByRole("alertdialog");

async function abrirFicha(u: Usuario) {
  await u.click(await boton("Ver Ana Pérez"));
  await screen.findByText("OSDE");
  await boton("Asignar pack");
}

interface Formulario {
  nombre: string;
  abrir: string;
  cerrar: string;
  ficha: boolean;
  /** Los campos que se pueden tocar, uno por uno: cada uno alcanza para que haya cambios. */
  campos: [etiqueta: string, valor: string][];
}

const FORMULARIOS: Formulario[] = [
  {
    nombre: "Nuevo cliente",
    abrir: "Nuevo cliente",
    cerrar: "Cancelar",
    ficha: false,
    campos: [["Teléfono", "1"], ["Email", "a@b.co"], ["Nombre", "Zoe"], ["Obra social", "Galeno"]],
  },
  {
    nombre: "Editar cliente",
    abrir: "Editar",
    cerrar: "Cancelar",
    ficha: true,
    campos: [["Teléfono", "9"], ["Email", "m"], ["Nombre", "s"], ["Obra social", "2"]],
  },
  {
    nombre: "Asignar pack",
    abrir: "Asignar pack",
    cerrar: "Volver",
    ficha: true,
    campos: [["Servicio", "s-1"], ["Cantidad de sesiones", "5"], ["Vence (opcional)", "2030-06-30T10:00"]],
  },
];

async function abrirFormulario(u: Usuario, f: Formulario) {
  if (f.ficha) await abrirFicha(u);
  const origen = await boton(f.abrir);
  await u.click(origen);
  if (f.abrir !== "Asignar pack") await screen.findByLabelText("Obra social");
  return origen;
}

async function tocar(u: Usuario, [etiqueta, valor]: [string, string]) {
  const campo = within(hojaAbierta()).getByLabelText(etiqueta);
  if (campo instanceof HTMLSelectElement) await u.selectOptions(campo, valor);
  else await u.type(campo, valor);
  return campo as HTMLInputElement;
}

const SALIDAS: [string, (u: Usuario, f: Formulario) => Promise<void>][] = [
  ["el botón", async (u, f) => u.click(within(hojaAbierta()).getByRole("button", { name: f.cerrar }))],
  ["Escape", async (u) => u.keyboard("{Escape}")],
  ["el velo", async (u) => u.click(velo())],
];

const cerrarPestana = () => {
  const evento = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(evento);
  return evento.defaultPrevented;
};

describe.each(FORMULARIOS)("cambios sin guardar: $nombre", (f) => {
  it.each(SALIDAS)("sin cambios, con %s se cierra sin preguntar y el foco vuelve a lo que la abrió", async (_n, salir) => {
    const { u } = montar();
    const origen = await abrirFormulario(u, f);
    expect(cerrarPestana()).toBe(false);
    await salir(u, f);
    expect(pregunta()).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(origen).toHaveFocus();
  });

  it.each(SALIDAS)("con cambios, %s pregunta; se puede seguir o salir sin guardar", async (_n, salir) => {
    const { backend, u } = montar();
    const origen = await abrirFormulario(u, f);
    const campo = await tocar(u, f.campos[0]!);
    const escrito = campo.value;

    await salir(u, f);
    expect(pregunta()).toHaveAccessibleName("Tenés cambios sin guardar.");
    expect(screen.getByRole("button", { name: "Seguir editando" })).toHaveFocus();
    // Escape sobre la pregunta la cierra a ella sola: la hoja sigue y no vuelve a preguntar.
    await u.keyboard("{Escape}");
    expect(pregunta()).not.toBeInTheDocument();
    expect(campo).toHaveValue(campo.type === "number" ? Number(escrito) : escrito);
    expect(hojaAbierta()).toContainElement(document.activeElement as HTMLElement);

    await salir(u, f);
    await u.click(screen.getByRole("button", { name: "Seguir editando" }));
    expect(hojaAbierta()).toContainElement(document.activeElement as HTMLElement);

    await salir(u, f);
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(pregunta()).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(origen).toHaveFocus();
    expect(backend.llamadas.filter((l) => !l.clave.startsWith("GET "))).toEqual([]);
    expect(cerrarPestana()).toBe(false);
  });

  it("cada campo cuenta, y una salida del panel o cerrar la pestaña también preguntan", async () => {
    const { u } = montar();
    await abrirFormulario(u, f);
    for (const dato of f.campos) {
      await tocar(u, dato);
      expect(cerrarPestana()).toBe(true);
      await u.click(within(hojaAbierta()).getByRole("button", { name: f.cerrar }));
      await u.click(screen.getByRole("button", { name: "Salir igual" }));
      await u.click(await boton(f.abrir));
      expect(cerrarPestana()).toBe(false);
    }
    await tocar(u, f.campos[0]!);
    const salir = vi.fn();
    act(() => pedirSalida(salir));
    expect(pregunta()).toBeInTheDocument();
    expect(salir).not.toHaveBeenCalled();
  });
});

describe("cambios sin guardar: lo que no es un cambio", () => {
  it("escribir y volver a lo guardado, o agregar espacios, no pregunta", async () => {
    const { u } = montar();
    await abrirFormulario(u, FORMULARIOS[1]!);
    const hoja = within(hojaAbierta());
    await u.type(hoja.getByLabelText("Nombre"), "x{Backspace}  ");
    await u.type(hoja.getByLabelText("Obra social"), " ");
    expect(cerrarPestana()).toBe(false);
    await u.keyboard("{Escape}");
    expect(pregunta()).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("tras guardar no queda ninguna pregunta pendiente", async () => {
    const { u } = montar({ "PATCH /clientes/c-1": [{ cuerpo: { ...ANA, name: "Ana", extra_data: {} } }] });
    await abrirFormulario(u, FORMULARIOS[1]!);
    await u.clear(screen.getByLabelText("Nombre"));
    await u.type(screen.getByLabelText("Nombre"), "Ana");
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(cerrarPestana()).toBe(false);
  });

  it("Atrás con lo escrito vuelve sobre sus pasos y pregunta", async () => {
    window.history.replaceState({ idx: 0 }, "", "/antes");
    window.history.pushState({ idx: 1 }, "", "/clientes");
    instalarClientes(RUTAS);
    const u = userEvent.setup();
    render(
      <BrowserRouter>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <Routes>
              <Route path="/clientes" element={<PaginaClientes />} />
              <Route path="/antes" element={<p>La pantalla de antes</p>} />
            </Routes>
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </BrowserRouter>,
    );
    await u.click(await boton("Nuevo cliente"));
    await u.type(screen.getByLabelText("Teléfono"), "11");
    window.history.back();
    await screen.findByRole("alertdialog");
    await u.click(screen.getByRole("button", { name: "Seguir editando" }));
    expect(screen.getByLabelText("Teléfono")).toHaveValue("11");
    await waitFor(() => expect(window.location.pathname).toBe("/clientes"));
    window.history.back();
    await u.click(await screen.findByRole("button", { name: "Salir igual" }));
    expect(await screen.findByText("La pantalla de antes")).toBeInTheDocument();
  });

  it("un enlace a otra pantalla pregunta antes de irse", async () => {
    instalarClientes(RUTAS);
    const u = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/clientes"]}>
        <ProveedorSesion>
          <ProveedorReautenticacion>
            <Link to="/otra">Ir a otra</Link>
            <Routes>
              <Route path="/clientes" element={<PaginaClientes />} />
              <Route path="/otra" element={<p>Otra pantalla</p>} />
            </Routes>
          </ProveedorReautenticacion>
        </ProveedorSesion>
      </MemoryRouter>,
    );
    await u.click(await boton("Nuevo cliente"));
    await u.type(screen.getByLabelText("Nombre"), "Zoe");
    await u.click(screen.getByRole("link", { name: "Ir a otra" }));
    expect(screen.queryByText("Otra pantalla")).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(screen.getByText("Otra pantalla")).toBeInTheDocument();
  });

  it("el enlace al cliente existente pregunta, y Seguir editando conserva el formulario", async () => {
    const { u } = montar({
      "POST /clientes": [{ status: 409, cuerpo: { detail: { codigo: "cliente_duplicado", mensaje: "x", cliente_id: "c-2" } } }],
    });
    await abrirFormulario(u, FORMULARIOS[0]!);
    await tocar(u, ["Teléfono", "1"]);
    await tocar(u, ["Nombre", "Zoe"]);
    await u.click(screen.getByRole("button", { name: "Guardar" }));
    await u.click(await screen.findByRole("link", { name: "Ver el cliente existente" }));
    await u.click(screen.getByRole("button", { name: "Seguir editando" }));
    expect(screen.getByLabelText("Nombre")).toHaveValue("Zoe");
    expect(screen.queryByRole("region", { name: "Detalle del cliente" })).not.toBeInTheDocument();
  });
});

/** Cada hoja de Clientes con un pedido en curso. */
const EN_CURSO: {
  nombre: string;
  ruta: string;
  cerrar: string;
  espera: string;
  llegar: (u: Usuario) => Promise<void>;
}[] = [
  {
    nombre: "Nuevo cliente",
    ruta: "POST /clientes",
    cerrar: "Cancelar",
    espera: "Guardando…",
    llegar: async (u) => {
      await abrirFormulario(u, FORMULARIOS[0]!);
      await tocar(u, ["Teléfono", "1"]);
      await tocar(u, ["Nombre", "Zoe"]);
      await u.click(screen.getByRole("button", { name: "Guardar" }));
    },
  },
  {
    nombre: "Editar cliente",
    ruta: "PATCH /clientes/c-1",
    cerrar: "Cancelar",
    espera: "Guardando…",
    llegar: async (u) => {
      await abrirFormulario(u, FORMULARIOS[1]!);
      await tocar(u, ["Nombre", "s"]);
      await u.click(screen.getByRole("button", { name: "Guardar" }));
    },
  },
  {
    nombre: "Asignar pack",
    ruta: "POST /packs",
    cerrar: "Volver",
    espera: "Guardando…",
    llegar: async (u) => {
      await abrirFormulario(u, FORMULARIOS[2]!);
      await tocar(u, ["Servicio", "s-1"]);
      await tocar(u, ["Cantidad de sesiones", "5"]);
      await u.click(within(hojaAbierta()).getByRole("button", { name: "Asignar pack" }));
    },
  },
  {
    nombre: "Anonimizar",
    ruta: "POST /clientes/c-1/anonimizar",
    cerrar: "Volver",
    espera: "Anonimizando…",
    llegar: async (u) => {
      await abrirFicha(u);
      await u.click(await boton("Anonimizar ficha"));
      await tocar(u, ["Escribí ANONIMIZAR para confirmar", "ANONIMIZAR"]);
      await u.click(within(hojaAbierta()).getByRole("button", { name: "Anonimizar ficha" }));
    },
  },
  {
    nombre: "Unir",
    ruta: "POST /clientes/c-1/unir",
    cerrar: "Volver",
    espera: "Uniendo…",
    llegar: async (u) => {
      await abrirFicha(u);
      await elegirBeto(u);
      await u.click(within(hojaAbierta()).getByRole("button", { name: "Unir fichas" }));
    },
  },
];

async function elegirBeto(u: Usuario) {
  await u.click(await boton("Unir con otra ficha"));
  await u.click(within(hojaAbierta()).getByRole("button", { name: "Buscar ficha" }));
  await u.click(await screen.findByRole("button", { name: "Elegir a Beto Gómez" }));
}

describe.each(EN_CURSO)("hoja con un pedido en curso: $nombre", (caso) => {
  it("no se cierra, no reenvía y el foco no sale de la hoja", async () => {
    const envio = retenida(falla(500, "error_interno"));
    const { backend, u } = montar({ [caso.ruta]: envio.manejador });
    await caso.llegar(u);
    const hoja = hojaAbierta();
    const enEspera = within(hoja).getByRole("button", { name: caso.espera });
    expect(enEspera).toBeDisabled();
    const cerrar = within(hoja).getByRole("button", { name: caso.cerrar });
    expect(cerrar).toBeDisabled();
    expect(hoja).toContainElement(document.activeElement as HTMLElement);

    await u.click(enEspera);
    await u.click(cerrar);
    await u.keyboard("{Escape}");
    await u.click(velo());
    for (const vuelta of [false, false, false, true]) {
      await u.tab({ shift: vuelta });
      expect(hoja).toContainElement(document.activeElement as HTMLElement);
    }
    expect(hoja).toBeInTheDocument();
    expect(pregunta()).not.toBeInTheDocument();
    expect(backend.cuantas(caso.ruta)).toBe(1);

    await act(async () => envio.soltar());
    await within(hoja).findByRole("alert");
    expect(within(hoja).getByRole("button", { name: caso.cerrar })).toBeEnabled();
  });
});

describe("foco al cerrar", () => {
  it("si lo que abrió la hoja ya no está, va a un lugar que sigue", async () => {
    const { u } = montar({ "GET /clientes": [LISTA()] });
    const origen = await boton("Nuevo cliente");
    await u.click(origen);
    origen.remove();
    await u.keyboard("{Escape}");
    expect(screen.getByRole("searchbox")).toHaveFocus();
  });
});

describe("unir y anonimizar sin confirmación", () => {
  const caida = () => Promise.reject(new TypeError("Failed to fetch"));
  const UNION_DUDOSA =
    "No pudimos confirmar si las fichas se unieron. Revisá la ficha y la lista antes de probar de nuevo.";
  const ANONIMIZAR_DUDOSO =
    "No pudimos confirmar si la ficha se anonimizó. Revisá la lista antes de probar de nuevo.";

  async function intentarAnonimizar(u: Usuario) {
    await u.click(await boton("Anonimizar ficha"));
    await tocar(u, ["Escribí ANONIMIZAR para confirmar", "ANONIMIZAR"]);
    await u.click(within(hojaAbierta()).getByRole("button", { name: "Anonimizar ficha" }));
    return within(hojaAbierta()).findByRole("alert");
  }
  async function intentarUnir(u: Usuario) {
    await elegirBeto(u);
    await u.click(within(hojaAbierta()).getByRole("button", { name: "Unir fichas" }));
    return within(hojaAbierta()).findByRole("alert");
  }

  it.each([
    ["anonimizar", "POST /clientes/c-1/anonimizar", intentarAnonimizar, ANONIMIZAR_DUDOSO],
    ["unir", "POST /clientes/c-1/unir", intentarUnir, UNION_DUDOSA],
  ])("%s: al cerrar la hoja vuelve a pedir la ficha, los packs y la lista", async (_n, ruta, intentar, texto) => {
    const { backend, u } = montar({ [ruta]: caida });
    await abrirFicha(u);
    expect((await intentar(u)).textContent).toBe(texto);
    const antes = ["GET /clientes/c-1", "GET /packs", "GET /clientes"].map((c) => backend.cuantas(c));
    await u.click(within(hojaAbierta()).getByRole("button", { name: "Volver" }));
    await waitFor(() => {
      ["GET /clientes/c-1", "GET /packs", "GET /clientes"].forEach((c, i) =>
        expect(backend.cuantas(c)).toBeGreaterThan(antes[i]!),
      );
    });
  });

  it("si la anonimización se había aplicado, al cerrar la ficha lo muestra y el foco no se pierde", async () => {
    const anonimizada = { ...FICHA_ANA, name: null, phone: null, email: null, sin_cliente_identificable: true };
    const { u } = montar({
      "GET /clientes/c-1": [{ cuerpo: FICHA_ANA }, { cuerpo: anonimizada }],
      "POST /clientes/c-1/anonimizar": caida,
    });
    await abrirFicha(u);
    await intentarAnonimizar(u);
    await u.keyboard("{Escape}");
    expect(await screen.findByRole("heading", { name: "Cliente anonimizado" })).toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
  });

  it("reintentar la unión ya aplicada muestra el motivo del servidor, y cerrar igual vuelve a pedir", async () => {
    let intentos = 0;
    const { backend, u } = montar({
      "POST /clientes/c-1/unir": () => (intentos++ === 0 ? falla(503, "x") : falla(409, "cliente_anonimizado")),
    });
    await abrirFicha(u);
    expect((await intentarUnir(u)).textContent).toBe(UNION_DUDOSA);
    await u.click(within(hojaAbierta()).getByRole("button", { name: "Unir fichas" }));
    expect(await within(hojaAbierta()).findByText("Una de las fichas ya fue anonimizada y no se puede unir.")).toBeInTheDocument();
    const antes = backend.cuantas("GET /clientes/c-1");
    await u.keyboard("{Escape}");
    await waitFor(() => expect(backend.cuantas("GET /clientes/c-1")).toBeGreaterThan(antes));
  });

  it.each([
    ["anonimizar", "POST /clientes/c-1/anonimizar", intentarAnonimizar, falla(409, "otro"), "TEXTO-DEL-SERVIDOR"],
    ["unir", "POST /clientes/c-1/unir", intentarUnir, falla(409, "canal_en_conflicto"), "cuenta distinta del mismo canal"],
  ])("%s: un rechazo conserva su motivo y al cerrar no vuelve a pedir nada", async (_n, ruta, intentar, rechazo, texto) => {
    const { backend, u } = montar({ [ruta]: [rechazo] });
    await abrirFicha(u);
    expect(await intentar(u)).toHaveTextContent(texto);
    const antes = backend.cuantas("GET /clientes/c-1");
    await u.keyboard("{Escape}");
    await act(async () => undefined);
    expect(backend.cuantas("GET /clientes/c-1")).toBe(antes);
  });
});

describe("unir: respuestas tardías de una búsqueda abandonada", () => {
  it.each([
    ["resultados", LISTA(ANA, BETO)],
    ["un error", falla(500, "x")],
  ])("%s que llegan tarde no aparecen al volver a abrir", async (_n, respuesta) => {
    const envio = retenida(respuesta);
    let pedidos = 0;
    const { u } = montar({ "GET /clientes": () => (pedidos++ === 0 ? LISTA(ANA) : envio.manejador()) });
    await abrirFicha(u);
    await u.click(await boton("Unir con otra ficha"));
    await u.click(within(hojaAbierta()).getByRole("button", { name: "Buscar ficha" }));
    await u.keyboard("{Escape}");
    await u.click(await boton("Unir con otra ficha"));
    expect(within(hojaAbierta()).getByRole("button", { name: "Buscar ficha" })).toBeEnabled();
    await act(async () => envio.soltar());
    await act(() => new Promise((r) => setTimeout(r, 20)));
    expect(within(hojaAbierta()).queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Elegir a Beto Gómez" })).not.toBeInTheDocument();
  });
});

describe("talones de la ficha", () => {
  const css = readFileSync(join(import.meta.dirname, "clientes.css"), "utf8");

  it("el próximo turno es un talón compartido y la hoja y el talón propios ya no existen", async () => {
    const { u } = montar({
      "GET /clientes/c-1": [{ cuerpo: { ...FICHA_ANA, proximo_turno: "2030-06-30T13:00:00Z" } }],
    });
    await abrirFicha(u);
    const proximo = screen.getByRole("region", { name: "Próximo turno" });
    expect(proximo.querySelector("article")).toHaveClass("ui-talon", "clientes-proximo");
    // Dos clases: con una sola, el orden en que se cargan las hojas de estilo decidiría el fondo.
    expect(css).toContain(".ui-talon.clientes-proximo");
    expect(css).not.toMatch(/clientes-talon(?!es)|clientes-velo|clientes-hoja/);
  });
});

describe("campos extra: datos de salud", () => {
  it("el formulario avisa junto a cada campo extra", async () => {
    const { u } = montar();
    await u.click(await boton("Nuevo cliente"));
    expect(await screen.findByLabelText("Obra social")).toHaveAccessibleDescription(
      "No deben cargarse datos de salud ni otros sensibles.",
    );
    expect(screen.getAllByText("No deben cargarse datos de salud ni otros sensibles.")).toHaveLength(1);
  });

  it("sin campos extra no hay aviso", async () => {
    const { u } = montar({ "GET /local/settings": [{ cuerpo: { settings: { end_customer_extra_fields: [] } } }] });
    await u.click(await boton("Nuevo cliente"));
    await screen.findByLabelText("Nombre");
    expect(screen.queryByText(/datos de salud/)).not.toBeInTheDocument();
  });
});
