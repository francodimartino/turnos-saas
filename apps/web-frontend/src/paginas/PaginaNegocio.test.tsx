import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { asentar, huecosDePrueba, instalarBackend, negocioDePrueba, NO_DISPONIBLE, ORIGEN_API, retenida, type RespuestaFalsa } from "../test/falsoBackend";

function Ubicacion() {
  return <p data-testid="ubicacion">{useLocation().pathname}</p>;
}

function irA(ruta: string) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <App />
      <Ubicacion />
      <Link to="/otro-negocio">ir a otro negocio</Link>
    </MemoryRouter>,
  );
}

const ENCONTRADO: RespuestaFalsa = { cuerpo: negocioDePrueba() };

/** La página pide horarios apenas muestra el negocio. */
const SIN_HORARIOS = () => ({ cuerpo: huecosDePrueba([]) });

afterEach(() => {
  document.title = "";
});

describe("/<slug>: consulta al backend", () => {
  it("muestra cargando mientras espera y luego el nombre del negocio", async () => {
    const carga = retenida();
    instalarBackend({ "GET /negocios/barberia-del-centro": carga.manejar, "GET /negocios/barberia-del-centro/huecos": SIN_HORARIOS });
    irA("/barberia-del-centro");
    expect(screen.getByRole("status")).toHaveTextContent("Cargando");
    await carga.soltar(ENCONTRADO);
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Servicio: Corte de pelo" })).toBeInTheDocument();
    await waitFor(() => expect(document.title).toBe("Barbería del Centro — Agendemos"));
  });

  it("pide el negocio con la cookie de sesión del backend", async () => {
    const backend = instalarBackend({ "GET /negocios/barberia-del-centro": [ENCONTRADO], "GET /negocios/barberia-del-centro/huecos": SIN_HORARIOS });
    irA("/barberia-del-centro");
    await screen.findByRole("heading", { name: "Barbería del Centro" });
    expect(backend.cuantas("GET /negocios/barberia-del-centro")).toBe(1);
    expect(backend.llamadas[0]).toMatchObject({ url: `${ORIGEN_API}/negocios/barberia-del-centro`, credentials: "include" });
  });

  it("un 404 no_disponible muestra la página no disponible", async () => {
    instalarBackend({ "GET /negocios/barberia-del-centro": [NO_DISPONIBLE] });
    irA("/barberia-del-centro");
    expect(await screen.findByRole("heading", { name: "Esta página no está disponible" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ir al inicio" })).toHaveAttribute("href", "/");
  });

  it("un 404 con otro código (slug que no existe) también es no disponible", async () => {
    instalarBackend({ "GET /negocios/barberia-del-centro": [{ status: 404, cuerpo: { detail: { codigo: "no_encontrado", mensaje: "No existe." } } }] });
    irA("/barberia-del-centro");
    expect(await screen.findByRole("heading", { name: "Esta página no está disponible" })).toBeInTheDocument();
  });

  it("sin conexión muestra el error y Reintentar vuelve a pedir y muestra el negocio", async () => {
    const intentos = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: RequestInfo | URL) => {
        if (String(entrada).includes("/huecos")) return new Response(JSON.stringify(huecosDePrueba([])), { status: 200 });
        intentos();
        if (intentos.mock.calls.length === 1) throw new TypeError("Failed to fetch");
        return new Response(JSON.stringify(negocioDePrueba()), { status: 200 });
      }),
    );
    irA("/barberia-del-centro");
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    expect(screen.queryByText("Esta página no está disponible")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" })).toBeInTheDocument();
    expect(intentos).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["500 error_interno", { status: 500, cuerpo: { detail: { codigo: "error_interno", mensaje: "Error interno." } } }],
    ["503 base_no_disponible", { status: 503, cuerpo: { detail: { codigo: "base_no_disponible", mensaje: "Probá en unos segundos." } }, headers: { "Retry-After": "5" } }],
  ] satisfies [string, RespuestaFalsa][])("un %s ofrece reintentar y no dice que la página no existe", async (_nombre, respuesta) => {
    instalarBackend({ "GET /negocios/barberia-del-centro": [respuesta, ENCONTRADO] });
    irA("/barberia-del-centro");
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo salió mal de nuestro lado");
    expect(screen.queryByText("Esta página no está disponible")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" })).toBeInTheDocument();
  });

  it("una respuesta que no es JSON también ofrece reintentar", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>Bad Gateway</html>", { status: 502 })));
    irA("/barberia-del-centro");
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo salió mal de nuestro lado");
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeEnabled();
  });

  it("un nombre reservado o inválido no consulta al backend", () => {
    const backend = instalarBackend({});
    irA("/precios");
    expect(screen.getByRole("heading", { name: "No encontramos esta página" })).toBeInTheDocument();
    irA("/Barberia");
    expect(backend.llamadas).toHaveLength(0);
  });

  it("un slug de 101 caracteres no consulta al backend ni ofrece reintentar; uno de 100 sí consulta", async () => {
    const backend = instalarBackend({ [`GET /negocios/${"a".repeat(100)}`]: [NO_DISPONIBLE] });
    irA(`/${"a".repeat(101)}`);
    expect(screen.getByRole("heading", { name: "No encontramos esta página" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
    expect(backend.llamadas).toHaveLength(0);
    irA(`/${"a".repeat(100)}`);
    expect(await screen.findByRole("heading", { name: "Esta página no está disponible" })).toBeInTheDocument();
    expect(backend.llamadas).toHaveLength(1);
  });
});

describe("/<slug> anterior", () => {
  it("lleva al slug vigente (el navegador siguió el 301) y la dirección queda con el vigente", async () => {
    // fetch ya entrega la respuesta final del 301: el negocio con su slug vigente.
    const backend = instalarBackend({
      "GET /negocios/barberia-vieja": [{ cuerpo: negocioDePrueba({ slug: "barberia-nueva", nombre: "Barbería Nueva" }) }],
      "GET /negocios/barberia-nueva": [{ cuerpo: negocioDePrueba({ slug: "barberia-nueva", nombre: "Barbería Nueva" }) }],
    });
    irA("/barberia-vieja");
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería Nueva" })).toBeInTheDocument();
    expect(screen.getByTestId("ubicacion")).toHaveTextContent("/barberia-nueva");
    expect(backend.cuantas("GET /negocios/barberia-vieja")).toBe(1);
    expect(screen.queryByText("Esta página no está disponible")).not.toBeInTheDocument();
  });
});

describe("/<slug>: respuestas que llegan tarde", () => {
  it("la respuesta vieja de un slug no pisa a la del slug nuevo", async () => {
    const primero = retenida();
    instalarBackend({
      "GET /negocios/barberia-del-centro": primero.manejar,
      "GET /negocios/otro-negocio": [{ cuerpo: negocioDePrueba({ slug: "otro-negocio", nombre: "Otro Negocio" }) }],
    });
    irA("/barberia-del-centro");
    await userEvent.click(screen.getByRole("link", { name: "ir a otro negocio" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Otro Negocio" })).toBeInTheDocument();

    await primero.soltar({ cuerpo: negocioDePrueba() });
    await asentar();
    expect(screen.getByTestId("ubicacion")).toHaveTextContent("/otro-negocio");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Otro Negocio");
    expect(screen.queryByText("Barbería del Centro")).not.toBeInTheDocument();
  });

  it("un error tardío del slug anterior no pisa al negocio ya cargado", async () => {
    const primero = retenida();
    instalarBackend({
      "GET /negocios/barberia-del-centro": primero.manejar,
      "GET /negocios/otro-negocio": [{ cuerpo: negocioDePrueba({ slug: "otro-negocio", nombre: "Otro Negocio" }) }],
      "GET /negocios/otro-negocio/huecos": SIN_HORARIOS,
    });
    irA("/barberia-del-centro");
    await userEvent.click(screen.getByRole("link", { name: "ir a otro negocio" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Otro Negocio" })).toBeInTheDocument();
    await primero.fallar();
    await asentar();
    const principal = screen.getByRole("main");
    expect(within(principal).queryByRole("alert")).not.toBeInTheDocument();
    expect(within(principal).getByRole("heading", { level: 1 })).toHaveTextContent("Otro Negocio");
  });
});
