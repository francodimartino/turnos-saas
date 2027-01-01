import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sesionDe } from "../../test/falsoBackend";
import { conAncho } from "../../test/medios";
import { montarConSesion } from "../../test/montar";
import { instalarClientes, VISITAS_DE_FICHA, VISITAS_DE_FILA } from "./datosDePrueba";
import { PaginaClientes } from "./PaginaClientes";

/* Notas internas en la ficha. Datos inventados. */

afterEach(() => vi.unstubAllGlobals());

const FILA = {
  id: "c-1",
  name: "Lucía Inventada",
  phone: "+5491155500101",
  email: null,
  sin_cliente_identificable: false,
  deleted_at: null,
  created_at: "2026-10-01T12:00:00+00:00",
  canales: [],
  ...VISITAS_DE_FILA,
};
const ficha = (notas: string | null) => ({ cuerpo: { ...FILA, ...VISITAS_DE_FICHA, extra_data: {}, notas } });

async function abrir(rutas: Parameters<typeof instalarClientes>[0], ancho = 1366) {
  conAncho(ancho);
  const b = instalarClientes({ "GET /clientes": [{ cuerpo: { clientes: [FILA], limite: 50, offset: 0 } }], ...rutas });
  const usuario = userEvent.setup();
  montarConSesion(<PaginaClientes />);
  await usuario.click(await screen.findByRole("button", { name: /Lucía Inventada/ }));
  const detalle = await screen.findByRole("region", { name: "Detalle del cliente" });
  return { b, usuario, detalle };
}

describe("notas internas en la ficha", () => {
  it("quien no edita clientes las lee, sin campo", async () => {
    const { detalle } = await abrir({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })],
      "GET /clientes/c-1": [ficha(null)],
    });
    const notas = await within(detalle).findByRole("region", { name: "Notas internas" });
    expect(notas).toHaveTextContent("Sin notas.");
    expect(notas).toHaveTextContent("Solo las ve tu negocio.");
    expect(within(notas).queryByRole("textbox")).toBeNull();
  });

  it("se guardan al salir del campo", async () => {
    const { b, usuario, detalle } = await abrir({
      "GET /clientes/c-1": [ficha("Prefiere la tarde")],
      "PATCH /clientes/c-1": [{ cuerpo: {} }],
    });
    const campo = await within(detalle).findByRole("textbox", { name: "Notas internas" });
    await usuario.clear(campo);
    await usuario.tab();
    expect(await within(detalle).findByText("Guardado")).toBeInTheDocument();
    expect(b.llamadas.find((l) => l.clave === "PATCH /clientes/c-1")?.cuerpo).toEqual({ notas: null });
  });

  it.each([
    ["tocar un enlace a otra pantalla", () => userEvent.click(screen.getByRole("link", { name: "Otra pantalla" }))],
    ["cerrar la pestaña", () => Promise.resolve(window.dispatchEvent(new Event("beforeunload", { cancelable: true })))],
  ])("con una nota a medio escribir, %s no la pierde en silencio", async (salida, salir) => {
    const enlace = document.body.appendChild(Object.assign(document.createElement("a"), { href: "/otra" }));
    enlace.textContent = "Otra pantalla";
    // El guardado al salir del campo no llega: lo escrito sigue sin guardar.
    const { detalle } = await abrir({
      "GET /clientes/c-1": [ficha("Prefiere la tarde")],
      "PATCH /clientes/c-1": () => new Promise<never>(() => undefined),
    });
    const campo = await within(detalle).findByRole("textbox", { name: "Notas internas" });
    await userEvent.type(campo, "!");
    const resultado = await salir();
    if (salida === "cerrar la pestaña") expect(resultado).toBe(false);
    else expect(screen.getByRole("alertdialog", { name: "Tenés cambios sin guardar." })).toBeInTheDocument();
    expect(campo).toHaveValue("Prefiere la tarde!");
    enlace.remove();
  });

  it("con un choque, '‹ Clientes' pregunta antes de descartar lo escrito", async () => {
    let lecturas = 0;
    const { b, usuario, detalle } = await abrir({
      "GET /clientes/c-1": () => ficha(++lecturas === 1 ? "Prefiere la tarde" : "Lo de otra persona"),
    });
    await usuario.type(await within(detalle).findByRole("textbox", { name: "Notas internas" }), "!");
    await usuario.tab();
    expect(await within(detalle).findByRole("alert")).toHaveTextContent("Alguien cambió esta nota mientras la editabas.");
    await usuario.click(within(detalle).getByRole("button", { name: "‹ Clientes" }));
    const pregunta = screen.getByRole("alertdialog", { name: "¿Salir sin guardar tu nota?" });
    await usuario.click(within(pregunta).getByRole("button", { name: "Sí, salir" }));
    expect(screen.queryByRole("region", { name: "Detalle del cliente" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it.each([1366, 390])("con el guardado en vuelo, '‹ Clientes' no cierra la ficha y el choque queda a la vista (%i px)", async (ancho) => {
    let lecturas = 0;
    let soltar: () => void = () => undefined;
    const retenida = new Promise<ReturnType<typeof ficha>>((ok) => (soltar = () => ok(ficha("Lo de otra persona"))));
    const { b, usuario } = await abrir({ "GET /clientes/c-1": () => (++lecturas === 1 ? ficha("Prefiere la tarde") : retenida) }, ancho);
    await usuario.type(await screen.findByRole("textbox", { name: "Notas internas" }), "!");
    await usuario.click(screen.getByRole("button", { name: "‹ Clientes" }));
    expect(screen.getByRole("textbox", { name: "Notas internas" })).toHaveValue("Prefiere la tarde!");
    await act(async () => soltar());
    expect(await screen.findByRole("textbox", { name: "Lo tuyo, sin guardar" })).toHaveValue("Prefiere la tarde!");
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it("si falla al guardar mientras se quería cerrar, la ficha se queda y lo dice", async () => {
    let soltar: () => void = () => undefined;
    const retenida = new Promise<{ status: number }>((ok) => (soltar = () => ok({ status: 500 })));
    const { usuario, detalle } = await abrir({
      "GET /clientes/c-1": [ficha("Prefiere la tarde")],
      "PATCH /clientes/c-1": () => retenida,
    });
    await usuario.type(await within(detalle).findByRole("textbox", { name: "Notas internas" }), "!");
    await usuario.click(within(detalle).getByRole("button", { name: "‹ Clientes" }));
    soltar();
    expect(await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." })).toBeInTheDocument();
    expect(within(detalle).getByRole("textbox", { name: "Notas internas" })).toHaveValue("Prefiere la tarde!");
  });
});

describe("notas internas: datos de salud", () => {
  it("el campo avisa que no se carguen datos de salud", async () => {
    const { detalle } = await abrir({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
      "GET /clientes/c-1": [ficha(null)],
    });
    expect(await within(detalle).findByRole("textbox", { name: "Notas internas" })).toHaveAccessibleDescription(
      "Solo las ve tu negocio. No deben cargarse datos de salud ni otros sensibles.",
    );
  });
});
