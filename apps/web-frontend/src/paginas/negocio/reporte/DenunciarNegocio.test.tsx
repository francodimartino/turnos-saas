import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../../App";
import { huecosDePrueba, instalarBackend, negocioDePrueba, retenida, type RespuestaFalsa } from "../../../test/falsoBackend";
import { MAX_LARGO_TEXTO } from "./validacion";

const NEGOCIO = "GET /negocios/barberia-del-centro";
const REPORTES = "POST /negocios/barberia-del-centro/reportes";
const RECIBIDA: RespuestaFalsa = { status: 202, cuerpo: { estado: "recibida" } };

const error = (status: number, codigo: string, headers?: Record<string, string>): RespuestaFalsa => ({
  status,
  cuerpo: { detail: { codigo, mensaje: "x" } },
  headers,
});

function backend(reportes: RespuestaFalsa[] | (() => Promise<RespuestaFalsa>) = [RECIBIDA]) {
  return instalarBackend({ [NEGOCIO]: [{ cuerpo: negocioDePrueba() }], "GET /negocios/barberia-del-centro/huecos": () => ({ cuerpo: huecosDePrueba([]) }), [REPORTES]: reportes });
}

async function abrirFormulario() {
  render(
    <MemoryRouter initialEntries={["/barberia-del-centro"]}>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "Reportar este negocio" }));
  return screen.getByRole("form", { name: "Reportar este negocio" });
}

const enviar = () => screen.getByRole("button", { name: /Enviar el reporte|Enviando el reporte/ });
const elegir = (motivo: string | RegExp) => userEvent.click(screen.getByRole("radio", { name: motivo }));
const escribir = (t: string) => userEvent.type(screen.getByLabelText(/Detalle/), t);
const pegar = async (t: string) => {
  await userEvent.click(screen.getByLabelText(/Detalle/));
  await userEvent.paste(t);
};
const cuerpos = (b: ReturnType<typeof backend>) => b.llamadas.filter((l) => l.clave === REPORTES).map((l) => l.cuerpo);

afterEach(() => {
  vi.unstubAllEnvs();
  delete window.turnstile;
});

describe("Reportar este negocio: render", () => {
  it("el enlace está cerrado al principio y abre un formulario accesible sin pedir datos personales", async () => {
    backend();
    render(
      <MemoryRouter initialEntries={["/barberia-del-centro"]}>
        <App />
      </MemoryRouter>,
    );
    const enlace = await screen.findByRole("button", { name: "Reportar este negocio" });
    expect(enlace).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("form", { name: "Reportar este negocio" })).not.toBeInTheDocument();
    await userEvent.click(enlace);
    expect(enlace).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("group", { name: "Motivo" })).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Motivo" })).getAllByRole("radio")).toHaveLength(5);
    expect(screen.getByLabelText("Detalle (opcional)")).toBeInTheDocument();
    expect(screen.queryByLabelText(/email|nombre|teléfono/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Otro motivo" }));
    expect(screen.getByLabelText("Detalle (obligatorio)")).toBeInTheDocument();
  });

  it("Cancelar cierra el formulario y devuelve el foco al enlace", async () => {
    backend();
    await abrirFormulario();
    await userEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("form", { name: "Reportar este negocio" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reportar este negocio" })).toHaveFocus();
  });
});

describe("Reportar este negocio: envío", () => {
  it("camino feliz: manda motivo y texto sin espacios de más, avisa y no toca el almacenamiento", async () => {
    const guardar = vi.spyOn(Storage.prototype, "setItem");
    const b = backend();
    await abrirFormulario();
    await elegir("Fraude o estafa");
    await escribir("  me pidieron plata  ");
    await userEvent.click(enviar());
    expect(await screen.findByRole("status")).toHaveTextContent("Recibimos tu reporte");
    expect(cuerpos(b)).toEqual([{ motivo: "fraude", texto: "me pidieron plata", turnstile_token: null }]);
    expect(b.llamadas.find((l) => l.clave === REPORTES)?.headers.has("Authorization")).toBe(false);
    expect(guardar).not.toHaveBeenCalled();
    expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(screen.getByRole("button", { name: "Reportar este negocio" })).toHaveFocus();
    guardar.mockRestore();
  });

  it("el detalle es opcional salvo con otro motivo", async () => {
    const b = backend();
    await abrirFormulario();
    await elegir("Spam");
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
    expect(cuerpos(b)).toEqual([{ motivo: "spam", texto: "", turnstile_token: null }]);
  });

  it("doble clic: sale un solo pedido y el botón queda bloqueado mientras tanto", async () => {
    const carga = retenida();
    const b = backend(carga.manejar);
    await abrirFormulario();
    await elegir("Spam");
    const boton = enviar();
    await userEvent.dblClick(boton);
    await carga.llego;
    expect(enviar()).toBeDisabled();
    expect(enviar()).toHaveTextContent("Enviando el reporte");
    await carga.soltar(RECIBIDA);
    await screen.findByText("Recibimos tu reporte.");
    expect(b.cuantas(REPORTES)).toBe(1);
  });

  it("enviar con Enter dos veces seguidas tampoco duplica", async () => {
    const carga = retenida();
    const b = backend(carga.manejar);
    await abrirFormulario();
    await elegir("Spam");
    await userEvent.type(screen.getByLabelText(/Detalle/), "{Enter}");
    (screen.getByRole("form", { name: "Reportar este negocio" }) as HTMLFormElement).requestSubmit();
    await carga.soltar(RECIBIDA);
    await screen.findByText("Recibimos tu reporte.");
    expect(b.cuantas(REPORTES)).toBe(1);
  });
});

describe("Reportar este negocio: validación local (no sale ningún pedido)", () => {
  it("sin motivo: error con foco en el primer motivo", async () => {
    const b = backend();
    await abrirFormulario();
    await userEvent.click(enviar());
    expect(await screen.findByRole("alert")).toHaveTextContent("Elegí un motivo.");
    expect(within(screen.getByRole("group", { name: "Motivo" })).getAllByRole("radio")[0]).toHaveFocus();
    expect(b.cuantas(REPORTES)).toBe(0);
  });

  it.each([
    ["9 caracteres", "a".repeat(9), false],
    ["10 caracteres", "a".repeat(10), true],
    ["10 con espacios en los bordes cuenta sin ellos", `   ${"a".repeat(9)}   `, false],
  ])("con otro motivo, %s", async (_n, texto, sale) => {
    const b = backend();
    await abrirFormulario();
    await elegir("Otro motivo");
    await pegar(texto);
    await userEvent.click(enviar());
    if (sale) await screen.findByText("Recibimos tu reporte.");
    else expect(await screen.findByRole("alert")).toHaveTextContent("al menos 10 caracteres");
    expect(b.cuantas(REPORTES)).toBe(sale ? 1 : 0);
  });

  it.each([
    ["500 caracteres", 500, true],
    ["501 caracteres", 501, false],
  ])("el detalle de %s", async (_n, largo, sale) => {
    const b = backend();
    await abrirFormulario();
    await elegir("Spam");
    await pegar("a".repeat(largo));
    await userEvent.click(enviar());
    if (sale) await screen.findByText("Recibimos tu reporte.");
    else {
      expect(await screen.findByRole("alert")).toHaveTextContent(`el máximo es ${MAX_LARGO_TEXTO}`);
      expect(screen.getByLabelText(/Detalle/)).toHaveAttribute("aria-invalid", "true");
    }
    expect(b.cuantas(REPORTES)).toBe(sale ? 1 : 0);
  });

  it("cuenta caracteres y no unidades de UTF-16: 500 emojis entran", async () => {
    const b = backend();
    await abrirFormulario();
    await elegir("Spam");
    await pegar("😀".repeat(500));
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
    expect(b.cuantas(REPORTES)).toBe(1);
  });

  it.each(["<b>hola</b>", "a > b", "uno\u0007dos", "uno\u0085dos"])("rechaza %j (HTML o control)", async (texto) => {
    const b = backend();
    await abrirFormulario();
    await elegir("Spam");
    await pegar(texto);
    await userEvent.click(enviar());
    expect(await screen.findByRole("alert")).toHaveTextContent("no puede incluir");
    expect(b.cuantas(REPORTES)).toBe(0);
  });

  it("acepta saltos de línea", async () => {
    const b = backend();
    await abrirFormulario();
    await elegir("Spam");
    await pegar("línea uno\nlínea dos");
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
    expect(cuerpos(b)).toEqual([{ motivo: "spam", texto: "línea uno\nlínea dos", turnstile_token: null }]);
  });
});

describe("Reportar este negocio: errores del servidor y de la red", () => {
  it.each([
    ["400 captcha inválido", error(400, "turnstile_invalido"), /No pudimos verificar que sos una persona/],
    ["429 con espera", error(429, "demasiados_pedidos", { "Retry-After": "90" }), /Enviaste demasiados reportes\. Probá de nuevo en 2 minutos/],
    ["429 sin Retry-After", error(429, "demasiados_pedidos"), /demasiados reportes\. Probá de nuevo en unos instantes/],
    ["503 envio_no_disponible", error(503, "envio_no_disponible", { "Retry-After": "30" }), /No pudimos registrar el reporte.*30 segundos/],
    ["503 turnstile_no_disponible", error(503, "turnstile_no_disponible", { "Retry-After": "5" }), /verificación anti-bots no está disponible.*5 segundos/],
    ["503 base_no_disponible", error(503, "base_no_disponible", { "Retry-After": "1" }), /servicio no está disponible.*1 segundo/],
    ["422 de validación", error(422, "parametros_invalidos"), /datos que no podemos aceptar/],
    ["500 inesperado", error(500, "interno"), /Algo salió mal/],
  ])("%s: muestra el mensaje, conserva lo escrito y deja reintentar", async (_n, respuesta, mensaje) => {
    const b = backend([respuesta, RECIBIDA]);
    await abrirFormulario();
    await elegir("Fraude o estafa");
    await escribir("me pidieron plata");
    await userEvent.click(enviar());
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.getByLabelText(/Detalle/)).toHaveValue("me pidieron plata");
    expect(screen.getByRole("radio", { name: "Fraude o estafa" })).toBeChecked();
    expect(enviar()).toBeEnabled();
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
    expect(b.cuantas(REPORTES)).toBe(2);
  });

  it("error de red: avisa que no hay conexión y permite reintentar", async () => {
    const llamadas = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
        if (String(entrada).endsWith("/reportes")) {
          llamadas();
          if (llamadas.mock.calls.length === 1) throw new TypeError("Failed to fetch");
          return new Response(JSON.stringify({ estado: "recibida" }), { status: 202, headers: { "Content-Type": "application/json" } });
        }
        void init;
        if (String(entrada).includes("/huecos")) return new Response(JSON.stringify(huecosDePrueba([])), { status: 200 });
        return new Response(JSON.stringify(negocioDePrueba()), { status: 200, headers: { "Content-Type": "application/json" } });
      }),
    );
    render(
      <MemoryRouter initialEntries={["/barberia-del-centro"]}>
        <App />
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Reportar este negocio" }));
    await elegir("Spam");
    await userEvent.click(enviar());
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos enviar el reporte. No hay conexión con el servidor");
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
  });
});

describe("Reportar este negocio: Turnstile", () => {
  function activarTurnstile() {
    const o: { callback: ((t: string) => void) | null; action: string | null } = { callback: null, action: null };
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    const reset = vi.fn();
    window.turnstile = {
      render: vi.fn((_c: HTMLElement, opciones: { callback: (t: string) => void; action: string }) => {
        o.callback = opciones.callback;
        o.action = opciones.action;
        return "w1";
      }),
      reset,
      remove: vi.fn(),
    };
    return { o, reset };
  }

  it("no deja enviar hasta resolver el desafío y manda el token", async () => {
    const { o } = activarTurnstile();
    const b = backend();
    await abrirFormulario();
    await elegir("Spam");
    expect(enviar()).toBeDisabled();
    await waitFor(() => expect(o.callback).not.toBeNull());
    expect(o.action).toBe("denunciar");
    o.callback!("token-1");
    await waitFor(() => expect(enviar()).toBeEnabled());
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
    expect(cuerpos(b)).toEqual([{ motivo: "spam", texto: "", turnstile_token: "token-1" }]);
  });

  it("una validación local fallida no gasta el token; un rechazo del servidor sí pide uno nuevo", async () => {
    const { o, reset } = activarTurnstile();
    const b = backend([error(400, "turnstile_invalido"), RECIBIDA]);
    await abrirFormulario();
    await waitFor(() => expect(o.callback).not.toBeNull());
    o.callback!("token-1");
    await waitFor(() => expect(enviar()).toBeEnabled());
    await userEvent.click(enviar());
    expect(await screen.findByRole("alert")).toHaveTextContent("Elegí un motivo.");
    expect(reset).not.toHaveBeenCalled();
    expect(b.cuantas(REPORTES)).toBe(0);
    await elegir("Spam");
    await userEvent.click(enviar());
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos verificar que sos una persona");
    expect(reset).toHaveBeenCalledTimes(1);
    expect(enviar()).toBeDisabled();
    o.callback!("token-2");
    await waitFor(() => expect(enviar()).toBeEnabled());
    await userEvent.click(enviar());
    await screen.findByText("Recibimos tu reporte.");
    expect(cuerpos(b).map((c) => (c as { turnstile_token: string }).turnstile_token)).toEqual(["token-1", "token-2"]);
  });
});
