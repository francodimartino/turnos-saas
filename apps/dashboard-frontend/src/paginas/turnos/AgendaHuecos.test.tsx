import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { conAncho } from "../../test/medios";
import { montarConSesion } from "../../test/montar";
import { PaginaTurnos } from "./PaginaTurnos";
import { calculado, escribirHoja, pixeles } from "../../test/estilos";

/* Huecos libres, ofrecimiento, recordatorio, lista de espera y notas en la Agenda. Todos los datos son inventados. */

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SOLO_VER = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });
const DIA = "2099-10-08";
const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };

// 13:00 UTC = 10:00 en Buenos Aires.
const TURNO = {
  id: "t-1",
  end_customer_id: "c-1",
  service_id: "s-1",
  professional_id: "p-1",
  deposit_status: "none",
  booking_pack_id: null,
  pending_expires_at: null,
  starts_at_propuesto: null,
  ends_at_propuesto: null,
  cambio_pendiente_expira_at: null,
  created_at: "2026-10-01T12:00:00+00:00",
  customer_name: "Lucía Pérez",
  service_name: "Corte",
  professional_name: "Ana",
  sin_cliente_identificable: false,
  recordatorio_enviado: false,
  cliente_confirmo: false,
  start_at: `${DIA}T13:00:00+00:00`,
  end_at: `${DIA}T13:30:00+00:00`,
  status: "confirmed",
};

const libre = (desde: string, hasta: string, personas = 2, ofrecible = personas > 0, dia = DIA) => ({
  start_at: `${dia}T${desde}:00+00:00`,
  end_at: `${dia}T${hasta}:00+00:00`,
  personas_en_espera: personas,
  ofrecible,
});
const agendaCon = (libres: unknown[], dia = DIA): RespuestaFalsa => ({
  cuerpo: {
    dia,
    zona_horaria: "America/Argentina/Buenos_Aires",
    sin_horarios: false,
    apertura: null,
    cierre: null,
    profesionales: [{ professional_id: "p-1", professional_name: "Ana", ventanas: [], libres }],
  },
});

const BORRADOR = {
  tipo: "aviso_hueco",
  end_customer_id: "c-9",
  customer_name: "Juana Inventada",
  customer_phone: "+5491155500109",
  texto: "Hola Juana. Se liberó un horario.",
  enlace: "https://ejemplo.invalid/h",
  whatsapp_url: "https://wa.me/5491155500109",
  booking_id: null,
  aviso_hueco_id: "av-1",
  start_at: null,
};

const PEDIDO = {
  id: "w-1",
  end_customer_id: "c-9",
  customer_name: "Juana Inventada",
  customer_phone: "+5491155500109",
  service_id: "s-1",
  service_name: "Corte",
  professional_id: null,
  professional_name: null,
  dia: DIA,
  franja: "tarde",
  created_at: "2026-10-01T12:00:00+00:00",
};
const espera = (pedidos: unknown[]): RespuestaFalsa => ({ cuerpo: { pedidos, limite: 200, offset: 0 } });

type Rutas = Parameters<typeof instalarBackend>[0];

function backend(extra: Rutas = {}, sesion = OWNER, turnos: unknown[] = [TURNO]) {
  return instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /profesionales": [{ cuerpo: [ANA] }],
    "GET /servicios": [{ cuerpo: [] }],
    "GET /clientes": [{ cuerpo: { clientes: [] } }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    "GET /turnos": (_c, url) => ({
      cuerpo: { turnos: url.includes("cambio_pendiente") || url.includes("estado=pending&limite") ? [] : turnos, limite: 200, offset: 0 },
    }),
    "GET /turnos/t-1": [{ cuerpo: { ...TURNO, notas: "Alérgica al látex" } }],
    "GET /reglas-disponibilidad": [{ cuerpo: [] }],
    "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
    "GET /packs": [{ cuerpo: { packs: [] } }],
    "GET /agenda": [agendaCon([libre("14:00", "15:00")])],
    ...extra,
  });
}

/** Una respuesta que llega cuando el test quiere. */
function retenida() {
  let soltar: (r: RespuestaFalsa) => void = () => undefined;
  const promesa = new Promise<RespuestaFalsa>((ok) => (soltar = ok));
  return { manejador: () => promesa, soltar: (r: RespuestaFalsa) => act(async () => soltar(r)) };
}

async function montar() {
  montarConSesion(<PaginaTurnos />);
  const usuario = userEvent.setup();
  await irA(DIA);
  return usuario;
}

async function irA(dia: string) {
  const agenda = await screen.findByRole("region", { name: "Agenda" });
  fireEvent.change(within(agenda).getByLabelText("Fecha"), { target: { value: dia } });
}

const titulo = () => within(screen.getByRole("region", { name: "Agenda" })).getByRole("heading", { level: 1 });
const panel = () => screen.findByRole("complementary", { name: "El talón que tocaste" });
const hueco = () => screen.findByRole("button", { name: /Hueco libre/ });
const velo = () => [...document.querySelectorAll(".ui-velo")].at(-1) as Element;

describe("huecos libres", () => {
  beforeEach(() => conAncho(1366));

  it("se dibujan y queda elegido el primero, con su gente en espera", async () => {
    backend();
    await montar();
    const bloque = await hueco();
    expect(bloque).toHaveTextContent("Hueco libre2 en lista de espera");
    expect(bloque).toHaveClass("bloque-espera");
    expect(bloque).toHaveAccessibleName(/11:00 a 12:00/);
    expect(bloque).toHaveAttribute("aria-current", "true");
    const talon = await panel();
    expect(talon).toHaveTextContent("11:00 a 12:00 · con Ana");
    expect(talon).toHaveTextContent("Hay 2 personas en lista de espera. Es para el primero que lo pida.");
    expect(within(talon).getByRole("button", { name: "Ofrecer este hueco" })).toBeEnabled();
  });

  it.each([
    [1, true, "Hay 1 persona en lista de espera. Es para el primero que lo pida.", true],
    [0, false, "No hay nadie en lista de espera para este hueco.", false],
    [2, false, "Este hueco ya no se puede ofrecer.", false],
  ])("con %i en espera (ofrecible: %s)", async (personas, ofrecible, texto, conBoton) => {
    backend({ "GET /agenda": [agendaCon([libre("14:00", "15:00", personas, ofrecible)])] });
    const usuario = await montar();
    await usuario.click(await hueco());
    const talon = await panel();
    await waitFor(() => expect(talon).toHaveTextContent(texto));
    expect(within(talon).queryByRole("button", { name: "Ofrecer este hueco" }) !== null).toBe(conBoton);
  });

  it("quien solo ve no ofrece, ni manda recordatorios, ni da de baja", async () => {
    backend({ "GET /lista-espera": [espera([PEDIDO])] }, SOLO_VER);
    const usuario = await montar();
    const talon = await panel();
    await waitFor(() => expect(talon).toHaveTextContent("Hay 2 personas"));
    expect(screen.queryByRole("button", { name: "Ofrecer este hueco" })).toBeNull();
    await usuario.click(screen.getByRole("button", { name: /Lucía/ }));
    expect(await within(talon).findByText("Alérgica al látex")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mandar recordatorio" })).toBeNull();
    await usuario.click(screen.getByRole("button", { name: /^Lista de espera/ }));
    expect(await screen.findByText("Juana Inventada")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Dar de baja/ })).toBeNull();
  });

  it("si la agenda falla, lo dice, los turnos se ven y 'Reintentar' los trae", async () => {
    let fallos = 1;
    backend({
      "GET /agenda": (_c, url) => (url.includes(DIA) && fallos-- > 0 ? { status: 503 } : agendaCon([libre("14:00", "15:00")])),
    });
    const usuario = await montar();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar los huecos libres.");
    expect(screen.getByRole("button", { name: /Lucía/ })).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await hueco()).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(titulo()).toHaveFocus();
  });

  it("'Reintentar' la agenda entera y los pedidos deja el foco en el título", async () => {
    let turnos = 1;
    let pedidos = 1;
    backend({
      "GET /turnos": (_c, url) => {
        if (url.includes("cambio_pendiente")) return pedidos-- > 0 ? { status: 503 } : { cuerpo: { turnos: [], limite: 200, offset: 0 } };
        // Los pedidos por aprobar solo piden `pending`; la agenda pide también los confirmados.
        if (!url.includes("estado=confirmed")) return { cuerpo: { turnos: [], limite: 200, offset: 0 } };
        return turnos-- > 0 ? { status: 503 } : { cuerpo: { turnos: [TURNO], limite: 200, offset: 0 } };
      },
    });
    montarConSesion(<PaginaTurnos />);
    const usuario = userEvent.setup();
    const deAgenda = (await screen.findByText("Algo se trabó.")).closest<HTMLElement>(".ui-estado")!;
    await usuario.click(within(deAgenda).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(screen.queryByText("Algo se trabó.")).toBeNull());
    expect(titulo()).toHaveFocus();
    const dePedidos = screen.getByText(/No pudimos cargar los pedidos/).closest<HTMLElement>(".agenda-franja")!;
    await usuario.click(within(dePedidos).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(screen.queryByText(/No pudimos cargar los pedidos/)).toBeNull());
    expect(titulo()).toHaveFocus();
  });

  it("un día sin turnos muestra la grilla si alguien espera el hueco", async () => {
    backend({}, OWNER, []);
    await montar();
    expect(await hueco()).toBeInTheDocument();
    expect(screen.queryByText("Nadie todavía.")).toBeNull();
  });

  it("al cambiar de día no queda nada del anterior, y su respuesta tardía no pisa la nueva", async () => {
    const primera = retenida();
    backend({
      "GET /agenda": (_c, url) =>
        url.includes(DIA) ? primera.manejador() : agendaCon([libre("17:00", "18:00", 1, true, "2099-10-09")], "2099-10-09"),
    });
    await montar();
    await irA("2099-10-09");
    expect(await hueco()).toHaveAccessibleName(/14:00 a 15:00/);
    await primera.soltar(agendaCon([libre("14:00", "15:00")]));
    expect(screen.getAllByRole("button", { name: /Hueco libre/ })).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Hueco libre/ })).toHaveAccessibleName(/14:00 a 15:00/);
  });

  it("en el celular, tocar el hueco abre su hoja", async () => {
    conAncho(390);
    backend();
    const usuario = await montar();
    await usuario.click(await hueco());
    const dialogo = screen.getByRole("dialog", { name: "Hueco libre de 11:00 a 12:00 con Ana" });
    expect(within(dialogo).getByRole("button", { name: "Ofrecer este hueco" })).toBeInTheDocument();
    expect(within(dialogo).getByRole("article")).toHaveClass("ui-talon-detalle");
    await usuario.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await hueco()).toHaveFocus();
  });
});

describe("lo elegido al abrir", () => {
  beforeEach(() => conAncho(1366));
  const SIN_ELEGIR = "Tocá un turno o un hueco para verlo.";

  it("es el primer hueco que alguien espera, no el primero del día", async () => {
    backend({ "GET /agenda": [agendaCon([libre("12:00", "13:00", 0), libre("15:00", "16:00", 1), libre("18:00", "19:00", 3)])] });
    await montar();
    const talon = await panel();
    await waitFor(() => expect(talon).toHaveTextContent("12:00 a 13:00 · con Ana"));
    const [sinNadie, primero, segundo] = screen.getAllByRole("button", { name: /Hueco libre/ });
    expect(primero).toHaveAttribute("aria-current", "true");
    expect(primero).toHaveTextContent("1 en lista de espera");
    expect(segundo).toHaveTextContent("3 en lista de espera");
    expect(segundo).not.toHaveAttribute("aria-current");
    expect(sinNadie).toHaveTextContent("Sin reservar");
    expect(sinNadie).not.toHaveClass("bloque-espera");
  });

  it("un hueco que ya terminó no se elige aunque alguien lo esperara", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(`${DIA}T16:00:00+00:00`));
    backend({ "GET /agenda": [agendaCon([libre("14:00", "15:00", 2)])] });
    await montar();
    expect(await panel()).toHaveTextContent(SIN_ELEGIR);
    vi.useRealTimers();
  });

  it("si nadie espera ningún hueco no queda nada elegido, ni un turno", async () => {
    backend({ "GET /agenda": [agendaCon([libre("14:00", "15:00", 0)])] });
    await montar();
    const talon = await panel();
    expect(talon).toHaveTextContent(SIN_ELEGIR);
    expect(within(talon).queryByRole("heading")).toBeNull();
    expect(document.querySelector('.bloque[aria-current="true"]')).toBeNull();
  });
});

describe("el botón de la lista de espera", () => {
  beforeEach(() => conAncho(1366));
  const boton = () => screen.findByRole("button", { name: /^Lista de espera/ });

  it("dice cuántos esperan y va en la fila de Día y Semana", async () => {
    backend({ "GET /lista-espera": [espera([PEDIDO, { ...PEDIDO, id: "w-2" }])] });
    await montar();
    await waitFor(async () => expect(await boton()).toHaveTextContent("Lista de espera (2)"));
    expect((await boton()).closest(".agenda-barra")).not.toBeNull();
  });

  it.each([
    ["sin nadie", espera([])],
    ["si no se puede saber", { status: 503 }],
    ["sin permiso", { status: 403 }],
  ])("%s va sin número", async (_caso, respuesta) => {
    const b = backend({ "GET /lista-espera": [respuesta] });
    await montar();
    await waitFor(() => expect(b.cuantas("GET /lista-espera")).toBe(1));
    expect(await boton()).toHaveTextContent(/^Lista de espera$/);
  });

  it("al cerrar la hoja vuelve a contar", async () => {
    conAncho(390);
    backend({ "GET /lista-espera": [espera([]), espera([PEDIDO])] });
    const usuario = await montar();
    await usuario.click(await boton());
    await within(screen.getByRole("dialog")).findByText("Juana Inventada");
    await usuario.keyboard("{Escape}");
    await waitFor(async () => expect(await boton()).toHaveTextContent("Lista de espera (1)"));
    expect(await boton()).toHaveFocus();
  });
});

describe("el recordatorio con un pedido de cambio sin resolver", () => {
  it("no se ofrece: pediría confirmar un horario que quiere cambiar", async () => {
    conAncho(1366);
    const conCambio = {
      ...TURNO,
      starts_at_propuesto: `${DIA}T18:00:00+00:00`,
      ends_at_propuesto: `${DIA}T18:30:00+00:00`,
      cambio_pendiente_expira_at: `${DIA}T00:00:00+00:00`,
    };
    backend({ "GET /turnos/t-1": [{ cuerpo: { ...conCambio, notas: null } }] }, OWNER, [conCambio]);
    const usuario = await montar();
    await usuario.click((await screen.findAllByRole("button", { name: /Lucía/ }))[0] as HTMLElement);
    const talon = await panel();
    expect(within(talon).getByRole("button", { name: "Aprobar cambio" })).toBeInTheDocument();
    expect(within(talon).queryByRole("button", { name: "Mandar recordatorio" })).toBeNull();
  });
});

describe("la confirmación del cliente", () => {
  const CONFIRMO = { ...TURNO, cliente_confirmo: true };
  const detalle = { "GET /turnos/t-1": [{ cuerpo: { ...CONFIRMO, notas: null } }] };

  it("en la grilla va '✓' antes del nombre, y el talón dice que viene con el recordatorio secundario", async () => {
    conAncho(1366);
    backend(detalle, OWNER, [CONFIRMO]);
    const usuario = await montar();
    const bloque = await screen.findByRole("button", { name: /confirmó que viene Lucía/ });
    expect(bloque).toHaveTextContent("✓ confirmó que viene Lucía");
    await usuario.click(bloque);
    const talon = await panel();
    expect(within(talon).getByText("✓ Viene")).toBeInTheDocument();
    expect(within(talon).getByText("Confirmó desde su enlace.")).toBeInTheDocument();
    expect(within(talon).getByText("Agendado")).toBeInTheDocument();
    expect(within(talon).getByRole("button", { name: "Mandar recordatorio" })).toHaveClass("ui-boton-contorno");
  });

  it("sin confirmar no hay marca y el recordatorio sigue destacado", async () => {
    conAncho(1366);
    backend();
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    const talon = await panel();
    expect(screen.queryByRole("button", { name: /confirmó que viene/ })).toBeNull();
    expect(within(talon).queryByText("✓ Viene")).toBeNull();
    expect(within(talon).getByRole("button", { name: "Mandar recordatorio" })).toHaveClass("ui-boton-cliente");
  });

  it("también se marca en la semana", async () => {
    conAncho(1366);
    backend({}, OWNER, [CONFIRMO]);
    const usuario = await montar();
    await usuario.click(screen.getByRole("button", { name: "Semana" }));
    expect(await screen.findByRole("button", { name: /confirmó que viene Lucía/ })).toBeInTheDocument();
  });

  it("el filtro de estado dice 'Agendado' y sigue pidiendo `confirmed`", async () => {
    conAncho(1366);
    const b = backend();
    const usuario = await montar();
    await usuario.selectOptions(screen.getByLabelText("Estado"), "Agendado");
    await waitFor(() => expect(b.llamadas.some((l) => l.url.includes("estado=confirmed") && !l.url.includes("estado=pending"))).toBe(true));
    expect(screen.queryByText("Confirmado")).toBeNull();
  });
});

describe("ofrecer un hueco", () => {
  beforeEach(() => conAncho(1366));

  async function ofrecer() {
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: "Ofrecer este hueco" }));
    return { usuario, dialogo: screen.getByRole("dialog", { name: "Ofrecer este hueco" }) };
  }

  it("abrir WhatsApp no marca nada; el 'Sí' registra y queda 'Lista de espera avisada'", async () => {
    const borradores = retenida();
    const envio = retenida();
    const b = backend({
      "POST /mensajes/borradores/hueco": borradores.manejador,
      "POST /mensajes/envios": envio.manejador,
    });
    const abrir = vi.spyOn(window, "open").mockReturnValue(null);
    const { usuario, dialogo } = await ofrecer();

    expect(dialogo).toHaveTextContent("Cargando");
    await borradores.soltar({ cuerpo: { borradores: [BORRADOR], sin_telefono: [], restantes: 0 } });
    expect(b.llamadas.find((l) => l.clave === "POST /mensajes/borradores/hueco")?.cuerpo).toEqual({
      professional_id: "p-1",
      start_at: `${DIA}T14:00:00+00:00`,
      end_at: `${DIA}T15:00:00+00:00`,
    });
    await usuario.click(within(dialogo).getByRole("button", { name: "Abrir WhatsApp" }));
    expect(abrir).toHaveBeenCalledTimes(1);
    expect(b.cuantas("POST /mensajes/envios")).toBe(0);

    await usuario.click(within(dialogo).getByRole("button", { name: "Sí, lo envié" }));
    const guardando = within(dialogo).getByRole("button", { name: "Guardando…" });
    expect(guardando).toBeDisabled();
    expect(within(dialogo).getByRole("button", { name: "Todavía no" })).toBeDisabled();
    expect(within(dialogo).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await usuario.click(guardando);
    await usuario.keyboard("{Escape}");
    fireEvent.mouseDown(velo());
    expect(dialogo).toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas("POST /mensajes/envios")).toBe(1);

    await envio.soltar({ status: 201, cuerpo: { id: "e-1" } });
    expect(await within(dialogo).findByText("Listo, marcaste todos como enviados.")).toBeInTheDocument();
    await usuario.keyboard("{Escape}");
    const avisada = screen.getByRole("button", { name: "Lista de espera avisada" });
    expect(avisada).toHaveAttribute("aria-disabled", "true");
    expect(document.activeElement).not.toBe(document.body);
    await usuario.click(avisada);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("con personas para la tanda siguiente no queda avisada y se puede volver a ofrecer; con la última, sí", async () => {
    const siguiente = { ...BORRADOR, end_customer_id: "c-10", customer_name: "Lucía Inventada", aviso_hueco_id: "av-2" };
    backend({
      "POST /mensajes/borradores/hueco": [
        { cuerpo: { borradores: [BORRADOR], sin_telefono: [], restantes: 1 } },
        { cuerpo: { borradores: [siguiente], sin_telefono: [], restantes: 0 } },
      ],
      "POST /mensajes/envios": () => ({ status: 201, cuerpo: { id: "e-1" } }),
    });
    vi.spyOn(window, "open").mockReturnValue(null);
    const { usuario, dialogo } = await ofrecer();
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(within(dialogo).getByRole("button", { name: "Sí, lo envié" }));
    expect(await within(dialogo).findByText(/Queda 1 persona más en espera\./)).toBeInTheDocument();
    expect(within(dialogo).queryByText("Listo, marcaste todos como enviados.")).toBeNull();
    await usuario.keyboard("{Escape}");

    await usuario.click(screen.getByRole("button", { name: "Ofrecer este hueco" }));
    const segunda = screen.getByRole("dialog", { name: "Ofrecer este hueco" });
    expect(await within(segunda).findByRole("textbox", { name: "Mensaje para Lucía Inventada" })).toBeInTheDocument();
    await usuario.click(within(segunda).getByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(within(segunda).getByRole("button", { name: "Sí, lo envié" }));
    expect(await within(segunda).findByText("Listo, marcaste todos como enviados.")).toBeInTheDocument();
    await usuario.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Lista de espera avisada" })).toHaveAttribute("aria-disabled", "true");
  });

  it.each(["hueco_ocupado", "hueco_no_ofrecible"])("409 %s: lo explica, no ofrece reintentar y vuelve a pedir la agenda", async (codigo) => {
    const b = backend({
      "POST /mensajes/borradores/hueco": [{ status: 409, cuerpo: { detail: { codigo, mensaje: "Ese espacio cambió." } } }],
    });
    const { dialogo } = await ofrecer();
    // Hoy, el día elegido y la recarga que dispara el rechazo.
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent("Ese espacio cambió.");
    expect(within(dialogo).queryByRole("button", { name: "Reintentar" })).toBeNull();
    await waitFor(() => expect(b.cuantas("GET /agenda")).toBe(3));
  });

  it.each([
    ["en escritorio", 1366],
    ["en el celular", 390],
  ])("%s, si el hueco ya no está al cerrar la hoja, el foco va al título de la agenda", async (_donde, ancho) => {
    conAncho(ancho);
    let ocupado = false;
    backend({
      "GET /agenda": () => agendaCon(ocupado ? [] : [libre("14:00", "15:00")]),
      "POST /mensajes/borradores/hueco": () => {
        ocupado = true;
        return { status: 409, cuerpo: { detail: { codigo: "hueco_ocupado", mensaje: "Ese espacio cambió." } } };
      },
    });
    const usuario = await montar();
    if (ancho < 768) await usuario.click(await hueco());
    await usuario.click(await screen.findByRole("button", { name: "Ofrecer este hueco" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: /Hueco libre/ })).toBeNull());
    const hoja = screen.getByRole("dialog", { name: "Ofrecer este hueco" });
    // La hoja del hueco se fue por debajo: el foco no se escapa de la del mensaje.
    expect(hoja.contains(document.activeElement)).toBe(true);
    await usuario.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(titulo()).toHaveFocus();
  });

  it("a quien no tiene teléfono lo marca 'Sin teléfono' y, sin nadie a quien escribir, lo dice", async () => {
    backend({
      "POST /mensajes/borradores/hueco": [
        { cuerpo: { borradores: [], sin_telefono: [{ end_customer_id: "c-8", customer_name: "Nora Inventada" }], restantes: 0 } },
      ],
    });
    const { dialogo } = await ofrecer();
    expect(await within(dialogo).findByText("No hay a quién escribirle por WhatsApp.")).toBeInTheDocument();
    const persona = within(dialogo).getByRole("button", { name: /Nora Inventada/ });
    expect(persona).toHaveTextContent("Sin teléfono");
    expect(persona).toBeDisabled();
  });

  it("al reintentar el borrador, decir que no y confirmar, el foco no se pierde", async () => {
    backend({
      "POST /mensajes/borradores/hueco": [{ status: 503 }, { cuerpo: { borradores: [BORRADOR], sin_telefono: [], restantes: 0 } }],
      "POST /mensajes/envios": [{ status: 201, cuerpo: { id: "e-1" } }],
    });
    vi.spyOn(window, "open").mockReturnValue(null);
    const { usuario, dialogo } = await ofrecer();
    await usuario.click(await within(dialogo).findByRole("button", { name: "Reintentar" }));
    const abrir = await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" });
    expect(dialogo.contains(document.activeElement)).toBe(true);
    await usuario.click(abrir);
    await usuario.click(within(dialogo).getByRole("button", { name: "Todavía no" }));
    const otraVez = within(dialogo).getByRole("button", { name: "Abrir WhatsApp" });
    expect(otraVez).toHaveFocus();
    await usuario.click(otraVez);
    await usuario.click(within(dialogo).getByRole("button", { name: "Sí, lo envié" }));
    const final = await within(dialogo).findByText("Listo, marcaste todos como enviados.");
    await waitFor(() => expect(final).toHaveFocus());
  });

  it("ante un 500 al registrar no afirma nada y, al ver cómo quedó, cierra la hoja del mensaje", async () => {
    backend({
      "GET /hoy": [{ cuerpo: {} }],
      "POST /mensajes/borradores/hueco": [{ cuerpo: { borradores: [BORRADOR], sin_telefono: [], restantes: 0 } }],
      "POST /mensajes/envios": [{ status: 500 }],
    });
    vi.spyOn(window, "open").mockReturnValue(null);
    const { usuario, dialogo } = await ofrecer();
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    await usuario.click(within(dialogo).getByRole("button", { name: "Sí, lo envié" }));
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    expect(screen.queryByRole("button", { name: "Sí, lo envié" })).toBeNull();
    await usuario.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).not.toBe(document.body);
  });
});

describe("recordatorio del turno", () => {
  beforeEach(() => conAncho(1366));
  const RECORDATORIO = { ...BORRADOR, tipo: "recordatorio", aviso_hueco_id: null, booking_id: "t-1", end_customer_id: "c-1" };

  async function elegirTurno() {
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    return usuario;
  }

  it("se manda desde el talón y recién con el 'Sí' queda 'Recordatorio enviado'", async () => {
    const b = backend({
      "POST /mensajes/borradores/recordatorio": [{ cuerpo: RECORDATORIO }],
      "POST /mensajes/envios": [{ status: 201, cuerpo: { id: "e-1" } }],
    });
    vi.spyOn(window, "open").mockReturnValue(null);
    const usuario = await elegirTurno();
    await usuario.click(await screen.findByRole("button", { name: "Mandar recordatorio" }));
    const dialogo = screen.getByRole("dialog", { name: "Mandar recordatorio" });
    await usuario.click(await within(dialogo).findByRole("button", { name: "Abrir WhatsApp" }));
    expect(screen.queryByText("Recordatorio enviado")).toBeNull();
    await usuario.click(within(dialogo).getByRole("button", { name: "Sí, lo envié" }));
    await within(dialogo).findByText("Listo, marcaste todos como enviados.");
    expect(b.llamadas.find((l) => l.clave === "POST /mensajes/envios")?.cuerpo).toEqual({ tipo: "recordatorio", booking_id: "t-1" });
    await usuario.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Recordatorio enviado" })).toHaveAttribute("aria-disabled", "true");
    expect(document.activeElement).not.toBe(document.body);
  });

  it("en el celular, Escape cierra solo la hoja del mensaje y el foco vuelve al botón", async () => {
    conAncho(390);
    backend({ "POST /mensajes/borradores/recordatorio": [{ cuerpo: RECORDATORIO }] });
    const usuario = await elegirTurno();
    await usuario.click(await screen.findByRole("button", { name: "Mandar recordatorio" }));
    await screen.findByRole("button", { name: "Abrir WhatsApp" });
    await usuario.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toHaveAccessibleName("Turno de Lucía Pérez");
    expect(screen.getByRole("button", { name: "Mandar recordatorio" })).toHaveFocus();
  });

  it("si el servidor dice que ya se mandó, no se vuelve a abrir", async () => {
    backend({}, OWNER, [{ ...TURNO, recordatorio_enviado: true }]);
    const usuario = await elegirTurno();
    await usuario.click(await screen.findByRole("button", { name: "Recordatorio enviado" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("lista de espera", () => {
  beforeEach(() => conAncho(390));

  async function abrir() {
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /^Lista de espera/ }));
    return { usuario, dialogo: screen.getByRole("dialog", { name: "Lista de espera" }) };
  }

  it("sin una baja en curso se cierra con Escape y el foco vuelve al botón que la abrió", async () => {
    backend({ "GET /lista-espera": [espera([PEDIDO])] });
    const { usuario, dialogo } = await abrir();
    await within(dialogo).findByText("Juana Inventada");
    await usuario.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: /^Lista de espera/ })).toHaveFocus();
  });

  it("cargando, lista y vacía", async () => {
    const carga = retenida();
    backend({ "GET /lista-espera": carga.manejador });
    const { dialogo } = await abrir();
    expect(dialogo).toHaveTextContent("Cargando");
    await carga.soltar(espera([]));
    expect(await within(dialogo).findByText("No hay nadie esperando.")).toBeInTheDocument();
  });

  it("si falla la carga, avisa y deja reintentar", async () => {
    // La primera lectura es la del número del botón.
    const b = backend({ "GET /lista-espera": [{ status: 503 }, { status: 503 }, { status: 503 }, espera([PEDIDO])] });
    const { usuario, dialogo } = await abrir();
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent("No pudimos cargar la lista de espera.");
    // Si vuelve a fallar, el botón sigue ahí con el foco.
    await usuario.click(within(dialogo).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(b.cuantas("GET /lista-espera")).toBe(3));
    expect(within(dialogo).getByRole("button", { name: "Reintentar" })).toHaveFocus();
    await usuario.keyboard("{Enter}");
    expect(await within(dialogo).findByText("Juana Inventada")).toBeInTheDocument();
    // El botón ya no está: el foco queda en la hoja.
    expect(dialogo).toHaveFocus();
    expect(dialogo).toHaveTextContent("Corte · con cualquiera");
    expect(dialogo).toHaveTextContent("jue 8 · Tarde");
    expect(dialogo).toHaveTextContent("+5491155500109");
  });

  it("avisa si la lista viene cortada y nombra a quien no tiene nombre", async () => {
    const muchos = Array.from({ length: 200 }, (_, i) => ({ ...PEDIDO, id: `w-${i}`, customer_name: i ? `Persona ${i}` : null }));
    backend({ "GET /lista-espera": [espera(muchos)] });
    const { dialogo } = await abrir();
    expect(await within(dialogo).findByText("Se muestran los primeros 200 pedidos.")).toBeInTheDocument();
    expect(within(dialogo).getByRole("button", { name: "Dar de baja el pedido de Sin nombre del jue 8" })).toBeInTheDocument();
  });

  async function preguntar() {
    const { usuario, dialogo } = await abrir();
    await usuario.click(await within(dialogo).findByRole("button", { name: "Dar de baja el pedido de Juana Inventada del jue 8" }));
    const pregunta = screen.getByRole("alertdialog", { name: "¿Dar de baja a Juana Inventada?" });
    expect(pregunta).toHaveAccessibleDescription("Se borra su pedido para el jueves 8. No le avisamos.");
    expect(within(pregunta).getByRole("button", { name: "Volver" })).toHaveFocus();
    return { usuario, dialogo, pregunta };
  }

  it("'Volver' no da de baja y devuelve el foco", async () => {
    const b = backend({ "GET /lista-espera": [espera([PEDIDO])] });
    const { usuario, dialogo, pregunta } = await preguntar();
    await usuario.click(within(pregunta).getByRole("button", { name: "Volver" }));
    expect(within(dialogo).getByRole("button", { name: /Dar de baja el pedido/ })).toHaveFocus();
    expect(b.cuantas("DELETE /lista-espera/w-1")).toBe(0);
  });

  it("mientras da de baja no se cierra ni se repite; al terminar avisa y saca el pedido", async () => {
    const baja = retenida();
    const b = backend({ "GET /lista-espera": [espera([PEDIDO])], "DELETE /lista-espera/w-1": baja.manejador });
    const { usuario, dialogo, pregunta } = await preguntar();
    await usuario.click(within(pregunta).getByRole("button", { name: "Sí, dar de baja" }));
    const enCurso = within(pregunta).getByRole("button", { name: "Dando de baja…" });
    expect(enCurso).toBeDisabled();
    expect(within(pregunta).getByRole("button", { name: "Volver" })).toBeDisabled();
    expect(within(dialogo).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await usuario.click(enCurso);
    await usuario.keyboard("{Escape}");
    fireEvent.mouseDown(velo());
    expect(dialogo).toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas("DELETE /lista-espera/w-1")).toBe(1);
    await baja.soltar({ status: 204 });
    const hecho = within(dialogo).getByText("Listo, lo diste de baja.");
    expect(hecho).toHaveAttribute("role", "status");
    expect(hecho).toHaveFocus();
    expect(within(dialogo).getByText("No hay nadie esperando.")).toBeInTheDocument();
  });

  it("sin respuesta al dar de baja no ofrece repetir, y sin conexión el botón queda", async () => {
    let lecturas = 0;
    const b = backend({
      "GET /lista-espera": () => {
        lecturas += 1;
        // La primera es la del número del botón y la segunda, la de la hoja.
        if (lecturas === 3) return Promise.reject(new TypeError("Failed to fetch"));
        return espera(lecturas <= 2 ? [PEDIDO] : []);
      },
      "DELETE /lista-espera/w-1": () => Promise.reject(new TypeError("Failed to fetch")),
    });
    const { usuario, dialogo } = await preguntar();
    await usuario.click(screen.getByRole("button", { name: "Sí, dar de baja" }));
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    const ver = within(aviso).getByRole("button", { name: "Ver cómo quedó" });
    expect(ver).toHaveFocus();
    await usuario.click(ver);
    expect(await within(aviso).findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    expect(within(aviso).getByRole("button", { name: "Ver cómo quedó" })).toHaveFocus();
    // Escape hace lo mismo que el único botón.
    await usuario.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(await within(dialogo).findByText("No hay nadie esperando.")).toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas("DELETE /lista-espera/w-1")).toBe(1);
  });

  it.each([
    [409, "El pedido ya estaba cerrado", "Juana Inventada: El pedido ya estaba cerrado"],
  ])("con un %i lo explica y vuelve a pedir la lista", async (status, mensaje, texto) => {
    // Con los estilos de verdad: lo que recibe el foco tiene que estar a la vista.
    const estilos = document.head.appendChild(document.createElement("style"));
    escribirHoja(estilos, readFileSync(join(process.cwd(), "src/paginas/turnos/agenda.css"), "utf-8"));
    const b = backend({
      "GET /lista-espera": [espera([PEDIDO]), espera([PEDIDO]), espera([])],
      "DELETE /lista-espera/w-1": [{ status, cuerpo: { detail: { codigo: "pedido_cerrado", mensaje } } }],
    });
    const { usuario, dialogo } = await preguntar();
    await usuario.click(screen.getByRole("button", { name: "Sí, dar de baja" }));
    expect(await within(dialogo).findByRole("alert")).toHaveTextContent(texto);
    expect(await within(dialogo).findByText("No hay nadie esperando.")).toBeInTheDocument();
    // El número del botón, la hoja y, tras el rechazo, las dos otra vez.
    expect(b.cuantas("GET /lista-espera")).toBe(4);
    expect(within(dialogo).getByRole("alert")).toHaveFocus();
    expect(getComputedStyle(document.activeElement!).display).not.toBe("none");
    expect(getComputedStyle(dialogo.querySelector(".espera-estado")!).display).toBe("none");
    estilos.remove();
  });
});

describe("notas en el talón", () => {
  beforeEach(() => conAncho(1366));
  const ficha = (notas: string | null): RespuestaFalsa => ({ cuerpo: { id: "c-1", notas } });
  const campo = () => screen.findByRole("textbox", { name: "Notas internas" });

  async function elegirTurno() {
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    return usuario;
  }

  it("cargando, error con reintento y después el campo con su ayuda", async () => {
    const carga = retenida();
    let intentos = 0;
    backend({
      "GET /turnos/t-1": () => (++intentos === 1 ? carga.manejador() : { cuerpo: { ...TURNO, notas: "Prefiere la mañana" } }),
    });
    const usuario = await elegirTurno();
    // Antes de los 300 ms solo está ocupado; después aparece el texto.
    expect(screen.queryByText("Cargando las notas…")).toBeNull();
    expect((await screen.findByText("Cargando las notas…")).closest("[aria-busy]")).toHaveAttribute("aria-busy", "true");
    await carga.soltar({ status: 503 });
    expect(screen.getByRole("alert")).toHaveTextContent("No pudimos cargar las notas.");
    await usuario.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await campo()).toHaveValue("Prefiere la mañana");
    expect(await campo()).toHaveFocus();
    expect(await campo()).toHaveAccessibleDescription("Solo las ve tu negocio. No deben cargarse datos de salud ni otros sensibles.");
    expect(await campo()).toHaveAttribute("maxLength", "1000");
  });

  it("se guardan al salir del campo, y solo si cambiaron", async () => {
    const guardado = retenida();
    const b = backend({ "GET /clientes/c-1": [ficha("Alérgica al látex")], "PATCH /clientes/c-1": guardado.manejador });
    const usuario = await elegirTurno();
    await usuario.click(await campo());
    await usuario.tab();
    expect(b.cuantas("GET /clientes/c-1")).toBe(0);
    await usuario.type(await campo(), " y al níquel");
    await usuario.tab();
    expect(await screen.findByText("Guardando…")).toHaveAttribute("aria-live", "polite");
    await usuario.click(await campo());
    await usuario.tab();
    await guardado.soltar({ cuerpo: {} });
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(1);
    expect(b.llamadas.find((l) => l.clave === "PATCH /clientes/c-1")?.cuerpo).toEqual({ notas: "Alérgica al látex y al níquel" });
  });

  /** Escribe sobre una nota que otra persona cambió mientras tanto, hasta que aparece el choque. */
  async function chocar(extra: Rutas = {}) {
    const b = backend({ "GET /clientes/c-1": [ficha("Lo de otra persona")], "PATCH /clientes/c-1": [{ cuerpo: {} }], ...extra });
    const usuario = await elegirTurno();
    await usuario.type(await campo(), " y algo mío");
    await usuario.tab();
    expect(await screen.findByRole("alert")).toHaveTextContent("Alguien cambió esta nota mientras la editabas.");
    return { b, usuario };
  }
  const mio = () => screen.getByRole("textbox", { name: "Lo tuyo, sin guardar" });

  it("si otra persona las cambió, muestra las dos, esconde las acciones del turno y no guarda nada", async () => {
    const { b, usuario } = await chocar();
    expect(screen.getByRole("group", { name: "Ahora dice" })).toHaveTextContent("Lo de otra persona");
    expect(mio()).toHaveValue("Alérgica al látex y algo mío");
    expect(screen.queryByRole("button", { name: /Mover|Cancelar turno/ })).toBeNull();
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
    await usuario.click(screen.getByRole("button", { name: "Quedarme con la otra" }));
    expect(await campo()).toHaveValue("Lo de otra persona");
    expect(await campo()).toHaveFocus();
    expect(screen.getByRole("button", { name: "Cancelar turno" })).toBeInTheDocument();
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  const salidas = [
    ["con Escape", 390, (u: ReturnType<typeof userEvent.setup>) => u.keyboard("{Escape}")],
    ["con el botón de cerrar", 390, (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Cerrar" }))],
    ["pasando a la semana", 1366, (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Semana" }))],
    ["eligiendo el hueco", 1366, (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: /Hueco libre/ }))],
  ] as const;

  /** Deja el guardado en vuelo (la relectura sin responder) e intenta irse. */
  async function irseGuardando(ancho: number, salir: (u: ReturnType<typeof userEvent.setup>) => Promise<void>) {
    conAncho(ancho);
    const lectura = retenida();
    const b = backend({ "GET /clientes/c-1": lectura.manejador, "PATCH /clientes/c-1": [{ cuerpo: {} }] });
    const usuario = await elegirTurno();
    await usuario.type(await campo(), " y algo mío");
    await salir(usuario);
    return { b, usuario, lectura };
  }

  it.each(salidas)("con el guardado en vuelo no se va; si había un choque, queda a la vista (%s)", async (_que, ancho, salir) => {
    const { b, lectura } = await irseGuardando(ancho, salir);
    expect(await campo()).toHaveValue("Alérgica al látex y algo mío");
    await lectura.soltar(ficha("Lo de otra persona"));
    expect(mio()).toHaveValue("Alérgica al látex y algo mío");
    expect(screen.getByRole("group", { name: "Ahora dice" })).toHaveTextContent("Lo de otra persona");
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it.each(salidas)("con el guardado en vuelo, cuando entra se va solo (%s)", async (_que, ancho, salir) => {
    const { b, lectura } = await irseGuardando(ancho, salir);
    expect(screen.getByRole("textbox", { name: "Notas internas" })).toBeInTheDocument();
    await lectura.soltar(ficha("Alérgica al látex"));
    await waitFor(() => expect(screen.queryByDisplayValue("Alérgica al látex y algo mío")).toBeNull());
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(1);
  });

  it("un guardado que no vuelve no deja la hoja trabada: pasado el plazo, cerrar pregunta", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { usuario } = await irseGuardando(390, (u) => u.keyboard("{Escape}"));
      await act(() => vi.advanceTimersByTimeAsync(16_000));
      expect(screen.getByRole("alert")).toHaveTextContent("No se guardaron. Probá de nuevo.");
      await usuario.keyboard("{Escape}");
      const pregunta = screen.getByRole("alertdialog", { name: "¿Salir sin guardar tu nota?" });
      await usuario.click(within(pregunta).getByRole("button", { name: "Sí, salir" }));
      expect(screen.queryByRole("textbox", { name: "Notas internas" })).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("'Guardar la mía' reemplaza recién cuando la persona lo pide", async () => {
    const { b, usuario } = await chocar();
    await usuario.click(screen.getByRole("button", { name: "Guardar la mía" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(await campo()).toHaveFocus();
    expect(b.llamadas.find((l) => l.clave === "PATCH /clientes/c-1")?.cuerpo).toEqual({ notas: "Alérgica al látex y algo mío" });
  });

  it.each([
    ["ancho de celular, con Escape", 390, (u: ReturnType<typeof userEvent.setup>) => u.keyboard("{Escape}")],
    [
      "en el panel, tocando otra cosa",
      1366,
      (u: ReturnType<typeof userEvent.setup>) => u.click(screen.getByRole("button", { name: "Semana" })),
    ],
  ])("cerrar pregunta antes de descartar (%s)", async (_que, ancho, cerrar) => {
    conAncho(ancho);
    const { b, usuario } = await chocar();
    await cerrar(usuario);
    let pregunta = screen.getByRole("alertdialog", { name: "¿Salir sin guardar tu nota?" });
    expect(within(pregunta).getByRole("button", { name: "Volver" })).toHaveFocus();
    await usuario.click(within(pregunta).getByRole("button", { name: "Volver" }));
    expect(mio()).toHaveValue("Alérgica al látex y algo mío");
    await cerrar(usuario);
    pregunta = screen.getByRole("alertdialog");
    await usuario.click(within(pregunta).getByRole("button", { name: "Sí, salir" }));
    expect(screen.queryByRole("textbox", { name: "Lo tuyo, sin guardar" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it.each([
    ["entró", "Alérgica al látex!", "Guardado"],
    ["no entró", "Alérgica al látex", "No se guardaron. Probá de nuevo."],
    ["hay otra cosa", "Lo de otra persona", "Alguien cambió esta nota mientras la editabas."],
  ])("sin respuesta al guardar, al ver cómo quedó: %s", async (_que, quedo, texto) => {
    let lecturas = 0;
    const b = backend({
      "GET /clientes/c-1": () => ficha(++lecturas === 1 ? "Alérgica al látex" : quedo),
      "PATCH /clientes/c-1": [{ status: 500 }],
    });
    const usuario = await elegirTurno();
    await usuario.type(await campo(), "!");
    await usuario.tab();
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    expect(screen.queryByRole("button", { name: "Reintentar" })).toBeNull();
    await usuario.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText(texto)).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("textbox")).toHaveValue("Alérgica al látex!");
    expect(screen.getByRole("textbox")).toHaveFocus();
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(1);
  });

  it("'Reintentar' el guardado deja el foco en el campo", async () => {
    backend({ "GET /clientes/c-1": [{ status: 503 }, ficha("Alérgica al látex")], "PATCH /clientes/c-1": [{ cuerpo: {} }] });
    const usuario = await elegirTurno();
    await usuario.type(await campo(), "!");
    await usuario.tab();
    await usuario.click(await screen.findByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(await campo()).toHaveFocus();
  });

  it.each([
    ["GET", { "GET /clientes/c-1": [{ status: 503 }] }, "No se guardaron. Probá de nuevo."],
    [
      "validación",
      {
        "GET /clientes/c-1": [ficha("Alérgica al látex")],
        "PATCH /clientes/c-1": [{ status: 422, cuerpo: { detail: { codigo: "notas_invalidas", mensaje: "Esas notas no se pueden guardar." } } }],
      },
      "Esas notas no se pueden guardar.",
    ],
  ])("si falla (%s) lo dice y deja reintentar", async (_que, rutas, texto) => {
    backend(rutas as Rutas);
    const usuario = await elegirTurno();
    await usuario.type(await campo(), "!");
    await usuario.tab();
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
    expect(await campo()).toHaveValue("Alérgica al látex!");
  });

  it("cerrar la hoja con Escape guarda, y si no se sabe cómo salió la hoja se queda y lo dice", async () => {
    conAncho(390);
    const b = backend({ "GET /clientes/c-1": [ficha("Alérgica al látex")], "PATCH /clientes/c-1": [{ status: 500 }] });
    const usuario = await elegirTurno();
    await usuario.type(await campo(), "!");
    await usuario.keyboard("{Escape}");
    expect(await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Notas internas" })).toHaveValue("Alérgica al látex!");
    expect(b.cuantas("PATCH /clientes/c-1")).toBe(1);
  });
});

describe("rechazar con motivo", () => {
  const PENDIENTE = { ...TURNO, status: "pending", pending_expires_at: `${DIA}T00:00:00+00:00` };

  it("mientras confirma, el motivo queda deshabilitado", async () => {
    conAncho(1366);
    const respuesta = retenida();
    backend({ "POST /turnos/t-1/rechazar": respuesta.manejador }, OWNER, [PENDIENTE]);
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    await usuario.click(await screen.findByRole("button", { name: "Rechazar" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, rechazar" }));
    expect(screen.getByRole("textbox", { name: "Motivo (opcional)" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
  });

  it.each([
    ["Ese día no abrimos", { motivo: "Ese día no abrimos" }],
    ["", undefined],
  ])("motivo '%s'", async (motivo, cuerpo) => {
    conAncho(1366);
    const b = backend({ "POST /turnos/t-1/rechazar": [{ cuerpo: { ...PENDIENTE, status: "cancelled", aviso: "programado" } }] }, OWNER, [PENDIENTE]);
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    await usuario.click(await screen.findByRole("button", { name: "Rechazar" }));
    expect(screen.getByText("El cliente lo puede ver en Mis turnos.")).toBeInTheDocument();
    if (motivo) await usuario.type(screen.getByRole("textbox", { name: "Motivo (opcional)" }), motivo);
    await usuario.click(screen.getByRole("button", { name: "Sí, rechazar" }));
    await waitFor(() => expect(b.cuantas("POST /turnos/t-1/rechazar")).toBe(1));
    expect(b.llamadas.find((l) => l.clave === "POST /turnos/t-1/rechazar")?.cuerpo).toEqual(cuerpo);
  });
});

describe("notas sin guardar al salir de la pantalla", () => {
  it("un enlace pregunta antes, y 'Seguir editando' deja lo escrito", async () => {
    conAncho(1366);
    const retenidas = retenida();
    backend({ "GET /clientes/c-1": retenidas.manejador });
    montarConSesion(
      <>
        <a href="/clientes">Clientes</a>
        <PaginaTurnos />
      </>,
    );
    const usuario = userEvent.setup();
    await irA(DIA);
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    await usuario.type(await screen.findByRole("textbox", { name: "Notas internas" }), " y más");
    await usuario.click(screen.getByRole("link", { name: "Clientes" }));
    expect(await screen.findByText("Tenés cambios sin guardar.")).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Seguir editando" }));
    expect(screen.queryByText("Tenés cambios sin guardar.")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Notas internas" })).toHaveValue("Alérgica al látex y más");
  });
});

describe("respuesta perdida en una acción sobre el turno", () => {
  beforeEach(() => conAncho(390));

  const HORA = { starts_at_propuesto: `${DIA}T15:00:00+00:00`, ends_at_propuesto: `${DIA}T15:30:00+00:00`, cambio_pendiente_expira_at: `${DIA}T00:00:00+00:00` };
  const CONFIRMADO = TURNO;
  const PENDIENTE = { ...TURNO, status: "pending", pending_expires_at: `${DIA}T00:00:00+00:00` };
  const CON_CAMBIO = { ...TURNO, ...HORA };
  const PASADO = { ...TURNO, start_at: "2020-10-08T13:00:00+00:00", end_at: "2020-10-08T13:30:00+00:00" };

  type Paso = { boton: string; confirmar?: string };
  const ACCIONES: [string, Record<string, unknown>, string, Paso, Record<string, unknown>][] = [
    ["aprobar", PENDIENTE, "aprobar", { boton: "Aprobar" }, { status: "confirmed", pending_expires_at: null }],
    ["rechazar", PENDIENTE, "rechazar", { boton: "Rechazar", confirmar: "Sí, rechazar" }, { status: "cancelled" }],
    ["cancelar", CONFIRMADO, "cancelar", { boton: "Cancelar turno", confirmar: "Sí, cancelar" }, { status: "cancelled" }],
    ["mover", CONFIRMADO, "mover", { boton: "Mover", confirmar: "Guardar cambio" }, { start_at: `${DIA}T16:00:00+00:00` }],
    ["completar", PASADO, "completar", { boton: "Marcar completado", confirmar: "Sí" }, { status: "completed" }],
    ["aprobar el cambio", CON_CAMBIO, "cambio/aprobar", { boton: "Aprobar cambio" }, { starts_at_propuesto: null }],
    ["rechazar el cambio", CON_CAMBIO, "cambio/rechazar", { boton: "Rechazar cambio", confirmar: "Sí, rechazar" }, { starts_at_propuesto: null }],
  ];
  const FALLAS: [string, () => RespuestaFalsa | Promise<RespuestaFalsa>][] = [
    ["red caída", () => Promise.reject(new TypeError("Failed to fetch"))],
    ["500", () => ({ status: 500, cuerpo: {} })],
  ];

  describe.each(FALLAS)("con %s", (_falla, falla) => {
    it.each(ACCIONES)("%s: no afirma que no se hizo, relee y no se puede repetir lo aplicado", async (_n, turno, ruta, paso, despues) => {
      let actual: Record<string, unknown> = turno;
      const dia = String(turno["start_at"]).slice(0, 10);
      const b = backend({
        "GET /turnos": (_c, url) => ({
          cuerpo: {
            turnos: url.includes("cambio_pendiente") ? (actual["starts_at_propuesto"] ? [actual] : []) : url.includes("estado=pending&") && !url.includes("estado=confirmed") ? [] : [actual],
            limite: 200,
            offset: 0,
          },
        }),
        // La acción se aplica, pero la respuesta se pierde.
        [`POST /turnos/t-1/${ruta}`]: () => {
          actual = { ...actual, ...despues };
          return falla();
        },
      });
      montarConSesion(<PaginaTurnos />);
      const usuario = userEvent.setup();
      await irA(dia);
      await usuario.click((await screen.findAllByRole("button", { name: /Lucía/ }))[0]!);
      const hoja = screen.getByRole("dialog");
      const boton = await within(hoja).findByRole("button", { name: paso.boton });
      const lecturas = b.cuantas("GET /turnos");
      await usuario.click(boton);
      if (paso.confirmar) await usuario.click(within(hoja).getByRole("button", { name: paso.confirmar }));
      const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
      expect(screen.queryByText(/No se guardó/)).toBeNull();
      await usuario.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
      await waitFor(() => expect(b.cuantas("GET /turnos")).toBeGreaterThan(lecturas));
      await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
      // Lo releído es lo que quedó: la acción ya no se ofrece (o, al mover, se ve el horario nuevo).
      if (ruta === "mover") expect(await screen.findByText(/13:00 a/)).toBeInTheDocument();
      else await waitFor(() => expect(screen.queryByRole("button", { name: paso.boton })).toBeNull());
      expect(b.cuantas(`POST /turnos/t-1/${ruta}`)).toBe(1);
    });

    it("crear: relee y el reintento lleva la misma clave", async () => {
      const claves: string[] = [];
      let intento = 0;
      const b = backend({
        "GET /clientes": [{ cuerpo: { clientes: [{ id: "c-1", name: "Lucía Pérez", phone: null, sin_cliente_identificable: false }] } }],
        "GET /servicios": [{ cuerpo: [{ id: "s-1", name: "Corte", duration_minutes: 30, is_active: true }] }],
        "GET /profesionales/p-1/servicios": [{ cuerpo: [{ professional_id: "p-1", service_id: "s-1" }] }],
        "POST /turnos": () => (++intento === 1 ? falla() : { status: 201, cuerpo: { ...TURNO, aviso: "no_aplica" } }),
      });
      const usuario = await montar();
      await usuario.click(await screen.findByRole("button", { name: "Nuevo turno" }));
      let hoja = screen.getByRole("dialog", { name: "Nuevo turno" });
      await usuario.selectOptions(within(hoja).getByLabelText("Cliente"), "c-1");
      await usuario.selectOptions(within(hoja).getByLabelText("Servicio"), "s-1");
      await usuario.selectOptions(within(hoja).getByLabelText("Profesional"), "p-1");
      fireEvent.change(within(hoja).getByLabelText("Día y hora (Buenos Aires)"), { target: { value: `${DIA}T12:00` } });
      const lecturas = b.cuantas("GET /turnos");
      await usuario.click(within(hoja).getByRole("button", { name: "Crear turno" }));
      const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
      await usuario.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
      await waitFor(() => expect(b.cuantas("GET /turnos")).toBeGreaterThan(lecturas));
      await usuario.click(screen.getByRole("button", { name: "Nuevo turno" }));
      hoja = screen.getByRole("dialog", { name: "Nuevo turno" });
      await usuario.click(within(hoja).getByRole("button", { name: "Crear turno" }));
      expect(await within(hoja).findByText("Turno creado.")).toBeInTheDocument();
      for (const l of b.llamadas) if (l.clave === "POST /turnos") claves.push(l.claveIdempotencia ?? "");
      expect(claves).toHaveLength(2);
      expect(claves[1]).toBe(claves[0]);
    });
  });

  it("un rechazo seguro (403) se muestra junto a los botones, sin decir que no se pudo confirmar", async () => {
    backend({ "POST /turnos/t-1/cancelar": [{ status: 403, cuerpo: { detail: { codigo: "sin_permiso", mensaje: "Falta" } } }] });
    const usuario = await montar();
    await usuario.click(await screen.findByRole("button", { name: /Lucía/ }));
    await usuario.click(await screen.findByRole("button", { name: "Cancelar turno" }));
    await usuario.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No tenés permiso para hacer este cambio");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});

describe("área táctil, con las hojas de estilo de verdad", () => {
  const HOJAS = [
    "compartido/ui/tokens.css",
    "compartido/ui/base.css",
    "compartido/ui/componentes.css",
    "compartido/turnos/turnos.css",
    "compartido/notas.css",
    "compartido/mensajes/mensajes.css",
    "paginas/turnos/agenda.css",
  ];
  it("lo nuevo mide al menos 44 px", async () => {
    conAncho(390);
    const estilo = document.createElement("style");
    escribirHoja(estilo, HOJAS.map((h) => readFileSync(join(import.meta.dirname, "../..", h), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")).join("\n"));
    document.head.append(estilo);
    const medir = (elementos: Element[]) =>
      elementos
        .filter((e) => !(pixeles(e, "min-height") >= 44))
        .map((e) => `${e.tagName} ${e.className} ${e.textContent} → ${calculado(e, "min-height")}`);
    backend({ "GET /lista-espera": [espera([PEDIDO])] });
    const usuario = await montar();
    await usuario.click(await hueco());
    expect(medir([await hueco(), ...screen.getByRole("dialog").querySelectorAll("button, textarea")])).toEqual([]);
    await usuario.keyboard("{Escape}");
    await usuario.click(screen.getByRole("button", { name: /Lucía/ }));
    await screen.findByRole("textbox", { name: "Notas internas" });
    expect(medir([...screen.getByRole("dialog").querySelectorAll("button, textarea")])).toEqual([]);
    await usuario.keyboard("{Escape}");
    await usuario.click(screen.getByRole("button", { name: /^Lista de espera/ }));
    await usuario.click(await screen.findByRole("button", { name: /Dar de baja el pedido/ }));
    expect(medir([...screen.getByRole("dialog").querySelectorAll("button"), ...screen.getByRole("alertdialog").querySelectorAll("button")])).toEqual([]);
    estilo.remove();
  });
});
