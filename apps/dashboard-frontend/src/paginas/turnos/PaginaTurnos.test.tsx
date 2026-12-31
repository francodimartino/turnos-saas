import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { conAncho } from "../../test/medios";
import { montarConSesion, montarPantalla } from "../../test/montar";
import { PaginaTurnos } from "./PaginaTurnos";

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SOLO_VER = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });

const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };
const BETO = { id: "p-2", name: "Beto", is_active: true, tenant_user_id: null };
const CORTE = { id: "s-1", name: "Corte", duration_minutes: 30, price: "1500.00", deposit_amount: null, is_active: true };
const COLOR = { id: "s-2", name: "Color", duration_minutes: 60, price: "5000.00", deposit_amount: null, is_active: true };
const LUCIA = { id: "c-1", name: "Lucía Pérez", phone: "+5491155500101", sin_cliente_identificable: false };
const ANONIMO = { id: "c-2", name: null, phone: null, sin_cliente_identificable: true };

/** Días de prueba: lejos en el futuro (todavía no empezó) y en el pasado (ya empezó), sin depender del reloj. */
const DIA = "2099-10-08"; // jueves
const DIA_PASADO = "2020-10-08"; // jueves

const base = {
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
};
// 13:00 UTC = 10:00 en Buenos Aires.
const turno = (datos: Record<string, unknown>, dia = DIA, hora = "13") => ({
  ...base,
  start_at: `${dia}T${hora}:00:00+00:00`,
  end_at: `${dia}T${hora}:30:00+00:00`,
  status: "confirmed",
  ...datos,
});
const CONFIRMADO = turno({ id: "t-1" });
const PENDIENTE = turno(
  {
    id: "t-2",
    professional_id: "p-2",
    professional_name: "Beto",
    customer_name: "Diego Ruiz",
    status: "pending",
    pending_expires_at: "2099-10-07T12:00:00+00:00",
  },
  DIA,
  "14",
);
const ANONIMIZADO = turno({ id: "t-3", end_customer_id: "c-2", customer_name: null, sin_cliente_identificable: true }, DIA, "16");

type Rutas = Parameters<typeof instalarBackend>[0];
type Turno = Record<string, unknown>;

const lista = (turnos: Turno[]): RespuestaFalsa => ({ cuerpo: { turnos, limite: 200, offset: 0 } });

/** `GET /turnos` simulado: los pedidos nuevos piden solo `estado=pending`; los cambios, `cambio_pendiente`. */
function turnosDe(estado: { agenda: Turno[]; pendientes?: Turno[]; cambios?: Turno[] }) {
  return (_cuerpo: unknown, url: string) => {
    if (url.includes("cambio_pendiente=true")) return lista(estado.cambios ?? []);
    const estados = new URL(url, "http://x").searchParams.getAll("estado");
    return lista(estados.join() === "pending" ? (estado.pendientes ?? []) : estado.agenda);
  };
}

function backend(extra: Rutas = {}, sesion = OWNER) {
  return instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /profesionales": [{ cuerpo: [ANA, BETO] }],
    "GET /servicios": [{ cuerpo: [CORTE, COLOR] }],
    "GET /clientes": [{ cuerpo: { clientes: [LUCIA, ANONIMO] } }],
    "GET /profesionales/p-1/servicios": [
      { cuerpo: [{ professional_id: "p-1", service_id: "s-1", confirmation_mode: "auto" }] },
    ],
    "GET /profesionales/p-2/servicios": [
      {
        cuerpo: [
          { professional_id: "p-2", service_id: "s-1", confirmation_mode: "approval" },
          { professional_id: "p-2", service_id: "s-2", confirmation_mode: "approval" },
        ],
      },
    ],
    "GET /turnos": turnosDe({ agenda: [CONFIRMADO, PENDIENTE, ANONIMIZADO], pendientes: [PENDIENTE] }),
    "GET /reglas-disponibilidad": [{ cuerpo: [] }],
    "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
    "GET /packs": [{ cuerpo: { packs: [] } }],
    ...extra,
  });
}

const agenda = () => screen.findByRole("region", { name: "Agenda" });

async function irA(dia: string) {
  const a = await agenda();
  fireEvent.change(within(a).getByLabelText("Fecha"), { target: { value: dia } });
  return a;
}

/** Monta la pantalla parada en el día de prueba. */
async function montar(dia = DIA) {
  const u = userEvent.setup();
  montarConSesion(<PaginaTurnos />);
  const a = await irA(dia);
  return { u, a };
}

/** En el celular: toca el bloque de la grilla y devuelve la hoja con el talón. */
async function abrir(u: ReturnType<typeof userEvent.setup>, a: HTMLElement, bloque: RegExp) {
  await u.click(await within(a).findByRole("button", { name: bloque }));
  return screen.findByRole("dialog");
}

const consultasDeAgenda = (b: ReturnType<typeof backend>) =>
  b.llamadas.filter((l) => l.clave === "GET /turnos" && l.url.includes("estado=confirmed"));

describe("agenda por día", () => {
  it("en computadora muestra una columna por profesional, con el pedido rayado y sin pedir los cancelados", async () => {
    conAncho(1366);
    const b = backend();
    const { a } = await montar();
    expect(await within(a).findByRole("heading", { level: 1 })).toHaveTextContent("Jueves 8, turno por turno");
    const deAna = await within(a).findByRole("group", { name: "Ana" });
    const deBeto = within(a).getByRole("group", { name: "Beto" });
    expect(within(deAna).getByRole("button", { name: /Lucía P\.\s*Corte\s*10:00/ })).toBeInTheDocument();
    expect(within(deAna).getByRole("button", { name: /sin cliente identificable/ })).toBeInTheDocument();
    expect(within(deBeto).getByRole("button", { name: /Por aprobar · Corte/ })).toHaveClass("rayado-por-aprobar");
    expect(consultasDeAgenda(b).at(-1)?.url).not.toContain("cancelled");
  });

  it("en computadora, sin huecos esperados, no hay nada elegido hasta tocar un turno", async () => {
    conAncho(1366);
    backend();
    const { u, a } = await montar();
    const panel = await within(a).findByRole("complementary", { name: "El talón que tocaste" });
    expect(within(panel).getByText("Tocá un turno o un hueco para verlo.")).toBeInTheDocument();
    await u.click(within(a).getByRole("button", { name: /Lucía P\./ }));
    expect(await within(panel).findByRole("heading", { name: "Lucía Pérez" })).toBeInTheDocument();
    expect(within(panel).getByText("10:00 a 10:30 · con Ana")).toBeInTheDocument();
    expect(within(panel).getByRole("article")).toHaveClass("ui-talon-detalle");
    await u.click(within(a).getByRole("button", { name: /Diego R\./ }));
    expect(within(panel).getByRole("heading", { name: "Diego Ruiz" })).toBeInTheDocument();
    expect(panel).toHaveFocus();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("en el celular muestra un profesional por vez", async () => {
    backend();
    const { u, a } = await montar();
    expect(await within(a).findByRole("group", { name: "Ana" })).toBeInTheDocument();
    expect(within(a).queryByRole("group", { name: "Beto" })).toBeNull();
    await u.click(within(a).getByRole("button", { name: "Beto" }));
    expect(within(a).getByRole("group", { name: "Beto" })).toBeInTheDocument();
    expect(within(a).getByRole("button", { name: "Beto" })).toHaveAttribute("aria-pressed", "true");
  });

  it("la hoja del talón atrapa el foco, se cierra con Escape o el velo y devuelve el foco al bloque", async () => {
    backend();
    const { u, a } = await montar();
    const bloque = await within(a).findByRole("button", { name: /Lucía P\./ });
    await u.click(bloque);
    const hoja = screen.getByRole("dialog", { name: "Turno de Lucía Pérez" });
    expect(hoja).toHaveFocus();
    for (let i = 0; i < 8; i++) {
      await u.tab();
      expect(hoja).toContainElement(document.activeElement as HTMLElement);
    }
    await u.tab({ shift: true });
    expect(hoja).toContainElement(document.activeElement as HTMLElement);
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(bloque).toHaveFocus();
    await u.click(bloque);
    fireEvent.mouseDown(screen.getByRole("dialog").parentElement as HTMLElement);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("antes de la hora solo se puede mover y cancelar", async () => {
    backend();
    const { u, a } = await montar();
    const hoja = await abrir(u, a, /Lucía P\./);
    expect(within(hoja).getByRole("button", { name: "Mover" })).toBeEnabled();
    expect(within(hoja).getByRole("button", { name: "Cancelar turno" })).toBeEnabled();
    expect(within(hoja).queryByRole("button", { name: "Marcar completado" })).toBeNull();
    expect(within(hoja).getByRole("button", { name: "Mandar recordatorio" })).toBeEnabled();
  });

  it("desde la hora de inicio se puede completar, con confirmación, y queda el sello HECHO sin acciones", async () => {
    const empezado = turno({ id: "t-1" }, DIA_PASADO);
    let hecho = false;
    const b = backend({
      "GET /turnos": (c, url) => turnosDe({ agenda: [hecho ? { ...empezado, status: "completed" } : empezado] })(c, url),
      "POST /turnos/t-1/completar": () => {
        hecho = true;
        return { cuerpo: { ...empezado, status: "completed", aviso: "no_aplica" } };
      },
    });
    const { u, a } = await montar(DIA_PASADO);
    const hoja = await abrir(u, a, /Lucía P\./);
    await u.click(within(hoja).getByRole("button", { name: "Marcar completado" }));
    expect(within(hoja).getByText("¿Marcar como completado?")).toHaveFocus();
    // Con la confirmación abierta la única salida es "Volver".
    expect(within(hoja).queryByRole("button", { name: "Cerrar" })).toBeNull();
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    expect(within(hoja).getByRole("button", { name: "Marcar completado" })).toHaveFocus();
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
    // Escape y tocar afuera hacen lo mismo que "Volver": no cierran la hoja.
    for (const salir of [() => u.keyboard("{Escape}"), () => u.click(hoja.parentElement!)]) {
      await u.click(within(hoja).getByRole("button", { name: "Marcar completado" }));
      await salir();
      expect(screen.getByRole("dialog")).toBe(hoja);
      expect(within(hoja).queryByText("¿Marcar como completado?")).toBeNull();
      expect(within(hoja).getByRole("button", { name: "Marcar completado" })).toHaveFocus();
    }
    expect(b.cuantas("POST /turnos/t-1/completar")).toBe(0);
    await u.click(within(hoja).getByRole("button", { name: "Marcar completado" }));
    await u.click(within(hoja).getByRole("button", { name: "Sí" }));
    expect(await within(hoja).findByText("HECHO")).toHaveAttribute("aria-live", "polite");
    expect(within(hoja).queryByRole("button", { name: /Marcar|Mover|Cancelar turno/ })).toBeNull();
    expect(within(hoja).getByRole("status")).toHaveTextContent("Marcado como completado.");
    expect(b.cuantas("POST /turnos/t-1/completar")).toBe(1);
    await u.click(within(hoja).getByRole("button", { name: "Cerrar" }));
    expect(within(a).getByRole("button", { name: /Lucía P\.\s*Hecho · Corte/ })).toHaveClass("bloque-completed");
  });

  it("cancelar pregunta por el nombre y solo entonces cancela", async () => {
    let cancelado = false;
    const b = backend({
      "GET /turnos": (c, url) => turnosDe({ agenda: cancelado ? [] : [CONFIRMADO] })(c, url),
      "POST /turnos/t-1/cancelar": () => {
        cancelado = true;
        return { cuerpo: { ...CONFIRMADO, status: "cancelled", aviso: "programado" } };
      },
    });
    const { u, a } = await montar();
    const hoja = await abrir(u, a, /Lucía P\./);
    await u.click(within(hoja).getByRole("button", { name: "Cancelar turno" }));
    expect(within(hoja).getByText("¿Cancelar el turno de Lucía?")).toBeInTheDocument();
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    expect(b.cuantas("POST /turnos/t-1/cancelar")).toBe(0);
    await u.click(within(hoja).getByRole("button", { name: "Cancelar turno" }));
    await u.click(within(hoja).getByRole("button", { name: "Sí, cancelar" }));
    expect(await within(a).findByRole("status")).toHaveTextContent("Cancelado. El horario quedó libre. Le avisamos a Lucía.");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await within(a).findByText("Nadie todavía.")).toBeInTheDocument();
    expect(b.cuantas("POST /turnos/t-1/cancelar")).toBe(1);
  });

  it("mover pide solo día y hora; un choque se muestra como alerta y deja el formulario abierto", async () => {
    const b = backend({
      "POST /turnos/t-1/mover": [
        { status: 409, cuerpo: { detail: { codigo: "horario_ocupado", mensaje: "El horario se superpone." } } },
        { cuerpo: { ...CONFIRMADO, aviso: "programado" } },
      ],
    });
    const { u, a } = await montar();
    const hoja = await abrir(u, a, /Lucía P\./);
    await u.click(within(hoja).getByRole("button", { name: "Mover" }));
    expect(within(hoja).getByLabelText("Día")).toHaveValue(DIA);
    expect(within(hoja).getByLabelText("Día")).toHaveFocus();
    expect(within(hoja).getByLabelText("Hora")).toHaveValue("10:00");
    fireEvent.change(within(hoja).getByLabelText("Hora"), { target: { value: "15:00" } });
    await u.click(within(hoja).getByRole("button", { name: "Guardar cambio" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent(/horario está ocupado/i);
    expect(b.llamadas.find((l) => l.clave === "POST /turnos/t-1/mover")?.cuerpo).toEqual({
      start_at: `${DIA}T15:00:00-03:00`,
    });
    const antes = b.cuantas("GET /turnos");
    await u.click(within(hoja).getByRole("button", { name: "Guardar cambio" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(b.cuantas("GET /turnos")).toBeGreaterThan(antes);
    expect(await within(a).findByRole("status")).toHaveTextContent("Turno movido. Le avisamos a Lucía.");
  });

  it("un turno que otro usuario ya cambió refresca la agenda y explica el motivo", async () => {
    const b = backend({
      "POST /turnos/t-2/aprobar": () => ({
        status: 409,
        cuerpo: { detail: { codigo: "estado_invalido", mensaje: "No se puede aprobar un turno en estado 'cancelled'." } },
      }),
    });
    const { u, a } = await montar();
    await u.click(await within(a).findByRole("button", { name: "Beto" }));
    const hoja = await abrir(u, a, /Diego R\./);
    const antes = b.cuantas("GET /turnos");
    await u.click(within(hoja).getByRole("button", { name: "Aprobar" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No se puede aprobar un turno en estado 'cancelled'.");
    await waitFor(() => expect(b.cuantas("GET /turnos")).toBeGreaterThan(antes));
  });

  it("avisa si el cambio quedó guardado pero Calendar falló", async () => {
    backend({
      "POST /turnos/t-1/cancelar": () => ({ cuerpo: { ...CONFIRMADO, calendario: { estado: "error" } } }),
    });
    const { u, a } = await montar();
    const hoja = await abrir(u, a, /Lucía P\./);
    await u.click(within(hoja).getByRole("button", { name: "Cancelar turno" }));
    await u.click(within(hoja).getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByText(/no se pudo actualizar Google Calendar/)).toBeInTheDocument();
  });

  it("sin approve_bookings se ve todo pero no hay acciones, ni alta, ni franja de pedidos", async () => {
    const b = backend({}, SOLO_VER);
    const { u, a } = await montar();
    const hoja = await abrir(u, a, /Lucía P\./);
    expect(within(hoja).queryByRole("button", { name: /Aprobar|Rechazar|Mover|Cancelar turno|Marcar completado/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Nuevo turno" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Revisar" })).toBeNull();
    expect(screen.queryByText(/tu OK/)).toBeNull();
    expect(screen.getByText(/Solo podés ver los turnos/)).toBeInTheDocument();
    // Los pedidos de turno nuevo ni se consultan.
    expect(b.llamadas.filter((l) => l.url.includes("estado=pending") && !l.url.includes("estado=confirmed"))).toEqual([]);
  });

  it("con approve_bookings pero sin view_bookings no ofrece acciones ni alta, ni pide los pedidos", async () => {
    const b = backend({}, sesionDe({ is_owner: false, aal: "aal1", permisos: ["approve_bookings"] }));
    await montar();
    expect(screen.queryByRole("button", { name: "Nuevo turno" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Revisar" })).toBeNull();
    // Sin ver turnos no corresponde el aviso de "solo podés ver".
    expect(screen.queryByText(/Solo podés ver los turnos/)).toBeNull();
    expect(b.llamadas.filter((l) => l.url.includes("estado=pending") && !l.url.includes("estado=confirmed"))).toEqual([]);
  });

  it("filtra por profesional y por estado pidiéndolo al servidor", async () => {
    const b = backend();
    const { u, a } = await montar();
    await within(a).findByRole("button", { name: /Lucía P\./ });
    await u.selectOptions(within(a).getByLabelText("Profesional"), "p-2");
    await u.selectOptions(within(a).getByLabelText("Estado"), "cancelled");
    await waitFor(() => {
      const ultima = b.llamadas.filter((l) => l.clave === "GET /turnos" && l.url.includes("estado=cancelled")).at(-1);
      expect(ultima?.url).toContain("professional_id=p-2");
    });
  });

  it("las flechas avanzan un día y Hoy vuelve", async () => {
    const b = backend();
    const { u, a } = await montar();
    await u.click(within(a).getByRole("button", { name: "Siguiente" }));
    await waitFor(() => expect(decodeURIComponent(consultasDeAgenda(b).at(-1)?.url ?? "")).toContain("desde=2099-10-09T00:00"));
    await u.click(within(a).getByRole("button", { name: "Anterior" }));
    await waitFor(() => expect(decodeURIComponent(consultasDeAgenda(b).at(-1)?.url ?? "")).toContain("desde=2099-10-08T00:00"));
    await u.click(within(a).getByRole("button", { name: "Hoy" }));
    expect(within(a).getByLabelText("Fecha")).not.toHaveValue(DIA);
  });
});

describe("actuar sobre el talón del panel", () => {
  const EN_CURSO = turno({ id: "t-1" }, DIA_PASADO);
  const SIGUIENTE = turno({ id: "t-4", customer_name: "Sol Díaz" }, DIA_PASADO, "15");

  /** En computadora, con el primer turno en curso ya tocado. */
  async function panelConTurno(rutas: Rutas) {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(`${DIA_PASADO}T13:10:00+00:00`));
    conAncho(1366);
    backend(rutas);
    const { u, a } = await montar(DIA_PASADO);
    const panel = await within(a).findByRole("complementary", { name: "El talón que tocaste" });
    await u.click(await within(a).findByRole("button", { name: /Lucía P\./ }));
    expect(await within(panel).findByRole("heading", { name: "Lucía Pérez" })).toBeInTheDocument();
    return { u, a, panel };
  }

  it("al completarlo queda en el panel con el sello HECHO y el foco no se pierde", async () => {
    let hecho = false;
    const { u, a, panel } = await panelConTurno({
      "GET /turnos": (c, url) =>
        turnosDe({ agenda: [hecho ? { ...EN_CURSO, status: "completed" } : EN_CURSO, SIGUIENTE] })(c, url),
      "POST /turnos/t-1/completar": () => {
        hecho = true;
        return { cuerpo: { ...EN_CURSO, status: "completed", aviso: "no_aplica" } };
      },
    });
    await u.click(within(panel).getByRole("button", { name: "Marcar completado" }));
    await u.click(within(panel).getByRole("button", { name: "Sí" }));
    expect(await within(panel).findByText("HECHO")).toBeInTheDocument();
    expect(within(panel).getByRole("heading", { name: "Lucía Pérez" })).toBeInTheDocument();
    expect(panel).toHaveFocus();
    expect(within(a).getByRole("status")).toHaveTextContent("Marcado como completado.");
  });

  it("si otro usuario ya lo había cambiado, el motivo queda a la vista aunque el turno salga del panel", async () => {
    let cancelado = false;
    const { u, a, panel } = await panelConTurno({
      "GET /turnos": (c, url) => turnosDe({ agenda: cancelado ? [SIGUIENTE] : [EN_CURSO, SIGUIENTE] })(c, url),
      "POST /turnos/t-1/completar": () => {
        cancelado = true;
        return { status: 409, cuerpo: { detail: { codigo: "estado_invalido", mensaje: "El turno ya está cancelado." } } };
      },
    });
    await u.click(within(panel).getByRole("button", { name: "Marcar completado" }));
    await u.click(within(panel).getByRole("button", { name: "Sí" }));
    expect(await within(panel).findByText("Tocá un turno o un hueco para verlo.")).toBeInTheDocument();
    expect(within(a).getByRole("alert")).toHaveTextContent("El turno ya está cancelado.");
  });
});

describe("el aviso de un turno no pasa a otro", () => {
  it.each([
    ["con éxito", { cuerpo: { ...PENDIENTE, status: "confirmed", aviso: "programado" } }, "status"],
    ["con error", { status: 403, cuerpo: { detail: { codigo: "sin_permiso", mensaje: "Falta." } } }, "alert"],
  ])("tras actuar %s, ni otro talón ni el alta lo muestran", async (_caso, respuesta, rol) => {
    backend({ "POST /turnos/t-2/aprobar": () => respuesta });
    const { u, a } = await montar();
    await u.click(await within(a).findByRole("button", { name: "Beto" }));
    const hoja = await abrir(u, a, /Diego R\./);
    await u.click(within(hoja).getByRole("button", { name: "Aprobar" }));
    await waitFor(() => expect(screen.getByRole(rol)).toBeInTheDocument());
    await u.keyboard("{Escape}");
    await u.click(within(a).getByRole("button", { name: "Ana" }));
    const otra = await abrir(u, a, /Lucía P\./);
    expect(within(otra).queryByRole(rol)).toBeNull();
    await u.keyboard("{Escape}");
    await u.click(within(a).getByRole("button", { name: "Nuevo turno" }));
    expect(within(screen.getByRole("dialog")).queryByRole(rol)).toBeNull();
  });

  it("si la respuesta llega con otro talón abierto, queda en la agenda y ese talón sigue abierto", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((resolver) => (soltar = resolver));
    backend({ "POST /turnos/t-2/aprobar": () => retenida });
    const { u, a } = await montar();
    await u.click(await within(a).findByRole("button", { name: "Beto" }));
    const hoja = await abrir(u, a, /Diego R\./);
    await u.click(within(hoja).getByRole("button", { name: "Aprobar" }));
    await u.keyboard("{Escape}");
    await u.click(within(a).getByRole("button", { name: "Ana" }));
    const otra = await abrir(u, a, /Lucía P\./);
    soltar({ cuerpo: { ...PENDIENTE, status: "confirmed", aviso: "programado" } });
    expect(await within(a).findByText(/Aprobado/)).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Turno de Lucía Pérez" })).toBe(otra);
    expect(within(otra).queryByText(/Aprobado/)).toBeNull();
  });
});

describe("botones mientras se manda", () => {
  const retenida = () => new Promise<RespuestaFalsa>(() => undefined);
  const esperando = (hoja: HTMLElement, texto: string) =>
    expect(within(hoja).getByRole("button", { name: texto })).toBeDisabled();

  it.each([
    ["mover", "Mover", "Guardar cambio", "Guardando…"],
    ["cancelar", "Cancelar turno", "Sí, cancelar", "Confirmando…"],
    ["completar", "Marcar completado", "Sí", "Confirmando…"],
  ])("al %s el botón dice que espera", async (ruta, abre, confirma, texto) => {
    const dia = ruta === "completar" ? DIA_PASADO : DIA;
    backend({ "GET /turnos": turnosDe({ agenda: [turno({ id: "t-1" }, dia)] }), [`POST /turnos/t-1/${ruta}`]: retenida });
    const { u, a } = await montar(dia);
    const hoja = await abrir(u, a, /Lucía P\./);
    await u.click(within(hoja).getByRole("button", { name: abre }));
    await u.click(within(hoja).getByRole("button", { name: confirma }));
    esperando(hoja, texto);
  });

  it("al aprobar el botón dice que espera", async () => {
    backend({ "POST /turnos/t-2/aprobar": retenida });
    const { u, a } = await montar();
    await u.click(await within(a).findByRole("button", { name: "Beto" }));
    const hoja = await abrir(u, a, /Diego R\./);
    await u.click(within(hoja).getByRole("button", { name: "Aprobar" }));
    esperando(hoja, "Confirmando…");
  });

  it("al rechazar el botón dice que espera", async () => {
    backend({ "POST /turnos/t-2/rechazar": retenida });
    const { u, a } = await montar();
    await u.click(await within(a).findByRole("button", { name: "Beto" }));
    const hoja = await abrir(u, a, /Diego R\./);
    await u.click(within(hoja).getByRole("button", { name: "Rechazar" }));
    await u.click(within(hoja).getByRole("button", { name: "Sí, rechazar" }));
    esperando(hoja, "Confirmando…");
  });
});

describe("estados de la agenda", () => {
  const REGLA = { id: "r-1", professional_id: "p-1", day_of_week: 4, start_time: "09:00:00", end_time: "18:00:00" };
  const sinTurnos = { "GET /turnos": turnosDe({ agenda: [] }) };

  it("mientras carga marca aria-busy y los bloques aparecen recién a los 300 ms", async () => {
    vi.useFakeTimers();
    try {
      backend({ "GET /profesionales": () => new Promise<RespuestaFalsa>(() => undefined) });
      montarPantalla(<PaginaTurnos />);
      const cargando = screen.getByRole("status");
      expect(cargando).toHaveAttribute("aria-busy", "true");
      expect(cargando.querySelector(".agenda-esqueleto-columna")).toBeNull();
      await act(() => vi.advanceTimersByTimeAsync(300));
      expect(cargando.querySelector(".agenda-esqueleto-columna")).not.toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("un día libre ofrece cargar un turno", async () => {
    backend({ ...sinTurnos, "GET /reglas-disponibilidad": [{ cuerpo: [REGLA] }] });
    const { u, a } = await montar();
    expect(await within(a).findByText("Nadie todavía.")).toBeInTheDocument();
    await u.click(within(a).getAllByRole("button", { name: "Nuevo turno" }).at(-1) as HTMLElement);
    expect(screen.getByRole("dialog", { name: "Nuevo turno" })).toBeInTheDocument();
  });

  it("un día sin atención dice que no abre", async () => {
    backend({ ...sinTurnos, "GET /reglas-disponibilidad": [{ cuerpo: [REGLA] }] });
    const { a } = await montar("2099-10-09");
    expect(await within(a).findByText("Ese día no abrís.")).toBeInTheDocument();
  });

  it("un bloqueo de todo el local también cierra el día", async () => {
    const bloqueo = { id: "b-1", professional_id: null, start_at: `${DIA}T03:00:00+00:00`, end_at: "2099-10-09T03:00:00+00:00" };
    backend({
      ...sinTurnos,
      "GET /reglas-disponibilidad": [{ cuerpo: [REGLA] }],
      "GET /bloqueos-disponibilidad": [{ cuerpo: [bloqueo] }],
    });
    const { a } = await montar();
    expect(await within(a).findByText("Ese día no abrís.")).toBeInTheDocument();
  });

  it("si la agenda no carga lo dice como alerta y deja reintentar", async () => {
    let falla = true;
    backend({
      "GET /turnos": (c, url) =>
        falla && url.includes("estado=confirmed") ? { status: 500, cuerpo: {} } : turnosDe({ agenda: [CONFIRMADO] })(c, url),
    });
    const { u, a } = await montar();
    const alerta = await within(a).findByRole("alert");
    expect(alerta).toHaveTextContent("Algo se trabó.");
    expect(alerta).toHaveTextContent("No pudimos cargar la agenda. Tus turnos siguen guardados.");
    falla = false;
    await u.click(within(a).getByRole("button", { name: "Reintentar" }));
    expect(await within(a).findByRole("button", { name: /Lucía P\./ })).toBeInTheDocument();
  });

  it("si no cargan los horarios la agenda se ve igual y lo avisa", async () => {
    backend({ "GET /reglas-disponibilidad": [{ status: 500, cuerpo: {} }] });
    const { a } = await montar();
    expect(await within(a).findByRole("button", { name: /Lucía P\./ })).toBeInTheDocument();
    expect(within(a).getByText("No pudimos cargar los horarios de atención.")).toBeInTheDocument();
  });
});

describe("lo que depende de qué día es hoy", () => {
  /** El jueves de `DIA_PASADO` a las 10:10 de Buenos Aires: la agenda arranca en ese día. */
  async function hoyEsJueves(rutas: Rutas = {}) {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(`${DIA_PASADO}T13:10:00+00:00`));
    backend({ "GET /turnos": turnosDe({ agenda: [turno({ id: "t-1" }, DIA_PASADO), turno({ id: "t-7" })] }), ...rutas });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    return { u, a: await agenda() };
  }

  it("la semana marca el día de hoy y solo ese", async () => {
    const { u, a } = await hoyEsJueves();
    await u.click(within(a).getByRole("button", { name: "Semana" }));
    const hoy = await within(a).findByRole("button", { name: /jue 8\s*\(hoy\)/i });
    expect(hoy).toHaveClass("semana-hoy");
    expect(within(a).getAllByRole("button", { name: /\(hoy\)/ })).toHaveLength(1);
  });

  it("si hoy no hay atención lo dice con esas palabras", async () => {
    const viernes = { id: "r-9", professional_id: "p-1", day_of_week: 5, start_time: "09:00:00", end_time: "11:00:00" };
    const { a } = await hoyEsJueves({
      "GET /turnos": turnosDe({ agenda: [] }),
      "GET /reglas-disponibilidad": [{ cuerpo: [viernes] }],
    });
    expect(await within(a).findByText("Hoy no abrís.")).toBeInTheDocument();
  });

  it("la línea de la hora actual se dibuja hoy y no en otro día", async () => {
    const { a } = await hoyEsJueves();
    await within(a).findByRole("button", { name: /Lucía P\./ });
    expect(a.querySelector(".grilla-ahora")).not.toBeNull();
    await irA(DIA);
    await within(a).findByRole("group", { name: "Ana" });
    expect(a.querySelector(".grilla-ahora")).toBeNull();
  });
});

describe("vista semanal", () => {
  const REGLA = { id: "r-1", professional_id: "p-1", day_of_week: 4, start_time: "09:00:00", end_time: "11:00:00" };
  const VIERNES = { ...REGLA, id: "r-2", day_of_week: 5 };

  it("pide siete días de Buenos Aires, se titula con ellos y recuerda la elección", async () => {
    const b = backend();
    const { u, a } = await montar("2099-10-07");
    await u.click(within(a).getByRole("button", { name: "Semana" }));
    await waitFor(() => {
      const q = new URL(consultasDeAgenda(b).at(-1)?.url ?? "", "http://x").searchParams;
      expect(q.get("desde")).toBe("2099-10-05T00:00:00-03:00");
      expect(q.get("hasta")).toBe("2099-10-12T00:00:00-03:00");
    });
    expect(within(a).getByRole("heading", { level: 1 })).toHaveTextContent("Semana del 5 al 11");
    expect(window.localStorage.getItem("agendemos.agenda.vista")).toBe("semana");
  });

  it("arranca en la vista que quedó guardada", async () => {
    window.localStorage.setItem("agendemos.agenda.vista", "semana");
    backend();
    montarConSesion(<PaginaTurnos />);
    const a = await agenda();
    expect(within(a).getByRole("button", { name: "Semana" })).toHaveAttribute("aria-pressed", "true");
  });

  it("en el celular son 7 filas con cantidad, pedidos, ocupación, vacíos y cerrados; tocar una abre el día", async () => {
    backend({ "GET /reglas-disponibilidad": [{ cuerpo: [REGLA, VIERNES] }] });
    const { u, a } = await montar();
    await u.click(within(a).getByRole("button", { name: "Semana" }));
    const jueves = await within(a).findByRole("button", { name: /Jue 8/ });
    expect(jueves).toHaveTextContent("3 turnos · 1 espera tu OK");
    expect(jueves).toHaveTextContent("75 % ocupado");
    expect(within(a).getByRole("button", { name: /Vie 9/ })).toHaveTextContent("Sin turnos");
    expect(within(a).getByRole("button", { name: /Lun 5/ })).toHaveTextContent("Cerrado");
    expect(within(a).getAllByRole("button", { name: /^(Lun|Mar|Mié|Jue|Vie|Sáb|Dom) \d/ })).toHaveLength(7);
    await u.click(jueves);
    expect(within(a).getByRole("heading", { level: 1 })).toHaveTextContent("Jueves 8");
  });

  it("en computadora son 7 columnas; tocar un turno abre su detalle y tocar el día abre Día", async () => {
    conAncho(1366);
    backend();
    const { u, a } = await montar();
    await u.click(within(a).getByRole("button", { name: "Semana" }));
    const turnoDeLaSemana = await within(a).findByRole("button", { name: /10:00\s*Lucía\s*con Ana/ });
    await u.click(turnoDeLaSemana);
    const hoja = screen.getByRole("dialog", { name: "Turno de Lucía Pérez" });
    await u.click(within(hoja).getByRole("button", { name: "Cerrar" }));
    expect(turnoDeLaSemana).toHaveFocus();
    expect(within(a).getAllByRole("heading", { level: 2 })).toHaveLength(7);
    await u.click(within(a).getByRole("button", { name: "Jue 8" }));
    expect(within(a).getByRole("heading", { level: 1 })).toHaveTextContent("Jueves 8");
  });

  it("filtra por persona con los botones del equipo", async () => {
    const b = backend();
    const { u, a } = await montar();
    await u.click(within(a).getByRole("button", { name: "Semana" }));
    const equipo = within(a).getByRole("group", { name: "Equipo" });
    await u.click(within(equipo).getByRole("button", { name: "Beto" }));
    await waitFor(() => expect(consultasDeAgenda(b).at(-1)?.url).toContain("professional_id=p-2"));
    expect(within(equipo).getByRole("button", { name: "Beto" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("pedidos que esperan el OK", () => {
  const CON_CAMBIO = turno({
    id: "t-9",
    starts_at_propuesto: "2099-10-09T15:00:00+00:00",
    ends_at_propuesto: "2099-10-09T15:30:00+00:00",
    cambio_pendiente_expira_at: "2099-10-07T20:00:00+00:00",
  });
  const OTRO = {
    ...PENDIENTE,
    id: "t-8",
    customer_name: "Sol Díaz",
    pending_expires_at: "2099-10-06T12:00:00+00:00",
  };

  it("con uno solo la franja habla en singular", async () => {
    backend({ "GET /turnos": turnosDe({ agenda: [], pendientes: [PENDIENTE] }) });
    montarConSesion(<PaginaTurnos />);
    expect(await screen.findByText("1 pedido espera tu OK")).toBeInTheDocument();
  });

  it("la hoja separa turnos nuevos y cambios, cada grupo por vencimiento, y se puede aprobar desde ahí", async () => {
    let aprobado = false;
    const b = backend({
      "GET /turnos": (c, url) =>
        turnosDe({ agenda: [], pendientes: aprobado ? [PENDIENTE] : [PENDIENTE, OTRO], cambios: [CON_CAMBIO] })(c, url),
      "POST /turnos/t-8/aprobar": () => {
        aprobado = true;
        return { cuerpo: { ...OTRO, status: "confirmed", aviso: "programado" } };
      },
    });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    expect(await screen.findByText("3 pedidos esperan tu OK")).toBeInTheDocument();
    const revisar = screen.getByRole("button", { name: "Revisar" });
    await u.click(revisar);
    const hoja = screen.getByRole("dialog", { name: "Esperan tu OK" });
    const nuevos = within(hoja).getByRole("group", { name: "Turnos nuevos" });
    expect(within(nuevos).getAllByRole("listitem").map((f) => f.querySelector("p")?.textContent)).toEqual([
      "Sol Díaz",
      "Diego Ruiz",
    ]);
    const cambios = within(hoja).getByRole("group", { name: "Cambios de horario" });
    expect(within(cambios).getByRole("listitem")).toHaveTextContent("jue 8 10:00 →pide pasar a vie 9 12:00");
    await u.click(within(within(nuevos).getByRole("listitem", { name: "Sol Díaz" })).getByRole("button", { name: "Aprobar" }));
    expect(await within(hoja).findByRole("status")).toHaveTextContent("Aprobado. Le avisamos a Sol.");
    await waitFor(() => expect(within(hoja).queryByText("Sol Díaz")).toBeNull());
    expect(hoja).toContainElement(document.activeElement as HTMLElement);
    expect(b.cuantas("POST /turnos/t-8/aprobar")).toBe(1);
    await u.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(revisar).toHaveFocus();
  });

  it("los cambios de horario van por vencimiento y los vencidos al final", async () => {
    const cambio = (id: string, nombre: string, vence: string) => ({ ...CON_CAMBIO, id, customer_name: nombre, cambio_pendiente_expira_at: vence });
    backend({
      "GET /turnos": turnosDe({
        agenda: [],
        cambios: [
          cambio("t-20", "Vera Vencida", "2020-10-01T12:00:00+00:00"),
          cambio("t-21", "Tomás Tarde", "2099-10-07T20:00:00+00:00"),
          cambio("t-22", "Paula Pronto", "2099-10-05T20:00:00+00:00"),
        ],
      }),
    });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const cambios = within(screen.getByRole("dialog")).getByRole("group", { name: "Cambios de horario" });
    expect(within(cambios).getAllByRole("listitem").map((f) => f.querySelector("p")?.textContent)).toEqual([
      "Paula Pronto",
      "Tomás Tarde",
      "Vera Vencida",
    ]);
  });

  it("rechazar un turno nuevo pide confirmación, con motivo opcional", async () => {
    const b = backend({ "POST /turnos/t-2/rechazar": () => ({ cuerpo: { ...PENDIENTE, status: "cancelled" } }) });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const hoja = screen.getByRole("dialog");
    await u.click(within(hoja).getByRole("button", { name: "Rechazar" }));
    expect(within(hoja).getByText("¿Rechazar el turno de Diego?")).toBeInTheDocument();
    expect(within(hoja).getByRole("textbox", { name: "Motivo (opcional)" })).toHaveValue("");
    expect(b.cuantas("POST /turnos/t-2/rechazar")).toBe(0);
    await u.click(within(hoja).getByRole("button", { name: "Sí, rechazar" }));
    expect(b.cuantas("POST /turnos/t-2/rechazar")).toBe(1);
  });

  it("un pedido vencido solo se puede rechazar", async () => {
    backend({
      "GET /turnos": turnosDe({ agenda: [], pendientes: [{ ...PENDIENTE, pending_expires_at: "2020-01-01T00:00:00+00:00" }] }),
    });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const hoja = screen.getByRole("dialog");
    expect(within(hoja).getByText("Este pedido ya venció.")).toBeInTheDocument();
    expect(within(hoja).queryByRole("button", { name: "Aprobar" })).toBeNull();
    expect(within(hoja).getByRole("button", { name: "Rechazar" })).toBeEnabled();
  });

  it("si venció mientras se miraba, lo dice y vuelve a pedir la lista", async () => {
    let vencio = false;
    backend({
      "GET /turnos": (c, url) => turnosDe({ agenda: [], pendientes: vencio ? [] : [PENDIENTE] })(c, url),
      "POST /turnos/t-2/aprobar": () => {
        vencio = true;
        return { status: 409, cuerpo: { detail: { codigo: "turno_vencido", mensaje: "La solicitud venció." } } };
      },
    });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const hoja = screen.getByRole("dialog");
    await u.click(within(hoja).getByRole("button", { name: "Aprobar" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("Este pedido ya venció. El horario quedó libre.");
    expect(await within(hoja).findByText("No hay nada esperando.")).toBeInTheDocument();
  });
});

describe("salida de las confirmaciones dentro de una hoja", () => {
  it.each(["Mover", "Cancelar turno"])("'%s' en el detalle: solo 'Volver', y al volver reaparece 'Cerrar'", async (accion) => {
    backend({});
    const { u, a } = await montar();
    const hoja = await abrir(u, a, /Lucía P\./);
    await u.click(within(hoja).getByRole("button", { name: accion }));
    expect(within(hoja).queryByRole("button", { name: "Cerrar" })).toBeNull();
    expect(within(hoja).getAllByRole("button", { name: "Volver" })).toHaveLength(1);
    await u.keyboard("{Escape}");
    expect(within(hoja).getByRole("button", { name: accion })).toHaveFocus();
    await u.click(within(hoja).getByRole("button", { name: "Cerrar" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("'Rechazar' en 'Esperan tu OK': sin 'Cerrar' hasta volver", async () => {
    backend({ "GET /turnos": turnosDe({ agenda: [], pendientes: [PENDIENTE] }) });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const hoja = screen.getByRole("dialog");
    await u.click(within(hoja).getByRole("button", { name: "Rechazar" }));
    expect(within(hoja).queryByRole("button", { name: "Cerrar" })).toBeNull();
    await u.keyboard("{Tab}");
    expect(hoja).toContainElement(document.activeElement as HTMLElement);
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    expect(within(hoja).getByRole("button", { name: "Rechazar" })).toHaveFocus();
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
  });
});

describe("'Esperan tu OK' con un pedido en curso", () => {
  it.each(["aprobar", "rechazar"])("al %s no se cierra con 'Cerrar', Escape ni el velo, y al terminar sí", async (ruta) => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((resolver) => (soltar = resolver));
    backend({ "GET /turnos": turnosDe({ agenda: [], pendientes: [PENDIENTE] }), [`POST /turnos/t-2/${ruta}`]: () => retenida });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const hoja = await screen.findByRole("dialog", { name: "Esperan tu OK" });
    if (ruta === "aprobar") {
      await u.click(await within(hoja).findByRole("button", { name: "Aprobar" }));
    } else {
      await u.click(await within(hoja).findByRole("button", { name: "Rechazar" }));
      await u.click(within(hoja).getByRole("button", { name: "Sí, rechazar" }));
    }

    const cerrar = within(hoja).queryByRole("button", { name: "Cerrar" });
    // Con la confirmación de rechazo abierta no hay "Cerrar": la salida es "Volver", también deshabilitado.
    expect(cerrar ?? within(hoja).getByRole("button", { name: "Volver" })).toBeDisabled();
    await u.keyboard("{Escape}");
    fireEvent.mouseDown(hoja.parentElement!);
    expect(screen.getByRole("dialog", { name: "Esperan tu OK" })).toBeInTheDocument();

    soltar({ cuerpo: { ...PENDIENTE, status: ruta === "aprobar" ? "confirmed" : "cancelled" } });
    await waitFor(() => expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeEnabled());
    await u.click(within(hoja).getByRole("button", { name: "Cerrar" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("alta de turnos", () => {
  it("la Agenda no tiene la lista de packs ni el formulario para asignarlos", async () => {
    conAncho(1366);
    backend();
    const { a } = await montar();
    await within(a).findByRole("button", { name: /Lucía P\./ });
    expect(screen.queryByRole("region", { name: "Packs" })).toBeNull();
    expect(screen.queryByRole("form", { name: "Asignar pack" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Asignar pack" })).toBeNull();
  });

  async function abrirAlta() {
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click((await screen.findAllByRole("button", { name: "Nuevo turno" }))[0] as HTMLElement);
    return { u, f: screen.getByRole("region", { name: "Crear turno" }) };
  }

  it("crea un turno: solo ofrece los profesionales que hacen el servicio y manda el horario con zona", async () => {
    const b = backend({
      "POST /turnos": () => ({ status: 201, cuerpo: { ...CONFIRMADO, calendario: { estado: "creado" } } }),
    });
    const { u, f } = await abrirAlta();
    // El cliente anonimizado no se puede elegir.
    expect(within(f).queryByRole("option", { name: /sin cliente identificable/ })).toBeNull();
    await u.selectOptions(within(f).getByLabelText("Cliente"), "c-1");
    await u.selectOptions(within(f).getByLabelText("Servicio"), "s-2"); // Color: solo Beto
    expect(within(f).queryByRole("option", { name: "Ana" })).toBeNull();
    expect(within(f).getByRole("option", { name: "Beto" })).toBeInTheDocument();
    await u.selectOptions(within(f).getByLabelText("Servicio"), "s-1");
    await u.selectOptions(within(f).getByLabelText("Profesional"), "p-1");
    fireEvent.change(within(f).getByLabelText("Día y hora (Buenos Aires)"), { target: { value: "2026-10-09T16:30" } });
    await u.click(within(f).getByRole("button", { name: "Crear turno" }));
    expect(await screen.findByText("Turno creado.")).toBeInTheDocument();
    expect(b.llamadas.find((l) => l.clave === "POST /turnos")?.cuerpo).toEqual({
      end_customer_id: "c-1",
      service_id: "s-1",
      professional_id: "p-1",
      start_at: "2026-10-09T16:30:00-03:00",
    });
  });

  it("crear un turno en un horario ocupado muestra el mensaje junto al campo", async () => {
    backend({
      "POST /turnos": () => ({
        status: 409,
        cuerpo: { detail: { codigo: "horario_ocupado", mensaje: "El horario se superpone." } },
      }),
    });
    const { u, f } = await abrirAlta();
    await u.selectOptions(within(f).getByLabelText("Cliente"), "c-1");
    await u.selectOptions(within(f).getByLabelText("Servicio"), "s-1");
    await u.selectOptions(within(f).getByLabelText("Profesional"), "p-1");
    fireEvent.change(within(f).getByLabelText("Día y hora (Buenos Aires)"), { target: { value: "2026-10-08T10:00" } });
    await u.click(within(f).getByRole("button", { name: "Crear turno" }));
    expect(await within(f).findByText(/Ese horario está ocupado/)).toBeInTheDocument();
    expect(within(f).getByLabelText("Día y hora (Buenos Aires)")).toHaveAttribute("aria-invalid", "true");
  });

  it("guardando: la hoja no se cierra, el doble click crea un turno y el foco no se va al body", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((ok) => (soltar = ok));
    const b = backend({ "POST /turnos": () => retenida });
    const { u, f } = await abrirAlta();
    await u.selectOptions(within(f).getByLabelText("Cliente"), "c-1");
    await u.selectOptions(within(f).getByLabelText("Servicio"), "s-1");
    await u.selectOptions(within(f).getByLabelText("Profesional"), "p-1");
    fireEvent.change(within(f).getByLabelText("Día y hora (Buenos Aires)"), { target: { value: "2026-10-08T10:00" } });
    await u.dblClick(within(f).getByRole("button", { name: "Crear turno" }));
    const hoja = screen.getByRole("dialog", { name: "Nuevo turno" });
    await u.keyboard("{Escape}");
    await u.click(hoja.parentElement!);
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    expect(screen.getByRole("dialog", { name: "Nuevo turno" })).toBe(hoja);
    expect(document.body).not.toHaveFocus();
    expect(b.cuantas("POST /turnos")).toBe(1);
    soltar({ status: 201, cuerpo: { ...CONFIRMADO, calendario: { estado: "creado" } } });
    expect(await screen.findByText("Turno creado.")).toBeInTheDocument();
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeEnabled();
  });

  async function completarAlta(respuesta: () => RespuestaFalsa | Promise<RespuestaFalsa>) {
    backend({ "POST /turnos": respuesta });
    const { u, f } = await abrirAlta();
    await u.selectOptions(within(f).getByLabelText("Cliente"), "c-1");
    await u.selectOptions(within(f).getByLabelText("Servicio"), "s-1");
    await u.selectOptions(within(f).getByLabelText("Profesional"), "p-1");
    fireEvent.change(within(f).getByLabelText("Día y hora (Buenos Aires)"), { target: { value: "2026-10-08T10:00" } });
    await u.click(within(f).getByRole("button", { name: "Crear turno" }));
    return f;
  }

  it.each([
    ["un 500", () => ({ status: 500, cuerpo: {} })],
    ["un corte de red", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("ante %s al crear no afirma nada, y al ver cómo quedó se cierra la hoja sin perder lo escrito", async (_caso, falla) => {
    await completarAlta(falla);
    const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    await userEvent.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).not.toBe(document.body);
    const boton = screen.getAllByRole("button", { name: "Nuevo turno" })[0]!;
    await userEvent.click(boton);
    const f = screen.getByRole("dialog", { name: "Nuevo turno" });
    expect(within(f).getByLabelText("Cliente")).toHaveValue("c-1");
    expect(within(f).getByLabelText("Día y hora (Buenos Aires)")).toHaveValue("2026-10-08T10:00");
    expect(within(f).getByRole("button", { name: "Crear turno" })).toBeEnabled();
  });

  it("mientras se crea el turno el botón dice que espera", async () => {
    const f = await completarAlta(() => new Promise<RespuestaFalsa>(() => undefined));
    expect(within(f).getByRole("button", { name: "Guardando…" })).toBeDisabled();
  });

  it("no envía el alta si faltan datos, dice cuáles y conserva lo escrito al cerrar", async () => {
    const b = backend();
    const { u, f } = await abrirAlta();
    await u.selectOptions(within(f).getByLabelText("Cliente"), "c-1");
    await u.click(within(f).getByRole("button", { name: "Crear turno" }));
    const avisos = (await screen.findAllByRole("alert")).map((n) => n.textContent);
    expect(avisos).toContain("Elegí un servicio");
    expect(avisos).toContain("Indicá el día y la hora");
    expect(b.cuantas("POST /turnos")).toBe(0);
    await u.keyboard("{Escape}");
    await u.click((screen.getAllByRole("button", { name: "Nuevo turno" }))[0] as HTMLElement);
    expect(screen.getByLabelText("Cliente")).toHaveValue("c-1");
  });
});
