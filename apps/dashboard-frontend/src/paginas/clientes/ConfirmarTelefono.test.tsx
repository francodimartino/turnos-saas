import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sesionDe } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { instalarClientes, VISITAS_DE_FICHA, VISITAS_DE_FILA } from "./datosDePrueba";
import { PaginaClientes } from "./PaginaClientes";

afterEach(() => vi.unstubAllGlobals());

const ID_OTRA = "11111111-1111-4111-8111-111111111111";
const BASE = {
  ...VISITAS_DE_FILA,
  channel: "web",
  deleted_at: null,
  created_at: "2026-01-01T10:00:00Z",
  sin_cliente_identificable: false,
  email: null,
  canales: [],
};
const ANA = { ...BASE, id: "c-1", name: "Ana Inventada", phone: "+5491100000001", telefono_sin_comprobar: true };
const OTRA = { ...BASE, id: ID_OTRA, name: "Beto Inventado", phone: "+5491100000002", telefono_sin_comprobar: false };
const ficha = (c: object) => ({ cuerpo: { ...c, extra_data: {}, ...VISITAS_DE_FICHA } });
const rechazo = (status: number, codigo: string, extra: object = {}) => () => ({
  status,
  cuerpo: { detail: { codigo, mensaje: "TEXTO-DEL-SERVIDOR", ...extra } },
});
const CONFIRMAR = "POST /clientes/c-1/telefono/confirmar";
type Rutas = Parameters<typeof instalarClientes>[0];

async function abrirFicha(rutas: Rutas = {}) {
  const backend = instalarClientes({
    "GET /clientes": [{ cuerpo: { clientes: [ANA], limite: 50, offset: 0 } }],
    "GET /clientes/c-1": [ficha(ANA)],
    [CONFIRMAR]: () => ({ cuerpo: { ...ANA, telefono_sin_comprobar: false, extra_data: {} } }),
    ...rutas,
  });
  const u = userEvent.setup();
  montarPantalla(<PaginaClientes />);
  await u.click(await screen.findByRole("button", { name: "Ver Ana Inventada" }));
  await screen.findByRole("heading", { name: "Ana Inventada" });
  return { backend, u };
}

const boton = () => screen.queryByRole("button", { name: "Es su teléfono" });
const pregunta = () => screen.findByRole("alertdialog", { name: "¿Este teléfono es de Ana Inventada?" });

async function preguntar(u: ReturnType<typeof userEvent.setup>) {
  await u.click(screen.getByRole("button", { name: "Es su teléfono" }));
  return pregunta();
}

async function confirmar(u: ReturnType<typeof userEvent.setup>) {
  const hoja = await preguntar(u);
  await u.click(within(hoja).getByRole("button", { name: "Sí, es suyo" }));
}

describe("teléfono sin comprobar", () => {
  it("la ficha lo marca y ofrece confirmarlo", async () => {
    await abrirFicha();
    expect(screen.getByText("Sin comprobar")).toBeInTheDocument();
    expect(boton()).toBeInTheDocument();
  });

  it("con el teléfono comprobado no hay etiqueta ni botón", async () => {
    await abrirFicha({ "GET /clientes/c-1": [ficha({ ...ANA, telefono_sin_comprobar: false })] });
    expect(screen.queryByText("Sin comprobar")).not.toBeInTheDocument();
    expect(boton()).not.toBeInTheDocument();
  });

  it("sin permiso para editar clientes se ve la etiqueta pero no el botón", async () => {
    await abrirFicha({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })] });
    expect(screen.getByText("Sin comprobar")).toBeInTheDocument();
    expect(boton()).not.toBeInTheDocument();
  });

  it("la pregunta muestra el número y Volver no manda nada y devuelve el foco", async () => {
    const { backend, u } = await abrirFicha();
    const hoja = await preguntar(u);
    expect(within(hoja).getByText("+54 9 11 0000-0001")).toBeInTheDocument();
    expect(hoja).toHaveTextContent(
      "El bot de Telegram va a reconocer a Ana Inventada con este número y no va a crear otra ficha. Confirmalo solo si estás seguro.",
    );
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    expect(backend.cuantas(CONFIRMAR)).toBe(0);
    expect(boton()).toHaveFocus();
  });

  it("al confirmar manda el número que se vio, saca la marca y lo avisa con el foco", async () => {
    const { backend, u } = await abrirFicha({
      "GET /clientes/c-1": [ficha(ANA), ficha({ ...ANA, telefono_sin_comprobar: false })],
    });
    await confirmar(u);
    const aviso = await screen.findByText("Listo, quedó confirmado.");
    expect(aviso).toHaveFocus();
    expect(backend.llamadas.find((l) => l.clave === CONFIRMAR)?.cuerpo).toEqual({ telefono: "+5491100000001" });
    expect(screen.queryByText("Sin comprobar")).not.toBeInTheDocument();
    expect(boton()).not.toBeInTheDocument();
  });

  it("un doble click manda un solo pedido y mientras tanto dice Confirmando", async () => {
    let soltar!: (r: { cuerpo: unknown }) => void;
    const { backend, u } = await abrirFicha({
      [CONFIRMAR]: () => new Promise<{ cuerpo: unknown }>((r) => (soltar = r)),
    });
    const hoja = await preguntar(u);
    await u.dblClick(within(hoja).getByRole("button", { name: "Sí, es suyo" }));
    expect(within(hoja).getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(backend.cuantas(CONFIRMAR)).toBe(1);
    expect(document.activeElement).not.toBe(document.body);
    await act(async () => soltar({ cuerpo: { ...ANA, telefono_sin_comprobar: false, extra_data: {} } }));
    await screen.findByText("Listo, quedó confirmado.");
  });

  it("si el número cambió mientras tanto, lo dice y vuelve a pedir la ficha", async () => {
    const { backend, u } = await abrirFicha({
      "GET /clientes/c-1": [ficha(ANA), ficha({ ...ANA, phone: "+5491100000009" })],
      [CONFIRMAR]: rechazo(409, "telefono_cambiado"),
    });
    await confirmar(u);
    const aviso = await screen.findByText("El teléfono de esta ficha cambió. Revisalo antes de confirmarlo.");
    expect(aviso).toHaveFocus();
    await screen.findByText("+54 9 11 0000-0009");
    expect(backend.cuantas("GET /clientes/c-1")).toBe(2);
    expect(screen.queryByText("TEXTO-DEL-SERVIDOR")).not.toBeInTheDocument();
  });

  it("un rechazo deja la pregunta abierta para reintentar", async () => {
    const { backend, u } = await abrirFicha({ [CONFIRMAR]: rechazo(429, "demasiados_pedidos") });
    await confirmar(u);
    const hoja = await pregunta();
    expect(within(hoja).getByRole("alert")).toHaveTextContent("No pudimos confirmarlo. El teléfono sigue sin comprobar.");
    await u.click(within(hoja).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(backend.cuantas(CONFIRMAR)).toBe(2));
    expect(screen.queryByText("TEXTO-DEL-SERVIDOR")).not.toBeInTheDocument();
  });

  it("sin respuesta no se sabe si quedó: ofrece mirar y no repite el pedido", async () => {
    const { backend, u } = await abrirFicha({ [CONFIRMAR]: rechazo(503, "no_disponible") });
    await confirmar(u);
    await u.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(backend.cuantas(CONFIRMAR)).toBe(1);
    expect(document.activeElement).not.toBe(document.body);
  });
});

describe("el número ya está en otra ficha", () => {
  const duplicado = (extra: object) => rechazo(409, "cliente_duplicado", extra);

  it("dice en cuál y al pedir unir abre «¿Cuál ficha queda?» con las dos puestas, sin unir solo", async () => {
    const { backend, u } = await abrirFicha({
      [CONFIRMAR]: duplicado({ cliente_id: ID_OTRA, cliente_nombre: "Beto Inventado" }),
      [`GET /clientes/${ID_OTRA}`]: [ficha(OTRA)],
    });
    await confirmar(u);
    const hoja = await screen.findByRole("alertdialog", { name: "Ese teléfono ya está en otra ficha." });
    expect(hoja).toHaveTextContent("+54 9 11 0000-0001 figura en la ficha de Beto Inventado.");
    expect(hoja).toHaveTextContent("Si son la misma persona, uní las dos fichas.");
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    const union = await screen.findByRole("dialog", { name: "¿Cuál ficha queda?" });
    expect(within(union).getByRole("radio", { name: /Ana Inventada/ })).toBeChecked();
    expect(within(union).getByRole("radio", { name: /Beto Inventado/ })).toBeInTheDocument();
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(0);
    await u.click(within(union).getByRole("button", { name: "Volver" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(boton()).toHaveFocus();
  });

  it("al unir, si queda la ficha abierta y sigue sin comprobar, el botón sigue ahí", async () => {
    const { backend, u } = await abrirFicha({
      [CONFIRMAR]: duplicado({ cliente_id: ID_OTRA, cliente_nombre: "Beto Inventado" }),
      [`GET /clientes/${ID_OTRA}`]: [ficha(OTRA)],
      "POST /clientes/c-1/unir": () => ({
        cuerpo: { cliente: { ...ANA, extra_data: {} }, movidos: { turnos: 0, packs: 0, canales: 0, avisos: 0 } },
      }),
    });
    await confirmar(u);
    await u.click(await screen.findByRole("button", { name: "Unir fichas" }));
    const union = await screen.findByRole("dialog", { name: "¿Cuál ficha queda?" });
    await u.click(within(union).getByRole("button", { name: "Unir fichas" }));
    await screen.findByText("Las fichas se unieron. La otra ficha quedó anonimizada.");
    expect(backend.llamadas.find((l) => l.clave === "POST /clientes/c-1/unir")?.cuerpo).toEqual({
      absorber_id: ID_OTRA,
    });
    await waitFor(() => expect(boton()).toBeInTheDocument());
  });

  it("sin el nombre (no puede ver clientes) no lo inventa y unir abre el buscador", async () => {
    const { u } = await abrirFicha({ [CONFIRMAR]: duplicado({ cliente_id: ID_OTRA }) });
    await confirmar(u);
    const hoja = await screen.findByRole("alertdialog", { name: "Ese teléfono ya está en otra ficha." });
    expect(hoja).toHaveTextContent("+54 9 11 0000-0001 figura en otra ficha.");
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    const union = await screen.findByRole("dialog", { name: "¿Con cuál la unís?" });
    expect(within(union).getByRole("search")).toBeInTheDocument();
  });

  it("si la otra ficha no se puede leer, abre el buscador", async () => {
    const { u } = await abrirFicha({
      [CONFIRMAR]: duplicado({ cliente_id: ID_OTRA, cliente_nombre: "Beto Inventado" }),
      [`GET /clientes/${ID_OTRA}`]: rechazo(404, "cliente_no_encontrado"),
    });
    await confirmar(u);
    await u.click(await screen.findByRole("button", { name: "Unir fichas" }));
    await screen.findByRole("dialog", { name: "¿Con cuál la unís?" });
  });

  it("Volver deja todo como estaba", async () => {
    const { u } = await abrirFicha({ [CONFIRMAR]: duplicado({ cliente_id: ID_OTRA }) });
    await confirmar(u);
    const hoja = await screen.findByRole("alertdialog", { name: "Ese teléfono ya está en otra ficha." });
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(screen.getByText("Sin comprobar")).toBeInTheDocument();
    expect(boton()).toHaveFocus();
  });
});
