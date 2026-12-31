import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ResumenDeHoy, TareaDeHoy } from "../../api/tiposDeHoy";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaHoy } from "./PaginaHoy";
import { ACTUALIZAR_CADA_MS } from "./useResumen";

// Hoy se actualiza solo. Todos los datos son inventados.

const a = (hora: string) => `2030-03-06T${hora}:00-03:00`;
const OWNER = sesionDe({ is_owner: true, aal: "aal2" });

const APROBAR: TareaDeHoy = { tipo: "aprobar", cantidad: 3, turnos_nuevos: 2, cambios: 1, vence_at: a("20:00") };
const RECUPERAR: TareaDeHoy = {
  tipo: "recuperar",
  cantidad: 1,
  destinatarios: [
    { end_customer_id: "c-9", customer_name: "Julia Inventada", ultima_visita: "2030-01-09", dias_desde_ultima: 56, intervalo_dias: 35, enviado: false, enviado_at: null },
  ],
};

function resumen(linea1: string, hora = "09:10", tareas: TareaDeHoy[] = []): ResumenDeHoy {
  return {
    dia: "2030-03-06",
    ahora: a(hora),
    zona_horaria: "America/Argentina/Buenos_Aires",
    cerrado: false,
    apertura: null,
    cierre: null,
    titular: { situacion: "parejo", linea1, linea2: "Vas bien.", hora: null, turnos: 1 },
    onda: [],
    hueco: null,
    tareas,
  };
}

const bien = (r: ResumenDeHoy): RespuestaFalsa => ({ cuerpo: r });
const SIN_RED = "sin-red" as const;

let visibilidad: DocumentVisibilityState = "visible";

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  visibilidad = "visible";
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibilidad });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  delete (document as unknown as Record<string, unknown>)["visibilityState"];
});

/** La renovación falla solo cuando después del 401 no queda nada más que responder. */
const refresco = (pasos: (RespuestaFalsa | typeof SIN_RED)[]) => {
  const ultimo = pasos.at(-1)!;
  return ultimo !== SIN_RED && ultimo.status === 401 ? 401 : 200;
};

/** `GET /hoy` responde los pasos en orden; el último se repite. */
function montar(...pasos: (RespuestaFalsa | typeof SIN_RED)[]) {
  let i = 0;
  const backend = instalarBackend({
    "GET /auth/sesion": [OWNER],
    "POST /auth/refrescar": [{ status: refresco(pasos), cuerpo: {} }],
    "POST /mensajes/borradores/recuperacion": [{ cuerpo: { customer_phone: "+5491155500101", texto: "Hola inventada." } }],
    "GET /hoy": () => {
      const paso = pasos[Math.min(i++, pasos.length - 1)]!;
      return paso === SIN_RED ? Promise.reject(new TypeError("sin red")) : paso;
    },
  });
  const vista = montarConSesion(<PaginaHoy />);
  const usuario = userEvent.setup({ advanceTimers: vi.advanceTimersByTimeAsync });
  return { ...backend, ...vista, usuario, pedidos: () => backend.cuantas("GET /hoy") };
}

const pasar = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const ciclo = () => pasar(ACTUALIZAR_CADA_MS + 5_000);
async function cambiarVisibilidad(nueva: DocumentVisibilityState) {
  visibilidad = nueva;
  await act(async () => void document.dispatchEvent(new Event("visibilitychange")));
}

describe("se actualiza solo con la pestaña a la vista", () => {
  it("cada minuto, en silencio, y la hora es la de la última actualización", async () => {
    const vista = montar(bien(resumen("Antes.")), bien(resumen("Después.", "09:11")));
    await screen.findByText("Antes.");
    await pasar(ACTUALIZAR_CADA_MS - 10_000);
    expect(vista.pedidos()).toBe(1);
    await pasar(15_000);
    expect(await screen.findByText("Después.")).toBeInTheDocument();
    expect(screen.getByText(/09:11/)).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(vista.pedidos()).toBe(2);
  });

  it("con la pestaña oculta no pide nada, y al volver actualiza enseguida", async () => {
    const vista = montar(bien(resumen("Antes.")), bien(resumen("Al volver.")));
    await screen.findByText("Antes.");
    await cambiarVisibilidad("hidden");
    await pasar(10 * ACTUALIZAR_CADA_MS);
    expect(vista.pedidos()).toBe(1);
    await cambiarVisibilidad("visible");
    expect(await screen.findByText("Al volver.")).toBeInTheDocument();
    expect(vista.pedidos()).toBe(2);
  });

  it("ir y volver seguido entre pestañas no multiplica los pedidos", async () => {
    const vista = montar(bien(resumen("Antes.")));
    await screen.findByText("Antes.");
    for (let n = 0; n < 20; n++) {
      await cambiarVisibilidad("hidden");
      await cambiarVisibilidad("visible");
    }
    expect(vista.pedidos()).toBe(1);
  });

  it("al salir de la pantalla deja de pedir", async () => {
    const vista = montar(bien(resumen("Antes.")));
    await screen.findByText("Antes.");
    vista.unmount();
    await pasar(5 * ACTUALIZAR_CADA_MS);
    expect(vista.pedidos()).toBe(1);
  });

  it("sin permiso para ver turnos no pide nunca", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: [] })] });
    montarConSesion(<PaginaHoy />);
    await screen.findByText("Esta parte la maneja quien administra el negocio.");
    await pasar(5 * ACTUALIZAR_CADA_MS);
    expect(backend.cuantas("GET /hoy")).toBe(0);
  });

  it("ante el tope de pedidos espera lo que dice el servidor, sin avisar nada", async () => {
    const tope: RespuestaFalsa = { status: 429, cuerpo: { detail: { codigo: "demasiados_pedidos", mensaje: "Probá más tarde." } }, headers: { "Retry-After": "300" } };
    const vista = montar(bien(resumen("Antes.")), tope, bien(resumen("Después.")));
    await screen.findByText("Antes.");
    await ciclo();
    await pasar(3 * ACTUALIZAR_CADA_MS);
    expect(vista.pedidos()).toBe(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await pasar(3 * ACTUALIZAR_CADA_MS);
    expect(await screen.findByText("Después.")).toBeInTheDocument();
  });
});

describe("fallos en segundo plano", () => {
  it("uno solo no dice nada; si sigue fallando avisa sin borrar lo que se ve, y el aviso se va solo", async () => {
    montar(bien(resumen("Lo cargado.", "09:10", [APROBAR])), SIN_RED, SIN_RED, bien(resumen("Volvió.", "09:13")));
    await screen.findByText("Lo cargado.");
    await ciclo();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revisar" })).not.toHaveAttribute("aria-disabled");
    await ciclo();
    expect(screen.getByRole("alert")).toHaveTextContent("Sin conexión. Ves lo último que se cargó, de las 09:10.");
    expect(screen.getByText("Lo cargado.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revisar" })).toHaveAttribute("aria-disabled", "true");
    await ciclo();
    expect(await screen.findByText("Volvió.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("el foco no se mueve cuando aparece el aviso", async () => {
    montar(bien(resumen("Lo cargado.", "09:10", [APROBAR])), SIN_RED);
    const boton = await screen.findByRole("button", { name: "Revisar" });
    boton.focus();
    await ciclo();
    await ciclo();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(boton).toHaveFocus();
  });
});

describe("sin mover lo que la persona está usando", () => {
  it("el foco sigue donde estaba y las tareas conservan su orden", async () => {
    montar(bien(resumen("Antes.", "09:10", [RECUPERAR])), bien(resumen("Después.", "09:11", [APROBAR, RECUPERAR])));
    const boton = await screen.findByRole("button", { name: "Escribirle" });
    boton.focus();
    await ciclo();
    await screen.findByText("Después.");
    expect(boton).toHaveFocus();
    const botones = screen.getAllByRole("button").map((b) => b.textContent);
    expect(botones).toEqual(["Escribirle", "Revisar"]);
  });

  it("si lo que tenía el foco desaparece, el foco queda en la pantalla", async () => {
    montar(bien(resumen("Antes.", "09:10", [RECUPERAR])), bien(resumen("Después.")));
    (await screen.findByRole("button", { name: "Escribirle" })).focus();
    await ciclo();
    await screen.findByText("Después.");
    expect(screen.getByRole("region", { name: "Hoy" })).toHaveFocus();
  });

  it.each([
    ["sigue en pantalla", [RECUPERAR]],
    ["desaparece con la recarga", []],
  ])("si la persona dejó el foco afuera y lo que lo tenía %s, no se lo trae de vuelta", async (_caso, despues) => {
    montar(bien(resumen("Antes.", "09:10", [RECUPERAR])), bien(resumen("Después.", "09:11", despues)));
    const boton = await screen.findByRole("button", { name: "Escribirle" });
    boton.focus();
    boton.blur();
    await ciclo();
    await screen.findByText("Después.");
    expect(document.body).toHaveFocus();
  });

  it("un fallo que llega con la hoja ya abierta no cambia nada; se ve al cerrarla", async () => {
    let soltar: ((r: RespuestaFalsa) => void) | undefined;
    let pedidos = 0;
    const SIN_PERMISO: RespuestaFalsa = { status: 403, cuerpo: { detail: { codigo: "sin_permiso", mensaje: "x" } } };
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "POST /mensajes/borradores/recuperacion": [{ cuerpo: { customer_phone: "+5491155500101", texto: "Hola inventada." } }],
      "GET /hoy": () => {
        pedidos += 1;
        if (pedidos === 1) return bien(resumen("Antes.", "09:10", [RECUPERAR]));
        if (pedidos === 2) return new Promise<RespuestaFalsa>((ok) => (soltar = ok));
        return SIN_PERMISO;
      },
    });
    montarConSesion(<PaginaHoy />);
    const usuario = userEvent.setup({ advanceTimers: vi.advanceTimersByTimeAsync });
    const boton = await screen.findByRole("button", { name: "Escribirle" });
    await ciclo();
    await usuario.click(boton);
    await act(async () => soltar?.(SIN_PERMISO));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Antes.")).toBeInTheDocument();
    expect(screen.queryByText("Esta parte la maneja quien administra el negocio.")).not.toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
  });

  it("con una hoja abierta no cambia nada; los datos nuevos llegan al cerrarla", async () => {
    const vista = montar(bien(resumen("Antes.", "09:10", [RECUPERAR])), bien(resumen("Después.")));
    await vista.usuario.click(await screen.findByRole("button", { name: "Escribirle" }));
    const hoja = screen.getByRole("dialog");
    await pasar(3 * ACTUALIZAR_CADA_MS);
    expect(vista.pedidos()).toBe(1);
    expect(screen.getByText("Antes.")).toBeInTheDocument();
    expect(hoja).toBeInTheDocument();
    await vista.usuario.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(await screen.findByText("Después.")).toBeInTheDocument();
  });

  it("una respuesta que llega con la hoja ya abierta se descarta y se vuelve a pedir al cerrar", async () => {
    let soltar: ((r: RespuestaFalsa) => void) | undefined;
    let pedidos = 0;
    instalarBackend({
      "GET /auth/sesion": [OWNER],
      "POST /mensajes/borradores/recuperacion": [{ cuerpo: { customer_phone: "+5491155500101", texto: "Hola inventada." } }],
      "GET /hoy": () => {
        pedidos += 1;
        if (pedidos === 2) return new Promise<RespuestaFalsa>((ok) => (soltar = ok));
        return bien(resumen(pedidos === 1 ? "Antes." : "Al cerrar.", "09:10", [RECUPERAR]));
      },
    });
    montarConSesion(<PaginaHoy />);
    const usuario = userEvent.setup({ advanceTimers: vi.advanceTimersByTimeAsync });
    const boton = await screen.findByRole("button", { name: "Escribirle" });
    await ciclo();
    await usuario.click(boton);
    await act(async () => soltar?.(bien(resumen("Llegó tarde.", "09:11", []))));
    expect(screen.queryByText("Llegó tarde.")).not.toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(await screen.findByText("Al cerrar.")).toBeInTheDocument();
  });
});

describe("lo que se pide solo no cuenta como uso de la sesión", () => {
  const marcas = (llamadas: { clave: string; cabeceras: Headers }[], clave = "GET /hoy") =>
    llamadas.filter((l) => l.clave === clave).map((l) => l.cabeceras.has("X-Pedido-Automatico"));

  it("el primer pedido y «Reintentar» van sin marca; el de cada minuto y el de volver, marcados", async () => {
    const vista = montar(bien(resumen("Antes.")), SIN_RED, SIN_RED, bien(resumen("Después.")));
    await screen.findByText("Antes.");
    await ciclo();
    await ciclo();
    await vista.usuario.click(await screen.findByRole("button", { name: "Reintentar" }));
    await screen.findByText("Después.");
    await cambiarVisibilidad("hidden");
    await pasar(ACTUALIZAR_CADA_MS);
    await cambiarVisibilidad("visible");
    await waitFor(() => expect(vista.pedidos()).toBe(5));
    expect(marcas(vista.llamadas)).toEqual([false, true, true, false, true]);
  });

  const SIN_TOKEN: RespuestaFalsa = { status: 401, cuerpo: { detail: { codigo: "no_autenticado", mensaje: "x" } } };

  it.each([
    ["automático", [bien(resumen("Antes.")), SIN_TOKEN, bien(resumen("Después."))], true],
    ["de la persona", [SIN_TOKEN, bien(resumen("Después."))], false],
  ])("la renovación que dispara un pedido %s va marcada igual que él", async (_caso, pasos, marcada) => {
    const vista = montar(...pasos);
    if (marcada) {
      await screen.findByText("Antes.");
      await ciclo();
    }
    await screen.findByText("Después.");
    expect(marcas(vista.llamadas, "POST /auth/refrescar")).toEqual([marcada]);
    expect(marcas(vista.llamadas).at(-1)).toBe(marcada);
  });

  it("montada con la pestaña oculta no pide hasta que se ve", async () => {
    visibilidad = "hidden";
    const vista = montar(bien(resumen("Al fin.")));
    await pasar(5 * ACTUALIZAR_CADA_MS);
    await act(async () => void window.dispatchEvent(new Event("online")));
    expect(vista.pedidos()).toBe(0);
    await cambiarVisibilidad("visible");
    expect(await screen.findByText("Al fin.")).toBeInTheDocument();
    expect(vista.pedidos()).toBe(1);
    expect(marcas(vista.llamadas)).toEqual([false]);
  });

  it("sin sesión (401 y renovación rechazada) no salen más pedidos", async () => {
    const vista = montar(bien(resumen("Antes.")), SIN_TOKEN);
    await screen.findByText("Antes.");
    await ciclo();
    await waitFor(() => expect(vista.cuantas("POST /auth/refrescar")).toBe(1));
    const hastaAhi = vista.llamadas.length;
    await pasar(5 * ACTUALIZAR_CADA_MS);
    await cambiarVisibilidad("hidden");
    await cambiarVisibilidad("visible");
    await act(async () => void window.dispatchEvent(new Event("online")));
    expect(vista.llamadas.length).toBe(hastaAhi);
    expect(vista.pedidos()).toBe(2);
  });
});
