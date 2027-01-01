import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { seccionesVisibles } from "../../layout/permisos";
import { SECCIONES } from "../../layout/secciones";
import { instalarBackend, SIN_SESION, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { CancelacionEnBloque } from "./CancelacionEnBloque";
import {
  MENSAJE_CANTIDAD_CAMBIO,
  MENSAJE_CANTIDAD_CAMBIO_A_CERO,
  MENSAJE_CANTIDAD_SIN_RECONTAR,
  MENSAJE_SIN_PERMISO,
  mensajeDeCancelacion,
  validarEmail,
  validarMotivo,
} from "./reglasCancelacion";
import { ErrorApi } from "../../api/cliente";
import { escribirHoja, fondo, pixeles } from "../../test/estilos";

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const CON_PERMISO = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings", "approve_bookings"] });
const SOLO_APRUEBA = sesionDe({ is_owner: false, aal: "aal1", permisos: ["approve_bookings"] });
const SIN_PERMISO = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });
const RUTA = "POST /turnos/cancelar-por-email";

const salida = (extra: Record<string, unknown>): RespuestaFalsa => ({
  cuerpo: { confirmada: false, cantidad: 0, tope: 50, canceladas: 0, omitidas: 0, restantes: 0, turnos: [], ...extra },
});
const turno = (id: string, extra: Record<string, unknown> = {}) => ({
  id,
  aviso: "programado",
  calendario: { estado: "sincronizado" },
  ...extra,
});
const fallo = (status: number, codigo: string): RespuestaFalsa => ({
  status,
  cuerpo: { detail: { codigo, mensaje: "TEXTO-DEL-SERVIDOR" } },
});

type Usuario = ReturnType<typeof userEvent.setup>;

/** Monta la pantalla con un dueño y las respuestas dadas, en orden, para el pedido de cancelación. */
function montar(...respuestas: RespuestaFalsa[]) {
  const backend = instalarBackend({ "GET /auth/sesion": [OWNER], [RUTA]: respuestas });
  const u = userEvent.setup();
  montarConSesion(<CancelacionEnBloque />);
  return { backend, u };
}

/** Como `montar`, pero la respuesta número `cual` (desde 1) queda retenida hasta llamar a `soltar`. */
function montarRetenido(cual: number, ...antes: RespuestaFalsa[]) {
  let soltar: (r: RespuestaFalsa) => void = () => undefined;
  const retenida = new Promise<RespuestaFalsa>((res) => (soltar = res));
  let n = 0;
  const backend = instalarBackend({
    "GET /auth/sesion": [OWNER],
    [RUTA]: () => (++n === cual ? retenida : (antes[n - 1] as RespuestaFalsa)),
  });
  const u = userEvent.setup();
  montarConSesion(<CancelacionEnBloque />);
  return { backend, u, soltar: (r: RespuestaFalsa) => soltar(r) };
}

/** El foco lo mueve un efecto, que puede correr después de que el elemento ya está en pantalla. */
const enfocado = (elemento: HTMLElement) => waitFor(() => expect(elemento).toHaveFocus());

const campoEmail = () => screen.getByLabelText("Email del cliente");
const campoMotivo = () => screen.getByLabelText("Motivo");
const boton = (nombre: string) => screen.getByRole("button", { name: nombre });
const tocar = (u: Usuario, nombre: string) => u.click(boton(nombre));
const titulo = (nombre: string) => screen.findByRole("heading", { name: nombre });

async function buscar(u: Usuario, email = "ana@ejemplo.com") {
  await u.type(await screen.findByLabelText("Email del cliente"), email);
  await tocar(u, "Buscar turnos");
}

/** Busca, pasa al paso 3, escribe el motivo y confirma. */
async function confirmar(u: Usuario, cantidad: string, motivo = "Motivo") {
  await buscar(u);
  await screen.findByRole("button", { name: "Seguir" });
  await tocar(u, "Seguir");
  await u.type(campoMotivo(), motivo);
  await tocar(u, `Cancelar ${cantidad}`);
}

const hecha = (canceladas: number, extra: Record<string, unknown> = {}) =>
  salida({ confirmada: true, cantidad: canceladas, canceladas, turnos: [turno("a")], ...extra });

describe("los tres pasos", () => {
  it("buscar, ver cuántos son, confirmar con motivo y resultado; no cancela antes de confirmar", async () => {
    const { backend, u } = montar(salida({ cantidad: 4 }), hecha(4));
    expect(await titulo("¿De quién son los turnos?")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Cancelar por email" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver a Hoy" })).toHaveAttribute("href", "/");
    expect(screen.getByText("Paso 1 de 3")).toBeInTheDocument();
    await buscar(u);

    await enfocado(await titulo("Tiene 4 turnos futuros"));
    expect(screen.getByText("Paso 2 de 3")).toBeInTheDocument();
    expect(screen.getByText("ana@ejemplo.com")).toBeInTheDocument();
    expect(screen.queryByText(/por vez/)).toBeNull();
    expect(backend.llamadas.at(-1)?.cuerpo).toEqual({ email: "ana@ejemplo.com", confirmar: false });

    await tocar(u, "Seguir");
    await enfocado(await titulo("Vas a cancelar 4 turnos"));
    expect(screen.getByText("Paso 3 de 3")).toBeInTheDocument();
    expect(screen.getByText("No se puede deshacer.")).toBeInTheDocument();
    expect(campoMotivo()).toHaveAccessibleDescription("Obligatorio.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(backend.cuantas(RUTA)).toBe(1);

    await u.type(campoMotivo(), "  Cierre por duelo  ");
    await tocar(u, "Cancelar 4 turnos");
    await enfocado(await titulo("Listo."));
    expect(screen.getByRole("status")).toHaveTextContent("Cancelamos 4 turnos.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/Queda/)).toBeNull();
    expect(backend.llamadas.at(-1)?.cuerpo).toEqual({
      email: "ana@ejemplo.com",
      confirmar: true,
      cantidad_esperada: 4,
      motivo: "Cierre por duelo",
    });

    await tocar(u, "Volver al inicio");
    await enfocado(await titulo("¿De quién son los turnos?"));
    expect(campoEmail()).toHaveValue("ana@ejemplo.com");
  });

  it("con un turno todo va en singular", async () => {
    const { u } = montar(salida({ cantidad: 1 }), hecha(1));
    await buscar(u);
    expect(await titulo("Tiene 1 turno futuro")).toBeInTheDocument();
    await tocar(u, "Seguir");
    expect(await titulo("Vas a cancelar 1 turno")).toBeInTheDocument();
    await u.type(campoMotivo(), "Motivo");
    await tocar(u, "Cancelar 1 turno");
    expect(await screen.findByRole("status")).toHaveTextContent("Cancelamos 1 turno.");
  });

  it("Volver retrocede un paso, conserva lo escrito en el 3 y lleva el foco al título", async () => {
    const { u } = montar(salida({ cantidad: 2 }));
    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    await u.type(campoMotivo(), "Motivo");
    await tocar(u, "Volver");
    await enfocado(await titulo("Tiene 2 turnos futuros"));
    await tocar(u, "Seguir");
    expect(campoMotivo()).toHaveValue("Motivo");
    await tocar(u, "Volver");
    await tocar(u, "Volver");
    await enfocado(await titulo("¿De quién son los turnos?"));
    expect(campoEmail()).toHaveValue("ana@ejemplo.com");
  });

  it("un email sin turnos no ofrece seguir", async () => {
    const { u } = montar(salida({ cantidad: 0 }));
    await buscar(u);
    await enfocado(await titulo("No tiene turnos futuros."));
    expect(screen.queryByRole("button", { name: "Seguir" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    await tocar(u, "Volver");
    expect(campoEmail()).toBeInTheDocument();
  });
});

describe("resultado", () => {
  it("parcial: dice cuántos no se pudieron cancelar y por qué", async () => {
    const { u } = montar(salida({ cantidad: 4 }), hecha(3, { cantidad: 4, omitidas: 1 }));
    await confirmar(u, "4 turnos");
    expect(await screen.findByRole("alert")).toHaveTextContent("Cancelamos 3 turnos. 1 no se pudo cancelar.");
    expect(screen.getByRole("alert")).toHaveTextContent("Cambió de estado mientras tanto.");
    await enfocado(await titulo("Listo."));
  });

  it("todo fallido: no dice que salió bien", async () => {
    const { u } = montar(salida({ cantidad: 2 }), hecha(0, { cantidad: 2, omitidas: 2, turnos: [] }));
    await confirmar(u, "2 turnos");
    await enfocado(await titulo("No se canceló ningún turno."));
    expect(screen.queryByRole("heading", { name: "Listo." })).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("2 no se pudieron cancelar.");
    expect(screen.getByRole("alert")).toHaveTextContent("Cambiaron de estado mientras tanto.");
    expect(screen.queryByText(/Cancelamos/)).toBeNull();
  });

  it.each([
    [1, "En 1 turno se canceló, pero no se pudo"],
    [2, "En 2 turnos se canceló, pero no se pudo"],
  ])("avisa cuando %i turno(s) se cancelaron pero falló Calendar o el aviso", async (cuantos, texto) => {
    const malos = Array.from({ length: cuantos }, (_, i) => turno(`m${i}`, { calendario: { estado: "error" } }));
    const { u } = montar(salida({ cantidad: 2 }), hecha(2, { turnos: [...malos, turno("b")].slice(0, 2) }));
    await confirmar(u, "2 turnos");
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
  });

  it("más de 50: avisa en el paso 2, ofrece seguir y vuelve al paso 3 con el mismo motivo", async () => {
    const { backend, u } = montar(
      salida({ cantidad: 51 }),
      hecha(50, { cantidad: 51, restantes: 1 }),
      salida({ cantidad: 1 }),
      hecha(1),
    );
    await buscar(u);
    expect(await titulo("Tiene 51 turnos futuros")).toBeInTheDocument();
    expect(screen.getByText("Tiene 51. Se cancelan 50 por vez.")).toBeInTheDocument();
    await tocar(u, "Seguir");
    expect(await titulo("Vas a cancelar 50 turnos")).toBeInTheDocument();
    expect(screen.getByText("Son los más próximos.")).toBeInTheDocument();
    await u.type(campoMotivo(), "Motivo");
    await tocar(u, "Cancelar 50 turnos");

    expect(await screen.findByText("Queda 1.")).toBeInTheDocument();
    await tocar(u, "Seguir con los que quedan");
    await enfocado(await titulo("Vas a cancelar 1 turno"));
    expect(campoMotivo()).toHaveValue("Motivo");
    expect(backend.cuantas(RUTA)).toBe(3);
    await tocar(u, "Cancelar 1 turno");
    expect(await screen.findByRole("status")).toHaveTextContent("Cancelamos 1 turno.");
    expect(screen.queryByRole("button", { name: /Seguir/ })).toBeNull();
  });

  it("si al seguir se corta la red, el mensaje toma el foco y se va al volver", async () => {
    const { u } = montar(salida({ cantidad: 52 }), hecha(50, { cantidad: 52, restantes: 2 }), fallo(503, "x"));
    await confirmar(u, "50 turnos");
    expect(await screen.findByText("Quedan 2.")).toBeInTheDocument();
    await tocar(u, "Seguir con los que quedan");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("No pudimos cargar los turnos");
    await enfocado(alerta);
    await tocar(u, "Volver al inicio");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("si al seguir ya no queda ninguno, lo dice", async () => {
    const { u } = montar(salida({ cantidad: 52 }), hecha(50, { cantidad: 52, restantes: 2 }), salida({ cantidad: 0 }));
    await confirmar(u, "50 turnos");
    await screen.findByText("Quedan 2.");
    await tocar(u, "Seguir con los que quedan");
    await enfocado(await titulo("No tiene turnos futuros."));
  });
});

describe("cantidad distinta (409)", () => {
  const CONFLICTO = fallo(409, "cantidad_distinta");

  it("muestra la cantidad nueva con el aviso, conserva el motivo y deja confirmar de nuevo", async () => {
    const { backend, u } = montar(salida({ cantidad: 2 }), CONFLICTO, salida({ cantidad: 3 }), hecha(3));
    await confirmar(u, "2 turnos");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(MENSAJE_CANTIDAD_CAMBIO);
    expect(alerta).not.toHaveTextContent("TEXTO-DEL-SERVIDOR");
    await enfocado(alerta);
    expect(screen.getByRole("heading", { name: "Vas a cancelar 3 turnos" })).toBeInTheDocument();
    expect(campoMotivo()).toHaveValue("Motivo");
    await tocar(u, "Cancelar 3 turnos");
    expect(await screen.findByRole("status")).toHaveTextContent("Cancelamos 3 turnos.");
    expect(backend.llamadas.at(-1)?.cuerpo).toMatchObject({ cantidad_esperada: 3, confirmar: true });
  });

  it("si ya no queda ninguno lo explica, y el aviso no se arrastra al paso 1", async () => {
    const { u } = montar(salida({ cantidad: 2 }), CONFLICTO, salida({ cantidad: 0 }));
    await confirmar(u, "2 turnos");
    expect(await screen.findByRole("alert")).toHaveTextContent(MENSAJE_CANTIDAD_CAMBIO_A_CERO);
    await enfocado(screen.getByRole("alert"));
    expect(screen.getByRole("heading", { name: "No tiene turnos futuros." })).toBeInTheDocument();
    await tocar(u, "Volver");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("si no se puede volver a contar, no promete una cantidad nueva", async () => {
    const { u } = montar(salida({ cantidad: 2 }), CONFLICTO, fallo(500, "x"));
    await confirmar(u, "2 turnos");
    expect(await screen.findByRole("alert")).toHaveTextContent(MENSAJE_CANTIDAD_SIN_RECONTAR);
    await enfocado(screen.getByRole("alert"));
    expect(screen.getByRole("heading", { name: "Vas a cancelar 2 turnos" })).toBeInTheDocument();
    expect(campoMotivo()).toHaveValue("Motivo");
  });

  it("mientras vuelve a contar no muestra ningún aviso", async () => {
    const { u, soltar } = montarRetenido(3, salida({ cantidad: 2 }), CONFLICTO);
    await confirmar(u, "2 turnos");
    await waitFor(() => expect(boton("Cancelando…")).toBeInTheDocument());
    expect(screen.queryByRole("alert")).toBeNull();
    soltar(salida({ cantidad: 3 }));
    expect(await screen.findByRole("alert")).toHaveTextContent(MENSAJE_CANTIDAD_CAMBIO);
  });
});

/** `fetch` que se corta en el pedido número `cual` de cancelación: el error de red real. */
function cortarLaRed(cual: number) {
  const conRespuesta = globalThis.fetch;
  let n = 0;
  vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
    if (String(entrada).endsWith("/turnos/cancelar-por-email") && ++n === cual) throw new TypeError("sin red");
    return conRespuesta(entrada, init);
  });
}

describe("errores al buscar", () => {
  it.each([
    ["5xx", fallo(500, "x"), "Algo se trabó. No pudimos cargar los turnos. Tus turnos siguen guardados.", true],
    ["503", fallo(503, "x"), "Algo se trabó.", true],
    ["429", fallo(429, "x"), "Demasiados intentos", false],
    ["sin permiso", fallo(403, "permiso_denegado"), MENSAJE_SIN_PERMISO, false],
    ["otro rechazo", fallo(409, "operacion_concurrente"), "No se pudo buscar los turnos", false],
  ])("%s: mensaje con foco, email conservado", async (_caso, respuesta, texto, reintentable) => {
    const { u } = montar(respuesta);
    await buscar(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    expect(alerta).not.toHaveTextContent("TEXTO-DEL-SERVIDOR");
    await enfocado(alerta);
    expect(campoEmail()).toHaveValue("ana@ejemplo.com");
    expect(boton("Buscar turnos")).toHaveAttribute("aria-disabled", "false");
    expect(screen.queryByRole("button", { name: "Reintentar" }) !== null).toBe(reintentable);
  });

  it("error de red: ofrece reintentar; el reintento limpia el aviso y el foco no se pierde", async () => {
    const { u, soltar } = montarRetenido(1);
    cortarLaRed(1);
    await buscar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent("Sin conexión. Revisá internet y probá de nuevo.");
    await tocar(u, "Reintentar");
    expect(screen.queryByRole("alert")).toBeNull();
    await enfocado(screen.getByRole("heading", { name: "¿De quién son los turnos?" }));
    soltar(salida({ cantidad: 1 }));
    await enfocado(await titulo("Tiene 1 turno futuro"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("el aviso se limpia al buscar otro email", async () => {
    const { u } = montar(fallo(500, "x"), salida({ cantidad: 1 }));
    await buscar(u);
    await screen.findByRole("alert");
    await u.clear(campoEmail());
    await buscar(u, "bea@ejemplo.com");
    expect(await titulo("Tiene 1 turno futuro")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("un email que rechaza el servidor marca el campo y le da el foco", async () => {
    const { u } = montar(fallo(422, "email_invalido"));
    await buscar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent("El email no es válido.");
    expect(campoEmail()).toHaveAttribute("aria-invalid", "true");
    expect(campoEmail()).toHaveAccessibleDescription("El email no es válido.");
    await enfocado(campoEmail());
  });
});

describe("errores al confirmar", () => {
  it.each([
    ["429", fallo(429, "x"), "Demasiados intentos"],
    ["sin permiso", fallo(403, "permiso_denegado"), MENSAJE_SIN_PERMISO],
    ["confirmación incompleta", fallo(422, "confirmacion_requerida"), "Falta confirmar la cantidad"],
    ["otro rechazo", fallo(409, "operacion_concurrente"), "No se pudo cancelar los turnos"],
  ])("%s: mensaje con foco y motivo conservado", async (_caso, respuesta, texto) => {
    const { u } = montar(salida({ cantidad: 1 }), respuesta);
    await confirmar(u, "1 turno");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(texto);
    expect(alerta).not.toHaveTextContent("TEXTO-DEL-SERVIDOR");
    await enfocado(alerta);
    expect(campoMotivo()).toHaveValue("Motivo");
    expect(boton("Cancelar 1 turno")).toHaveAttribute("aria-disabled", "false");
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();
  });

  it.each([
    ["sin red", undefined],
    ["5xx", fallo(500, "x")],
  ])("%s: no sabemos si se guardó; solo ofrece mirar cómo quedó, sin repetir la cancelación", async (_caso, respuesta) => {
    const { backend, u } = respuesta
      ? montar(salida({ cantidad: 2 }), respuesta, salida({ cantidad: 0 }))
      : montar(salida({ cantidad: 2 }), salida({ cantidad: 0 }));
    if (!respuesta) cortarLaRed(2);
    await confirmar(u, "2 turnos");
    const hoja = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    expect(within(hoja).getAllByRole("button")).toHaveLength(1);
    expect(screen.queryByText(/no se canceló/i)).toBeNull();
    await u.keyboard("{Tab}");
    expect(document.body).not.toHaveFocus();
    await u.click(within(hoja).getByRole("button", { name: "Ver cómo quedó" }));
    await enfocado(await titulo("No tiene turnos futuros."));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    const confirmadas = backend.llamadas.filter((l) => (l.cuerpo as { confirmar?: boolean } | undefined)?.confirmar === true);
    expect(confirmadas.length).toBeLessThanOrEqual(1);
  });

  it("si al mirar sigue sin conexión, lo dice y la pregunta se queda", async () => {
    const { u } = montar(salida({ cantidad: 1 }), fallo(500, "x"), fallo(503, "x"));
    await confirmar(u, "1 turno");
    await u.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText("Seguimos sin conexión. Probá de nuevo en un rato.")).toBeInTheDocument();
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });

  it.each([
    ["motivo_requerido", "Escribí el motivo."],
    ["motivo_invalido", "caracteres de control"],
  ])("%s del servidor marca el campo y le da el foco", async (codigo, texto) => {
    const { u } = montar(salida({ cantidad: 1 }), fallo(422, codigo));
    await confirmar(u, "1 turno");
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    expect(campoMotivo()).toHaveAttribute("aria-invalid", "true");
    await enfocado(campoMotivo());
  });
});

describe("validación antes de enviar", () => {
  it("email y motivo: marca el campo, le da el foco y no llama al servidor", async () => {
    const { backend, u } = montar(salida({ cantidad: 1 }));
    await titulo("¿De quién son los turnos?");
    await tocar(u, "Buscar turnos");
    expect(screen.getByRole("alert")).toHaveTextContent("Ingresá el email");
    expect(campoEmail()).toHaveAttribute("aria-invalid", "true");
    await enfocado(campoEmail());
    expect(backend.cuantas(RUTA)).toBe(0);

    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    await tocar(u, "Cancelar 1 turno");
    expect(screen.getByRole("alert")).toHaveTextContent("Escribí el motivo.");
    expect(campoMotivo()).toHaveAttribute("aria-invalid", "true");
    expect(campoMotivo()).toHaveAccessibleDescription("Obligatorio. Escribí el motivo.");
    await enfocado(campoMotivo());
    expect(backend.cuantas(RUTA)).toBe(1);
    await tocar(u, "Volver");
    await tocar(u, "Seguir");
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("permiso", () => {
  it("sin approve_bookings muestra el aviso y no llama al servidor", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_PERMISO], [RUTA]: [salida({})] });
    montarConSesion(<CancelacionEnBloque />);
    expect(await screen.findByRole("alert")).toHaveTextContent(MENSAJE_SIN_PERMISO);
    expect(screen.getByRole("heading", { level: 1, name: "Cancelar por email" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver a Hoy" })).toHaveAttribute("href", "/");
    expect(screen.queryByLabelText("Email del cliente")).toBeNull();
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("con approve_bookings pero sin view_bookings muestra el aviso y no llama al servidor", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [SOLO_APRUEBA], [RUTA]: [salida({})] });
    montarConSesion(<CancelacionEnBloque />);
    expect(await screen.findByRole("alert")).toHaveTextContent(MENSAJE_SIN_PERMISO);
    expect(screen.queryByLabelText("Email del cliente")).toBeNull();
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("con approve_bookings y view_bookings (no owner) la pantalla funciona", async () => {
    instalarBackend({ "GET /auth/sesion": [CON_PERMISO], [RUTA]: [salida({})] });
    montarConSesion(<CancelacionEnBloque />);
    expect(await screen.findByLabelText("Email del cliente")).toBeInTheDocument();
  });

  it("el enlace de la sección solo aparece con view_bookings y approve_bookings", () => {
    const sesion = (permisos: string[], isOwner = false) => ({ userId: "u", tenantId: "t", isOwner, aal: "aal1" as const, factorMfaId: null, permisos });
    const etiquetas = (s: ReturnType<typeof sesion>) => seccionesVisibles(SECCIONES, s).map((x) => x.etiqueta);
    expect(etiquetas(sesion(["view_bookings", "approve_bookings"]))).toContain("Cancelar por email");
    expect(etiquetas(sesion(["approve_bookings"]))).not.toContain("Cancelar por email");
    expect(etiquetas(sesion([], true))).toContain("Cancelar por email");
    expect(etiquetas(sesion(["view_bookings"]))).not.toContain("Cancelar por email");
  });
});

describe("mientras espera", () => {
  it("buscando: lo dice, no se puede mandar otro pedido ni cambiar el email", async () => {
    const { backend, u, soltar } = montarRetenido(1);
    await buscar(u);
    expect(boton("Buscando…")).toHaveAttribute("aria-disabled", "true");
    await tocar(u, "Buscando…");
    await u.type(campoEmail(), "x{Enter}");
    expect(campoEmail()).toHaveValue("ana@ejemplo.com");
    expect(backend.cuantas(RUTA)).toBe(1);
    expect(screen.queryByRole("alert")).toBeNull();
    soltar(salida({ cantidad: 1 }));
    expect(await titulo("Tiene 1 turno futuro")).toBeInTheDocument();
  });

  it("cancelando: lo dice, un doble clic manda un solo pedido, Volver no hace nada y el foco no se pierde", async () => {
    const { backend, u, soltar } = montarRetenido(2, salida({ cantidad: 1 }));
    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    await u.type(campoMotivo(), "Motivo");
    await u.dblClick(boton("Cancelar 1 turno"));
    expect(boton("Cancelando…")).toHaveAttribute("aria-disabled", "true");
    await enfocado(boton("Cancelando…"));
    expect(boton("Volver")).toHaveAttribute("aria-disabled", "true");
    await u.type(campoMotivo(), " más");
    expect(campoMotivo()).toHaveValue("Motivo");
    await tocar(u, "Volver");
    expect(screen.getByRole("heading", { name: "Vas a cancelar 1 turno" })).toBeInTheDocument();
    expect(backend.cuantas(RUTA)).toBe(2);
    expect(screen.queryByRole("alert")).toBeNull();
    soltar(hecha(1));
    await enfocado(await titulo("Listo."));
  });
});

describe("espera de «Seguir con los que quedan»", () => {
  it("dice Buscando…, traba los dos botones, no repite el pedido, no cambia de paso y el foco no cae en body", async () => {
    const { backend, u, soltar } = montarRetenido(3, salida({ cantidad: 51 }), hecha(50, { cantidad: 51, restantes: 1 }));
    await confirmar(u, "50 turnos");
    await screen.findByText("Queda 1.");
    await tocar(u, "Seguir con los que quedan");
    expect(boton("Buscando…")).toHaveAttribute("aria-disabled", "true");
    expect(boton("Volver al inicio")).toHaveAttribute("aria-disabled", "true");
    await enfocado(boton("Buscando…"));
    await tocar(u, "Buscando…");
    await tocar(u, "Volver al inicio");
    expect(screen.getByRole("heading", { name: "Listo." })).toBeInTheDocument();
    expect(screen.queryByLabelText("Email del cliente")).toBeNull();
    expect(backend.cuantas(RUTA)).toBe(3);
    expect(document.body).not.toHaveFocus();
    soltar(salida({ cantidad: 1 }));
    await enfocado(await titulo("Vas a cancelar 1 turno"));
  });
});

describe("nombres, descripciones y atributos", () => {
  it("al entrar el foco está en el título del paso, que se describe con el número de paso", async () => {
    montar(salida({ cantidad: 1 }));
    const h = await titulo("¿De quién son los turnos?");
    await enfocado(h);
    expect(h).toHaveAccessibleDescription("Paso 1 de 3");
  });

  it("los títulos de los pasos 2 y 3 dicen en qué paso se está y los formularios tienen nombre", async () => {
    const { u } = montar(salida({ cantidad: 2 }));
    expect(await screen.findByRole("search", { name: "Buscar turnos por email" })).toBeInTheDocument();
    await buscar(u);
    expect(await titulo("Tiene 2 turnos futuros")).toHaveAccessibleDescription("Paso 2 de 3");
    await tocar(u, "Seguir");
    expect(await titulo("Vas a cancelar 2 turnos")).toHaveAccessibleDescription("Paso 3 de 3");
    expect(screen.getByRole("form", { name: "Confirmar la cancelación" })).toBeInTheDocument();
    expect(screen.getByText("ana@ejemplo.com")).toBeInTheDocument();
    expect(screen.getByText("Se le manda el aviso de cancelación al cliente.")).toBeInTheDocument();
  });

  it.each([
    ["sin problemas", hecha(2), "Listo.", "Cancelamos 2 turnos.", "status", "cancelar-email-exito"],
    [
      "parcial",
      hecha(1, { omitidas: 1 }),
      "Listo.",
      "Cancelamos 1 turno. 1 no se pudo cancelar. Cambió de estado mientras tanto.",
      "alert",
      "cancelar-email-aviso",
    ],
    [
      "nada que cancelar",
      hecha(0, { turnos: [] }),
      "No se canceló ningún turno.",
      "No había turnos para cancelar.",
      "status",
      "cancelar-email-aviso",
    ],
  ])("resultado %s: el título se describe con el resumen", async (_caso, respuesta, h1, resumen, rol, clase) => {
    const { u } = montar(salida({ cantidad: 2 }), respuesta);
    await confirmar(u, "2 turnos");
    const h = await titulo(h1);
    // Los dos párrafos del resumen se leen seguidos; el espacio entre ellos lo decide el cálculo del nombre accesible.
    const sinEspacios = (t: string) => t.replace(/\s/g, "");
    expect(sinEspacios(document.getElementById(h.getAttribute("aria-describedby") ?? "")?.textContent ?? "")).toBe(
      sinEspacios(resumen),
    );
    expect(h).toHaveAccessibleDescription(expect.stringContaining(resumen.split(".")[0] as string) as unknown as string);
    expect(screen.getByRole(rol)).toHaveClass(clase);
    expect(screen.getByText("ana@ejemplo.com")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Volver a Hoy" })).toHaveAttribute("href", "/");
    expect(boton("Volver al inicio")).toHaveClass("ui-boton-primario");
  });

  it("si quedan turnos, el principal es seguir y volver queda secundario", async () => {
    const { u } = montar(salida({ cantidad: 51 }), hecha(50, { cantidad: 51, restantes: 1 }));
    await confirmar(u, "50 turnos");
    expect(await screen.findByText("Queda 1.")).toHaveAttribute("role", "status");
    expect(boton("Seguir con los que quedan")).toHaveClass("ui-boton-primario");
    expect(boton("Volver al inicio")).toHaveClass("ui-boton-contorno");
  });

  it("los campos tienen su tipo y su largo máximo", async () => {
    const { u } = montar(salida({ cantidad: 1 }));
    await titulo("¿De quién son los turnos?");
    expect(campoEmail()).toHaveAttribute("type", "email");
    expect(campoEmail()).toHaveAttribute("maxlength", "320");
    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    expect(campoMotivo()).toHaveAttribute("maxlength", "200");
  });

  it("un email mal escrito lo avisa la pantalla y no el navegador", async () => {
    const { backend, u } = montar(salida({ cantidad: 1 }));
    await buscar(u, "sin-arroba");
    expect(screen.getByRole("alert")).toHaveTextContent("El email no es válido.");
    expect(backend.cuantas(RUTA)).toBe(0);
  });

  it("sin sesión activa no dibuja nada", async () => {
    const backend = instalarBackend({ "GET /auth/sesion": [SIN_SESION], [RUTA]: [salida({})] });
    montarConSesion(<CancelacionEnBloque />);
    await waitFor(() => expect(backend.cuantas("GET /auth/sesion")).toBeGreaterThan(0));
    expect(screen.queryByRole("heading")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("el tope y lo que se olvida al volver", () => {
  it("usa el tope que manda el servidor", async () => {
    const { u } = montar(salida({ cantidad: 3, tope: 2 }));
    await buscar(u);
    expect(await screen.findByText("Tiene 3. Se cancelan 2 por vez.")).toBeInTheDocument();
    await tocar(u, "Seguir");
    expect(screen.getByRole("heading", { name: "Vas a cancelar 2 turnos" })).toBeInTheDocument();
    expect(boton("Cancelar 2 turnos")).toBeInTheDocument();
  });

  it("con tantos turnos como el tope no habla de tandas", async () => {
    const { u } = montar(salida({ cantidad: 50 }));
    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    expect(screen.queryByText(/por vez/)).toBeNull();
    await tocar(u, "Seguir");
    expect(screen.queryByText("Son los más próximos.")).toBeNull();
  });

  it("al volver al paso 1 el motivo se borra", async () => {
    const { u } = montar(salida({ cantidad: 1 }));
    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    await u.type(campoMotivo(), "Motivo");
    await tocar(u, "Volver");
    await tocar(u, "Volver");
    await tocar(u, "Buscar turnos");
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    expect(campoMotivo()).toHaveValue("");
  });

  it("el error de campo del email no vuelve al regresar al paso 1", async () => {
    const { u } = montar(salida({ cantidad: 1 }));
    await titulo("¿De quién son los turnos?");
    await tocar(u, "Buscar turnos");
    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Volver");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(campoEmail()).not.toHaveAttribute("aria-invalid");
  });

  it("un error del pedido se va si el envío siguiente no pasa la validación", async () => {
    const { u } = montar(fallo(500, "x"), salida({ cantidad: 1 }), fallo(429, "x"));
    await buscar(u);
    await screen.findByRole("alert");
    await u.clear(campoEmail());
    await tocar(u, "Buscar turnos");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent("Ingresá el email");
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();

    await buscar(u);
    await screen.findByRole("button", { name: "Seguir" });
    await tocar(u, "Seguir");
    await u.type(campoMotivo(), "Motivo");
    await tocar(u, "Cancelar 1 turno");
    await screen.findByText(/Demasiados intentos/);
    await u.clear(campoMotivo());
    await tocar(u, "Cancelar 1 turno");
    expect(screen.getAllByRole("alert")).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent("Escribí el motivo.");
  });

  it("un email rechazado al seguir se avisa en el resultado, sin Reintentar aparte", async () => {
    const { u } = montar(salida({ cantidad: 51 }), hecha(50, { cantidad: 51, restantes: 1 }), fallo(422, "email_invalido"));
    await confirmar(u, "50 turnos");
    await screen.findByText("Queda 1.");
    await tocar(u, "Seguir con los que quedan");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("El email no es válido.");
    await enfocado(alerta);
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();
  });
});

describe("medidas táctiles con las hojas de estilo reales", () => {
  const leer = (ruta: string) => readFileSync(join(import.meta.dirname, ruta), "utf8");
  const hojas = ["../../compartido/ui/tokens.css", "../../compartido/ui/base.css", "../../compartido/ui/componentes.css", "../../estilos.css", "../../compartido/ajustes.css", "cancelacion.css"];

  function controles() {
    return [...document.querySelectorAll("a, button, input, textarea")];
  }
  function revisar(cuantos: number) {
    const todos = controles();
    expect(todos).toHaveLength(cuantos);
    for (const el of todos) expect(pixeles(el, "min-height"), el.outerHTML).toBeGreaterThanOrEqual(44);
  }

  it("todo control de cada paso mide al menos 44 px", async () => {
    const estilo = document.createElement("style");
    escribirHoja(estilo, hojas.map(leer).join("\n"));
    document.head.append(estilo);
    try {
      const { u } = montar(salida({ cantidad: 51 }), hecha(50, { cantidad: 51, restantes: 1 }), fallo(500, "x"));
      await titulo("¿De quién son los turnos?");
      revisar(3);
      await buscar(u);
      await screen.findByRole("button", { name: "Seguir" });
      revisar(3);
      await tocar(u, "Seguir");
      revisar(4);
      await u.type(campoMotivo(), "Motivo");
      await tocar(u, "Cancelar 50 turnos");
      await screen.findByText("Queda 1.");
      revisar(3);
      // El botón Reintentar del paso 1.
      await tocar(u, "Volver al inicio");
      await tocar(u, "Buscar turnos");
      await screen.findByRole("button", { name: "Reintentar" });
      revisar(4);
      expect(pixeles(screen.getByRole("link"), "min-width")).toBeGreaterThanOrEqual(44);
      // En espera el botón se ve deshabilitado aunque conserve el foco.
      boton("Buscar turnos").setAttribute("aria-disabled", "true");
      expect(getComputedStyle(boton("Buscar turnos")).cursor).toBe("not-allowed");
      // El campo con error lleva el borde de tinta del modelo formulario, no el rojo de los componentes base.
      campoEmail().setAttribute("aria-invalid", "true");
      // jsdom no calcula el borde abreviado con variables: se mira el fondo, que fija la misma regla.
      expect(fondo(campoEmail())).toBe("rgb(255, 255, 255)"); // `--ui-superficie`
    } finally {
      estilo.remove();
    }
  });
});

describe("validaciones y mensajes", () => {
  it("email: vacío, sin arroba, demasiado largo y válido", () => {
    expect(validarEmail("   ")).not.toBeNull();
    expect(validarEmail("sin-arroba")).not.toBeNull();
    expect(validarEmail(`${"a".repeat(320)}@x.com`)).not.toBeNull();
    expect(validarEmail(" ana@ejemplo.com ")).toBeNull();
  });

  it("motivo: vacío, solo espacios, borde de 200, 201 y caracteres de control", () => {
    expect(validarMotivo("")).not.toBeNull();
    expect(validarMotivo("   ")).not.toBeNull();
    expect(validarMotivo("a".repeat(200))).toBeNull();
    expect(validarMotivo("a".repeat(201))).not.toBeNull();
    expect(validarMotivo("a\u0007b")).not.toBeNull();
  });

  it("un 429 al buscar pide esperar", () => {
    expect(mensajeDeCancelacion(new ErrorApi(429, "x", "m"), "vista_previa")).toContain("Demasiados intentos");
  });
});
