import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Borrador, ResumenDeHoy, TareaDeHoy } from "../../api/tiposDeHoy";
import { instalarBackend, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaHoy } from "./PaginaHoy";

// Todos los datos son inventados.

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SOLO_VE = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });
const SIN_VER = sesionDe({ is_owner: false, aal: "aal1", permisos: [] });

const a = (hora: string) => `2030-03-06T${hora}:00-03:00`;

const APROBAR: TareaDeHoy = { tipo: "aprobar", cantidad: 3, turnos_nuevos: 2, cambios: 1, vence_at: a("20:00") };
const HUECO: TareaDeHoy = {
  tipo: "hueco",
  cantidad: 2,
  destinatarios: [
    { end_customer_id: "c-1", customer_name: "Marina Inventada", enviado: false, enviado_at: null },
    { end_customer_id: "c-2", customer_name: "Tomás Inventado", enviado: false, enviado_at: null },
  ],
};
const confirmado = (n: number, nombre: string, enviado = false) => ({
  booking_id: `t-${n}`,
  end_customer_id: `c-${n}`,
  customer_name: nombre,
  service_name: "Corte",
  professional_name: "Ana",
  start_at: a(`1${n}:00`),
  enviado,
  enviado_at: enviado ? a("08:00") : a("07:00"),
});
const confirmar = (...enviados: boolean[]): TareaDeHoy => ({
  tipo: "confirmar",
  cantidad: enviados.length,
  destinatarios: enviados.map((e, i) => confirmado(i + 1, ["Juana Inventada", "Pedro Inventado", "Lía Inventada"][i]!, e)),
});
const recuperar = (dias: number, intervalo: number, enviado = false): TareaDeHoy => ({
  tipo: "recuperar",
  cantidad: 1,
  destinatarios: [
    { end_customer_id: "c-9", customer_name: "Julia Inventada", ultima_visita: "2030-01-09", dias_desde_ultima: dias, intervalo_dias: intervalo, enviado, enviado_at: null },
  ],
});

const tramo = (inicio: string, fin: string, ocupados: number, activos: number, hueco = false) => ({
  start_at: a(inicio),
  end_at: a(fin),
  ocupados,
  activos,
  nivel: activos === 0 ? null : ocupados / activos >= 2 / 3 ? ("alta" as const) : ("baja" as const),
  hueco,
});

function resumen(cambios: Partial<ResumenDeHoy> = {}): ResumenDeHoy {
  return {
    dia: "2030-03-06",
    ahora: a("09:10"),
    zona_horaria: "America/Argentina/Buenos_Aires",
    cerrado: false,
    apertura: a("09:00"),
    cierre: a("12:00"),
    titular: { situacion: "tranqui_a_full", linea1: "Tranqui hasta las 2.", linea2: "Después, a full.", hora: a("14:00"), turnos: 9 },
    onda: [
      tramo("09:00", "09:30", 0, 3),
      tramo("09:30", "10:00", 1, 3),
      tramo("10:00", "10:30", 3, 3),
      tramo("10:30", "11:00", 2, 3),
      tramo("11:00", "11:30", 0, 3, true),
      tramo("11:30", "12:00", 0, 0),
    ],
    hueco: { professional_id: "p-1", professional_name: "Ana", start_at: a("11:00"), end_at: a("12:00"), personas_en_espera: 2 },
    tareas: [],
    ...cambios,
  };
}

const borrador = (cliente: string, extra: Partial<Borrador> = {}): Borrador => ({
  tipo: "recordatorio",
  end_customer_id: cliente,
  customer_name: "x",
  customer_phone: "+5491155500101",
  texto: `Hola ${cliente}.`,
  enlace: "https://ejemplo.test/t",
  whatsapp_url: "https://wa.me/5491155500101?text=x",
  booking_id: null,
  aviso_hueco_id: `aviso-${cliente}`,
  start_at: null,
  ...extra,
});

/** Los borradores de recordatorio salen según el turno que se pide. */
const recordatorios: ManejadorFalso = (cuerpo) => {
  const turno = (cuerpo as { booking_id: string }).booking_id;
  return { cuerpo: borrador(turno.replace("t-", "c-"), { booking_id: turno, texto: `Recordatorio de ${turno}.` }) };
};

const ENVIADO: RespuestaFalsa = { status: 201, cuerpo: { id: "e-1" } };
const CAIDA: RespuestaFalsa = { status: 503, cuerpo: { detail: { codigo: "servicio_ocupado", mensaje: "El servicio está ocupado." } } };
const rechazo = (status: number, codigo: string, mensaje: string): RespuestaFalsa => ({ status, cuerpo: { detail: { codigo, mensaje } } });

/** Una respuesta que no llega hasta que la prueba la suelta. */
function retenida() {
  let soltar!: (r: RespuestaFalsa) => void;
  let cortar!: () => void;
  const promesa = new Promise<RespuestaFalsa>((si, no) => {
    soltar = si;
    cortar = () => no(new TypeError("sin red"));
  });
  return { manejador: (() => promesa) as ManejadorFalso, soltar: (r: RespuestaFalsa) => act(async () => soltar(r)), cortar: () => act(async () => cortar()) };
}

const sinRed: ManejadorFalso = () => Promise.reject(new TypeError("sin red"));

/** Manejadores que se usan en orden; el último se repite. */
function enOrden(...pasos: (ManejadorFalso | RespuestaFalsa)[]): ManejadorFalso {
  let i = 0;
  return (cuerpo, url) => {
    const paso = pasos[Math.min(i++, pasos.length - 1)]!;
    return typeof paso === "function" ? paso(cuerpo, url) : paso;
  };
}

function montar(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}, sesion: RespuestaFalsa = OWNER) {
  const backend = instalarBackend({ "GET /auth/sesion": [sesion], "GET /hoy": [{ cuerpo: resumen() }], ...rutas });
  const vista = montarConSesion(<PaginaHoy />);
  return { ...backend, ...vista, usuario: userEvent.setup() };
}

const conTareas = (...tareas: TareaDeHoy[]) => [{ cuerpo: resumen({ tareas }) }];
const pantalla = () => screen.findByRole("region", { name: "Hoy" });
const talon = (nombre: string) => screen.findByRole("article", { name: nombre });

describe("fecha, titular y onda", () => {
  it("muestra la fecha con la hora del servidor y las dos líneas del titular tal cual llegan", async () => {
    montar();
    expect(await screen.findByRole("heading", { level: 1, name: "Tranqui hasta las 2. Después, a full." })).toBeInTheDocument();
    expect(screen.getByText("Miércoles 6 · 09:10")).toBeInTheDocument();
  });

  it("la onda es una imagen con el resumen del día y el hueco; el alto sale de la ocupación, con un mínimo de 14 px", async () => {
    montar();
    const onda = await screen.findByRole("img");
    expect(onda).toHaveAccessibleName(
      "Ocupación del día: baja de 9 a 10, alta de 10 a 11, baja de 11 a 11:30, sin atención de 11:30 a 12. Hueco libre de 11:00 a 12:00 con Ana.",
    );
    const barras = [...onda.querySelectorAll<HTMLElement>(".hoy-barra")];
    expect(barras.map((b) => b.style.height)).toEqual(["14px", "34px", "102px", "68px", "14px", "14px"]);
    expect(barras.map((b) => b.className.replace("hoy-barra hoy-barra-", ""))).toEqual(["baja", "baja", "alta", "alta", "hueco", "cerrada"]);
    expect([...onda.querySelectorAll(".hoy-horas span")].map((h) => h.textContent).filter(Boolean)).toEqual(["9", "11"]);
  });

  it("con el cierre en una hora que toca, la escribe al final", async () => {
    montar({ "GET /hoy": [{ cuerpo: resumen({ onda: [tramo("09:00", "10:00", 0, 1), tramo("10:00", "11:00", 0, 1)] }) }] });
    const onda = await screen.findByRole("img");
    expect(onda.querySelector(".hoy-hora-final")).toHaveTextContent("11");
  });

  it.each([
    [false, "sin_turnos", "Agenda en blanco.", "Todavía no entró nadie."],
    [true, "cerrado", "Hoy no abrís.", "A descansar."],
  ] as const)("sin turnos (cerrado: %s): el titular lo dice, sin onda; y sin tareas, 'Todo al día.'", async (cerrado, situacion, linea1, linea2) => {
    const titular = { situacion, linea1, linea2, hora: null, turnos: 0 };
    montar({ "GET /hoy": [{ cuerpo: resumen({ cerrado, onda: [], hueco: null, titular }) }] });
    expect(await screen.findByRole("heading", { level: 1, name: `${linea1} ${linea2}` })).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.getByText("Todo al día.")).toBeInTheDocument();
  });

  it("cerrado pero con turnos cargados se ve como cualquier día", async () => {
    montar({ "GET /hoy": [{ cuerpo: resumen({ cerrado: true }) }] });
    expect(await screen.findByRole("heading", { level: 1, name: "Tranqui hasta las 2. Después, a full." })).toBeInTheDocument();
    expect(screen.queryByText("Hoy no abrís.")).not.toBeInTheDocument();
  });
});

describe("talones de tarea", () => {
  it("respeta el orden del servidor, muestra como máximo tres y dice cada texto", async () => {
    montar({ "GET /hoy": conTareas(APROBAR, HUECO, confirmar(false, false), recuperar(56, 35)) });
    const talones = await screen.findAllByRole("article");
    expect(talones.map((t) => t.querySelector("h2")!.textContent)).toEqual(["pedidos esperan tu OK", "hueco libre con Ana", "sin confirmar"]);
    const [aprobar, hueco, sinConfirmar] = talones;
    expect(aprobar).toHaveTextContent("3");
    expect(aprobar).toHaveTextContent("2 turnos nuevos y 1 cambio. El primero vence hoy a las 20:00.");
    expect(within(aprobar!).getByRole("button", { name: "Revisar" })).toHaveAccessibleDescription("pedidos esperan tu OK");
    expect(hueco).toHaveTextContent("11:00");
    expect(hueco).toHaveTextContent("2 personas en lista de espera.");
    expect(within(hueco!).getByRole("button", { name: "Avisarles" })).toBeEnabled();
    expect(sinConfirmar).toHaveTextContent("Tienen turno hoy.");
    expect(within(sinConfirmar!).getByRole("button", { name: "Recordarles" })).toBeEnabled();
  });

  it("en singular, y omite lo que sea cero", async () => {
    montar({
      "GET /hoy": conTareas(
        { tipo: "aprobar", cantidad: 1, turnos_nuevos: 0, cambios: 1, vence_at: a("20:00") },
        { ...HUECO, cantidad: 1 },
        confirmar(false),
      ),
    });
    expect(await talon("pedido espera tu OK")).toHaveTextContent(/1 cambio\. El primero vence/);
    expect(await talon("pedido espera tu OK")).not.toHaveTextContent("turno nuevo");
    expect(await talon("hueco libre con Ana")).toHaveTextContent("1 persona en lista de espera.");
    expect(await talon("sin confirmar")).toHaveTextContent("Tiene turno hoy.");
  });

  it.each([
    [56, 35, "8 sem.", "Solía venir cada 5 semanas."],
    [13, 7, "13 días", "Solía venir cada semana."],
    [12, 5, "12 días", "Solía venir cada 5 días."],
  ])("cliente para recuperar (%i días, cada %i)", async (dias, intervalo, cifra, detalle) => {
    montar({ "GET /hoy": conTareas(recuperar(dias, intervalo)) });
    const t = await talon("Julia no vuelve");
    expect(t).toHaveTextContent(cifra);
    expect(t).toHaveTextContent(detalle);
    expect(within(t).getByRole("button", { name: "Escribirle" })).toBeEnabled();
  });

  it("con todos enviados el botón dice 'Enviado', cae el sello HECHO y tocarlo no abre nada", async () => {
    const { usuario, cuantas } = montar({ "GET /hoy": conTareas(confirmar(true, true)) });
    const t = await talon("sin confirmar");
    const boton = within(t).getByRole("button", { name: "Enviado" });
    expect(boton).toHaveAttribute("aria-disabled", "true");
    expect(within(t).getByText("HECHO")).toHaveAttribute("aria-live", "polite");
    await usuario.click(boton);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(cuantas("POST /mensajes/borradores/recordatorio")).toBe(0);
  });

  it("sin approve_bookings informa pero no ofrece aprobar ni enviar", async () => {
    montar({ "GET /hoy": conTareas(APROBAR, HUECO, confirmar(false)) }, SOLO_VE);
    expect(await talon("sin confirmar")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("sin view_bookings no pide nada y lo dice", async () => {
    const { cuantas } = montar({}, SIN_VER);
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(cuantas("GET /hoy")).toBe(0);
  });

  it("un 403 del servidor dice lo mismo", async () => {
    montar({ "GET /hoy": [rechazo(403, "sin_permiso", "no")] });
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
  });
});

describe("carga y errores de la pantalla", () => {
  it("mientras carga hay un estado ocupado; los bloques aparecen después de 300 ms", async () => {
    const hoy = retenida();
    montar({ "GET /hoy": hoy.manejador });
    const estado = await screen.findByRole("status");
    expect(estado).toHaveAttribute("aria-busy", "true");
    expect(estado).toHaveTextContent("Cargando…");
    expect(estado.querySelectorAll(".hoy-bloque")).toHaveLength(0);
    await waitFor(() => expect(estado.querySelectorAll(".hoy-bloque").length).toBeGreaterThan(0));
    expect(estado.querySelectorAll(".hoy-tareas > .hoy-bloque-tarea")).toHaveLength(3);
    await hoy.soltar({ cuerpo: resumen() });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("'Algo se trabó.': reintentar no se manda dos veces y al volver el foco no queda en la página", async () => {
    const segunda = retenida();
    const { usuario, cuantas } = montar({ "GET /hoy": enOrden(CAIDA, segunda.manejador) });
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar tus turnos. Tus turnos siguen guardados.");
    expect(screen.getByRole("heading", { name: "Algo se trabó." })).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    const esperando = screen.getByRole("button", { name: "Cargando…" });
    expect(esperando).toHaveAttribute("aria-disabled", "true");
    expect(esperando).toHaveFocus();
    await usuario.click(esperando);
    await usuario.keyboard("{Enter}");
    expect(cuantas("GET /hoy")).toBe(2);
    await segunda.soltar({ cuerpo: resumen() });
    expect(await pantalla()).toHaveFocus();
  });

  it("sin conexión y sin nada cargado", async () => {
    montar({ "GET /hoy": sinRed });
    expect(await screen.findByRole("alert")).toHaveTextContent("Sin conexión. Revisá internet y probá de nuevo.");
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });

  it.each([
    ["sin conexión", sinRed, "Sin conexión. Ves lo último que se cargó, de las 09:10.", false],
    ["un 503", (() => CAIDA) as ManejadorFalso, "Algo se trabó. No pudimos cargar tus turnos. Tus turnos siguen guardados.", true],
  ])("si la recarga falla por %s se ve lo último cargado, con el aviso", async (_caso, falla, aviso, sePuedeTocar) => {
    const { usuario } = montar({
      "GET /hoy": enOrden({ cuerpo: resumen({ tareas: [confirmar(false, false)] }) }, falla, { cuerpo: resumen() }),
      "POST /mensajes/borradores/recordatorio": recordatorios,
      "POST /mensajes/envios": [ENVIADO],
    });
    await usuario.click(await screen.findByRole("button", { name: "Recordarles" }));
    vi.spyOn(window, "open").mockReturnValue(null);
    await usuario.click(await screen.findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    await usuario.click(screen.getByRole("button", { name: "Cerrar" }));
    expect(await screen.findByText(aviso)).toHaveAttribute("role", "alert");
    expect(screen.getByRole("button", { name: "Recordarles" }).getAttribute("aria-disabled") === "true").toBe(!sePuedeTocar);
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("Todo al día.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("hoja de mensajes", () => {
  const abrir = () => vi.spyOn(window, "open").mockReturnValue(null);
  const RUTAS = {
    "GET /hoy": conTareas(confirmar(false, false)),
    "POST /mensajes/borradores/recordatorio": recordatorios,
    "POST /mensajes/envios": [ENVIADO],
  };

  async function hoja(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}, boton = "Recordarles") {
    const ventana = abrir();
    const vista = montar({ ...RUTAS, ...rutas });
    const origen = await screen.findByRole("button", { name: boton });
    await vista.usuario.click(origen);
    return { ...vista, ventana, origen, dialogo: screen.getByRole("dialog", { name: boton }) };
  }

  it("pide el borrador recién al abrir y solo el de quien se está por escribir", async () => {
    const borradorUno = retenida();
    const ventana = abrir();
    const { usuario, cuantas } = montar({ ...RUTAS, "POST /mensajes/borradores/recordatorio": borradorUno.manejador });
    const origen = await screen.findByRole("button", { name: "Recordarles" });
    expect(cuantas("POST /mensajes/borradores/recordatorio")).toBe(0);
    await usuario.click(origen);
    const ocupado = screen.getByText("Cargando…").closest("[aria-busy]")!;
    expect(ocupado).toHaveAttribute("aria-busy", "true");
    expect(ocupado.querySelector(".ui-barra")).toBeNull();
    await waitFor(() => expect(ocupado.querySelector(".ui-barra")).not.toBeNull());
    expect(screen.queryByRole("button", { name: "Abrir WhatsApp" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Juana Inventada/ })).toHaveAttribute("aria-current", "true");
    expect(screen.getByRole("button", { name: /Juana Inventada/ })).toHaveTextContent("Corte con Ana · 11:00");
    await borradorUno.soltar({ cuerpo: borrador("c-1", { texto: "Hola Juana." }) });
    expect(await screen.findByRole("textbox", { name: "Mensaje para Juana Inventada" })).toHaveValue("Hola Juana.");
    expect(cuantas("POST /mensajes/borradores/recordatorio")).toBe(1);
    expect(ventana).not.toHaveBeenCalled();
  });

  it("abrir WhatsApp manda el texto editado y no anota nada; 'Todavía no' deja todo como estaba", async () => {
    const { usuario, ventana, cuantas, dialogo } = await hoja();
    const texto = await within(dialogo).findByRole("textbox");
    await usuario.clear(texto);
    await usuario.type(texto, "Hola, te espero.");
    expect(screen.queryByText("¿Lo enviaste?")).not.toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Abrir WhatsApp" }));
    expect(ventana).toHaveBeenCalledExactlyOnceWith("https://wa.me/5491155500101?text=Hola%2C%20te%20espero.", "_blank", "noopener,noreferrer");
    expect(screen.getByRole("group", { name: "¿Lo enviaste?" })).toBeInTheDocument();
    expect(screen.getByText("¿Lo enviaste?")).toHaveFocus();
    expect(cuantas("POST /mensajes/envios")).toBe(0);
    await usuario.click(screen.getByRole("button", { name: "Todavía no" }));
    expect(screen.queryByText("¿Lo enviaste?")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Abrir WhatsApp" })).toHaveFocus();
    expect(cuantas("POST /mensajes/envios")).toBe(0);
  });

  it("con el texto vacío lo pide y no deja abrir", async () => {
    const { usuario, dialogo } = await hoja();
    await usuario.clear(await within(dialogo).findByRole("textbox"));
    expect(within(dialogo).getByRole("alert")).toHaveTextContent("Escribí el mensaje.");
    expect(screen.queryByRole("button", { name: "Abrir WhatsApp" })).not.toBeInTheDocument();
  });

  it("con el 'Sí' en vuelo no se cierra, no se repite ni se toca nada; después marca a esa persona y sigue la otra", async () => {
    const envio = retenida();
    const { usuario, cuantas, llamadas, dialogo } = await hoja({ "POST /mensajes/envios": envio.manejador });
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    const si = screen.getByRole("button", { name: "Sí, lo envié" });
    await usuario.dblClick(si);
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    for (const nombre of ["Todavía no", "Cerrar", /Juana/, /Pedro/]) {
      const boton = within(dialogo).queryByRole("button", { name: nombre });
      if (boton) expect(boton).toBeDisabled();
    }
    expect(within(dialogo).getByRole("textbox")).toBeDisabled();
    await usuario.keyboard("{Escape}");
    fireEvent.mouseDown(dialogo.parentElement!);
    expect(screen.getByRole("dialog")).toBe(dialogo);
    expect(dialogo).toHaveFocus();
    expect(cuantas("POST /mensajes/envios")).toBe(1);
    expect(llamadas.find((l) => l.clave === "POST /mensajes/envios")!.cuerpo).toEqual({ tipo: "recordatorio", booking_id: "t-1" });

    await envio.soltar(ENVIADO);
    expect(await within(dialogo).findByDisplayValue("Recordatorio de t-2.")).toBeInTheDocument();
    expect(within(dialogo).getByRole("button", { name: /Juana/ })).toHaveTextContent("Enviado");
    expect(within(dialogo).getByRole("button", { name: /Juana/ })).toBeDisabled();
    expect(within(dialogo).getByRole("status")).toHaveTextContent("Enviado a Juana Inventada.");
    expect(document.activeElement).not.toBe(document.body);
    await waitFor(() => expect(cuantas("GET /hoy")).toBe(2));
  });

  it("al enviar el último, el talón dice 'Enviado' con su sello y el foco vuelve a él", async () => {
    const { usuario, dialogo, origen } = await hoja({
      "GET /hoy": enOrden({ cuerpo: resumen({ tareas: [confirmar(false)] }) }, { cuerpo: resumen({ tareas: [confirmar(true)] }) }),
    });
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    expect(await within(dialogo).findByText("Listo, marcaste todos como enviados.")).toBeInTheDocument();
    await usuario.keyboard("{Escape}");
    expect(await screen.findByRole("button", { name: "Enviado" })).toBe(origen);
    expect(origen).toHaveFocus();
    expect(screen.getByText("HECHO")).toBeInTheDocument();
  });

  it.each([
    ["se corta la red", sinRed],
    ["responde 503", (() => CAIDA) as ManejadorFalso],
  ])("si al anotar %s no ofrece repetir: deja ver cómo quedó, y anotarlo después lleva la misma clave", async (_caso, falla) => {
    const { usuario, llamadas, dialogo, origen, cuantas } = await hoja({ "POST /mensajes/envios": enOrden(falla, ENVIADO) });
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    expect(within(aviso).getAllByRole("button")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Sí, lo envié" })).toBeNull();
    expect(within(dialogo).getByRole("button", { name: /Juana/ })).not.toHaveTextContent("Enviado");
    await usuario.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(origen).toHaveFocus();
    await waitFor(() => expect(cuantas("GET /hoy")).toBeGreaterThan(1));
    await usuario.click(origen);
    await usuario.click(await screen.findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    await waitFor(() => expect(cuantas("POST /mensajes/envios")).toBe(2));
    const claves = llamadas.filter((l) => l.clave === "POST /mensajes/envios").map((l) => l.claveIdempotencia);
    expect(claves[0]).toBeTruthy();
    expect(claves[1]).toBe(claves[0]);
  });

  it("el error de una persona no aparece en otra", async () => {
    const { usuario, dialogo } = await hoja({ "POST /mensajes/envios": [rechazo(409, "ficha_anonimizada", "Esa ficha fue anonimizada.")] });
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent("Esa ficha fue anonimizada.");
    await usuario.click(within(dialogo).getByRole("button", { name: /Pedro/ }));
    expect(await within(dialogo).findByDisplayValue("Recordatorio de t-2.")).toBeInTheDocument();
    expect(within(dialogo).queryByRole("alert")).not.toBeInTheDocument();
    expect(within(dialogo).queryByText("¿Lo enviaste?")).not.toBeInTheDocument();
  });

  it("un borrador que llega tarde queda en su persona", async () => {
    const primero = retenida();
    const { usuario, dialogo } = await hoja({ "POST /mensajes/borradores/recordatorio": enOrden(primero.manejador, recordatorios) });
    await usuario.click(within(dialogo).getByRole("button", { name: /Pedro/ }));
    expect(await within(dialogo).findByDisplayValue("Recordatorio de t-2.")).toBeInTheDocument();
    await primero.soltar({ cuerpo: borrador("c-1", { texto: "Para Juana." }) });
    expect(within(dialogo).getByRole("textbox", { name: "Mensaje para Pedro Inventado" })).toHaveValue("Recordatorio de t-2.");
  });

  it("si el borrador falla por la red se puede reintentar", async () => {
    const { usuario, dialogo } = await hoja({ "POST /mensajes/borradores/recordatorio": enOrden(sinRed, recordatorios) });
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent("No se pudo conectar con el servidor");
    await usuario.click(within(dialogo).getByRole("button", { name: "Reintentar" }));
    expect(await within(dialogo).findByDisplayValue("Recordatorio de t-1.")).toBeInTheDocument();
    expect(within(dialogo).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si el servidor rechaza el borrador muestra su mensaje, sin reintentar, y vuelve a pedir Hoy", async () => {
    const { dialogo, cuantas } = await hoja({
      "POST /mensajes/borradores/recordatorio": [rechazo(409, "turno_no_vigente", "Ese turno ya no está vigente.")],
    });
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent("Ese turno ya no está vigente.");
    expect(within(dialogo).queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
    await waitFor(() => expect(cuantas("GET /hoy")).toBe(2));
    expect(cuantas("POST /mensajes/borradores/recordatorio")).toBe(1);
  });

  it("con el texto editado, cerrar pregunta antes de perderlo", async () => {
    const { usuario, dialogo } = await hoja();
    await usuario.type(await within(dialogo).findByRole("textbox"), " Chau.");
    await usuario.keyboard("{Escape}");
    expect(screen.getByRole("alertdialog", { name: "Tenés cambios sin guardar." })).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Seguir editando" }));
    expect(within(dialogo).getByRole("textbox")).toHaveValue("Recordatorio de t-1. Chau.");
    await usuario.click(within(dialogo).getByRole("button", { name: "Cerrar" }));
    await usuario.click(screen.getByRole("button", { name: "Salir igual" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("aviso del hueco: un pedido para todos, con quien no tiene teléfono y quien se sumó; anota el aviso de cada uno", async () => {
    const borradores = retenida();
    const { usuario, llamadas, cuantas, dialogo } = await hoja(
      { "GET /hoy": conTareas(HUECO), "POST /mensajes/borradores/hueco": borradores.manejador },
      "Avisarles",
    );
    expect(within(dialogo).getByText("Cargando…")).toBeInTheDocument();
    await borradores.soltar({
      cuerpo: {
        borradores: [borrador("c-1", { tipo: "aviso_hueco" }), borrador("c-7", { tipo: "aviso_hueco", customer_name: "Nueva Inventada" })],
        sin_telefono: [{ end_customer_id: "c-2", customer_name: "Tomás Inventado" }],
        restantes: 0,
      },
    });
    expect(llamadas.find((l) => l.clave === "POST /mensajes/borradores/hueco")!.cuerpo).toEqual({
      professional_id: "p-1",
      start_at: a("11:00"),
      end_at: a("12:00"),
    });
    expect(within(dialogo).getByRole("button", { name: /Tomás/ })).toHaveTextContent("Sin teléfono");
    expect(within(dialogo).getByRole("button", { name: /Tomás/ })).toBeDisabled();
    expect(within(dialogo).getByRole("button", { name: /Nueva Inventada/ })).toBeEnabled();
    await usuario.click(within(dialogo).getByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    await within(dialogo).findByDisplayValue("Hola c-7.");
    expect(llamadas.find((l) => l.clave === "POST /mensajes/envios")!.cuerpo).toEqual({ tipo: "aviso_hueco", aviso_hueco_id: "aviso-c-1" });
    expect(cuantas("POST /mensajes/borradores/hueco")).toBe(1);
  });

  it("si nadie tiene teléfono lo dice", async () => {
    const { dialogo } = await hoja(
      { "GET /hoy": conTareas(HUECO), "POST /mensajes/borradores/hueco": [{ cuerpo: { borradores: [], sin_telefono: [], restantes: 0 } }] },
      "Avisarles",
    );
    expect(await within(dialogo).findByText("No hay a quién escribirle por WhatsApp.")).toBeInTheDocument();
  });

  it("aviso del hueco por tandas: dice cuántas personas quedan para el pedido siguiente", async () => {
    const cuerpo = { borradores: [borrador("c-1", { tipo: "aviso_hueco" })], sin_telefono: [], restantes: 205 };
    const { dialogo } = await hoja({ "GET /hoy": conTareas(HUECO), "POST /mensajes/borradores/hueco": [{ cuerpo }] }, "Avisarles");
    expect(await within(dialogo).findByText(/Quedan 205 personas más en espera\./)).toBeInTheDocument();
  });

  it("aviso del hueco: enviada la tanda y con gente por avisar, se vuelve a abrir y aparece la siguiente", async () => {
    const de = (cliente: string, nombre: string) => borrador(cliente, { tipo: "aviso_hueco", customer_name: nombre });
    const { usuario, origen, dialogo } = await hoja(
      {
        "GET /hoy": conTareas(HUECO),
        "POST /mensajes/borradores/hueco": [
          { cuerpo: { borradores: [de("c-1", "Marina Inventada")], sin_telefono: [], restantes: 1 } },
          { cuerpo: { borradores: [de("c-2", "Tomás Inventado")], sin_telefono: [], restantes: 0 } },
        ],
      },
      "Avisarles",
    );
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(within(dialogo).getByRole("button", { name: "Sí, lo envié" }));
    expect(await within(dialogo).findByText(/Queda 1 persona más en espera\./)).toBeInTheDocument();
    expect(within(dialogo).queryByText("Listo, marcaste todos como enviados.")).not.toBeInTheDocument();
    await usuario.keyboard("{Escape}");

    await usuario.click(origen);
    const segunda = screen.getByRole("dialog", { name: "Avisarles" });
    expect(await within(segunda).findByDisplayValue("Hola c-2.")).toBeInTheDocument();
  });

  it("recuperar: el borrador es del cliente y se anota con su ficha", async () => {
    const { usuario, llamadas, dialogo } = await hoja(
      {
        "GET /hoy": conTareas(recuperar(56, 35)),
        "POST /mensajes/borradores/recuperacion": [{ cuerpo: borrador("c-9", { tipo: "recuperacion" }) }],
      },
      "Escribirle",
    );
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    await within(dialogo).findByText("Listo, marcaste todos como enviados.");
    expect(llamadas.find((l) => l.clave === "POST /mensajes/borradores/recuperacion")!.cuerpo).toEqual({ end_customer_id: "c-9" });
    expect(llamadas.find((l) => l.clave === "POST /mensajes/envios")!.cuerpo).toEqual({ tipo: "recuperacion", end_customer_id: "c-9" });
  });

  it("una respuesta vieja de Hoy que llega tarde no pisa a la nueva", async () => {
    const vieja = retenida();
    const { usuario, dialogo, cuantas } = await hoja({
      "GET /hoy": enOrden({ cuerpo: resumen({ tareas: [confirmar(false, false)] }) }, vieja.manejador, {
        cuerpo: resumen({ tareas: [confirmar(true, true)] }),
      }),
    });
    for (const turno of ["t-1", "t-2"]) {
      await within(dialogo).findByDisplayValue(`Recordatorio de ${turno}.`);
      await usuario.click(within(dialogo).getByRole("button", { name: "Abrir WhatsApp" }));
      await usuario.click(screen.getByRole("button", { name: "Sí, lo envié" }));
    }
    await waitFor(() => expect(cuantas("GET /hoy")).toBe(3));
    await vieja.soltar({ cuerpo: resumen({ tareas: [confirmar(true, false)] }) });
    await usuario.click(within(dialogo).getByRole("button", { name: "Cerrar" }));
    expect(await screen.findByRole("button", { name: "Enviado" })).toBeInTheDocument();
  });
});

describe("Revisar: la hoja 'Esperan tu OK'", () => {
  const turno = (id: string, nombre: string) => ({
    id,
    customer_name: nombre,
    sin_cliente_identificable: false,
    status: "pending",
    service_name: "Corte",
    professional_name: "Ana",
    start_at: a("17:00"),
    end_at: a("17:30"),
    pending_expires_at: a("20:00"),
    starts_at_propuesto: null,
    ends_at_propuesto: null,
    cambio_pendiente_expira_at: null,
  });
  const turnos =
    (...lista: object[]): ManejadorFalso =>
    (_c, url) => ({ cuerpo: { turnos: url.includes("cambio_pendiente") ? [] : lista } });
  const DOS = turnos(turno("t-1", "Lucía Inventada"), turno("t-2", "Diego Inventado"));

  async function revisar(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}) {
    const vista = montar({ "GET /hoy": conTareas(APROBAR), "GET /turnos": DOS, ...rutas });
    const origen = await screen.findByRole("button", { name: "Revisar" });
    expect(vista.cuantas("GET /turnos")).toBe(0);
    await vista.usuario.click(origen);
    const dialogo = screen.getByRole("dialog", { name: "Esperan tu OK" });
    return { ...vista, origen, dialogo };
  }
  const fila = (nombre: string) => screen.getByRole("listitem", { name: nombre });

  it("mientras llegan las listas la hoja está ocupada, con los bloques a los 300 ms", async () => {
    const lista = retenida();
    const { dialogo } = await revisar({ "GET /turnos": lista.manejador });
    const ocupado = within(dialogo).getByText("Cargando…").closest("[aria-busy]")!;
    expect(ocupado.querySelector(".ui-barra")).toBeNull();
    await waitFor(() => expect(ocupado.querySelector(".ui-barra")).not.toBeNull());
  });

  it("con la aprobación en vuelo no se cierra ni se repite; al volver saca ese pedido y vuelve a pedir Hoy", async () => {
    const aprobacion = retenida();
    const { usuario, cuantas, dialogo } = await revisar({ "POST /turnos/t-1/aprobar": aprobacion.manejador });
    await screen.findByRole("listitem", { name: "Lucía Inventada" });
    await usuario.dblClick(within(fila("Lucía Inventada")).getByRole("button", { name: "Aprobar" }));
    expect(within(fila("Lucía Inventada")).getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(within(dialogo).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await usuario.keyboard("{Escape}");
    fireEvent.mouseDown(dialogo.parentElement!);
    expect(screen.getByRole("dialog")).toBe(dialogo);
    expect(dialogo.contains(document.activeElement)).toBe(true);
    await aprobacion.soltar({ cuerpo: { aviso: "programado" } });
    expect(within(dialogo).getByRole("status")).toHaveTextContent("Aprobado. Le avisamos a Lucía.");
    expect(screen.queryByRole("listitem", { name: "Lucía Inventada" })).not.toBeInTheDocument();
    expect(fila("Diego Inventado")).toBeInTheDocument();
    expect(cuantas("POST /turnos/t-1/aprobar")).toBe(1);
    expect(document.activeElement).not.toBe(document.body);
    await waitFor(() => expect(cuantas("GET /hoy")).toBe(2));
  });

  it("si se corta la red al aprobar no afirma nada y recién al ver cómo quedó vuelve a pedir las listas y Hoy", async () => {
    const { usuario, cuantas, dialogo } = await revisar({ "POST /turnos/t-1/aprobar": sinRed });
    await screen.findByRole("listitem", { name: "Lucía Inventada" });
    await usuario.click(within(fila("Lucía Inventada")).getByRole("button", { name: "Aprobar" }));
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    expect(aviso).toHaveAccessibleDescription("Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.");
    expect(dialogo).not.toHaveTextContent("No se guardó");
    expect(cuantas("GET /hoy")).toBe(1);
    await usuario.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(cuantas("GET /hoy")).toBe(2));
    await waitFor(() => expect(cuantas("GET /turnos")).toBe(4));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(dialogo);
  });

  it("al cerrar, el foco vuelve a 'Revisar'; si la tarea ya no está, queda en la pantalla", async () => {
    const { usuario, origen } = await revisar();
    await usuario.keyboard("{Escape}");
    expect(origen).toHaveFocus();
  });

  it("si al resolver desaparece la tarea, al cerrar el foco queda en la pantalla", async () => {
    const { usuario, dialogo } = await revisar({
      "GET /hoy": enOrden({ cuerpo: resumen({ tareas: [APROBAR] }) }, { cuerpo: resumen() }),
      "POST /turnos/t-1/aprobar": [{ cuerpo: { aviso: "programado" } }],
    });
    await screen.findByRole("listitem", { name: "Lucía Inventada" });
    await usuario.click(within(fila("Lucía Inventada")).getByRole("button", { name: "Aprobar" }));
    await within(dialogo).findByRole("status");
    await usuario.click(within(dialogo).getByRole("button", { name: "Cerrar" }));
    expect(await pantalla()).toHaveFocus();
  });
});

describe("turnos de quien ya no atiende", () => {
  const JUANITA = { id: "p-9", name: "Juanita" };
  const sinAtencion = (cantidad: number, ...profesionales: { id: string; name: string }[]): TareaDeHoy => ({ tipo: "sin_atencion", cantidad, profesionales, primero_at: "2030-03-05T13:00:00-03:00" });

  async function ver(cambios: Parameters<typeof resumen>[0], sesion = OWNER) {
    instalarBackend({ "GET /auth/sesion": [sesion], "GET /hoy": [{ cuerpo: resumen(cambios) }] });
    const u = userEvent.setup();
    montarConSesion(
      <Routes>
        <Route path="/" element={<PaginaHoy />} />
        <Route path="*" element={<Destino />} />
      </Routes>,
    );
    await screen.findByRole("heading", { level: 1 });
    return u;
  }

  it("es la primera tarea, dice de quién y cuándo, y lleva a sus turnos", async () => {
    const u = await ver({ tareas: [sinAtencion(9, JUANITA), APROBAR, HUECO, confirmar(false)] });
    const talones = screen.getAllByRole("article");
    expect(talones).toHaveLength(4);
    expect(talones[0]).toHaveTextContent("9turnos sin quién los atiendaDe Juanita. El primero es el mar 5 a las 13:00.");
    await u.click(within(talones[0]!).getByRole("button", { name: "Resolver" }));
    expect(screen.getByTestId("destino")).toHaveTextContent("/profesionales/p-9/turnos");
  });

  it("con uno habla en singular y aparece aunque no haya otras tareas", async () => {
    await ver({ tareas: [sinAtencion(1, JUANITA)] });
    expect(screen.getByRole("article")).toHaveTextContent("turno sin quién lo atienda");
    expect(screen.queryByText("Todo al día.")).toBeNull();
  });

  it("con dos personas nombra a las dos y lleva a Profesionales", async () => {
    const u = await ver({ tareas: [sinAtencion(3, JUANITA, { id: "p-8", name: "Beto" })] });
    expect(screen.getByRole("article")).toHaveTextContent("De Juanita y Beto.");
    await u.click(screen.getByRole("button", { name: "Resolver" }));
    expect(screen.getByTestId("destino")).toHaveTextContent(/^\/profesionales$/);
  });

  it("quien no puede mover turnos no la ve", async () => {
    await ver({ tareas: [sinAtencion(9, JUANITA)] }, SOLO_VE);
    expect(screen.queryByRole("button", { name: "Resolver" })).toBeNull();
    expect(screen.getByText("Todo al día.")).toBeInTheDocument();
  });
});

function Destino() {
  return <p data-testid="destino">{useLocation().pathname}</p>;
}
