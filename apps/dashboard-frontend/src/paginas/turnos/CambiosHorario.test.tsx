import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Turno } from "../../api/turnos";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { conAncho } from "../../test/medios";
import { montarConSesion } from "../../test/montar";
import { PaginaTurnos } from "./PaginaTurnos";

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
// No es dueño y tiene exactamente el permiso para resolver cambios.
const SOLO_APROBAR = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings", "approve_bookings"] });
// Incluye al profesional vinculado: ve los turnos pero no tiene permiso para resolver cambios.
const SOLO_VER = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] });

// Las fechas están lejos en el futuro para que el estado "vigente" no dependa del reloj; 13:00 UTC = 10:00 en Buenos Aires.
const DIA = "2099-10-08"; // jueves
const DIA_PEDIDO = "2099-10-09";
const VIGENTE: Turno = {
  id: "t-9",
  end_customer_id: "c-1",
  service_id: "s-1",
  professional_id: "p-1",
  start_at: `${DIA}T13:00:00+00:00`,
  end_at: `${DIA}T13:30:00+00:00`,
  status: "confirmed",
  deposit_status: "none",
  booking_pack_id: null,
  pending_expires_at: null,
  starts_at_propuesto: `${DIA_PEDIDO}T15:00:00+00:00`,
  ends_at_propuesto: `${DIA_PEDIDO}T15:30:00+00:00`,
  cambio_pendiente_expira_at: "2099-10-07T20:00:00+00:00",
  customer_name: "Lucía Pérez",
  service_name: "Corte",
  professional_name: "Ana",
  sin_cliente_identificable: false,
  created_at: "2099-10-01T12:00:00+00:00",
  recordatorio_enviado: false,
  cliente_confirmo: false,
};
// El cambio venció y nadie lo revirtió todavía: el servidor lo sigue listando.
const VENCIDO: Turno = {
  ...VIGENTE,
  id: "t-10",
  customer_name: "Marta Gómez",
  cambio_pendiente_expira_at: "2020-01-01T00:00:00+00:00",
};

const RESUELTO: Turno = { ...VIGENTE, starts_at_propuesto: null, ends_at_propuesto: null, cambio_pendiente_expira_at: null };

type Rutas = Parameters<typeof instalarBackend>[0];

function resultado(aviso: string, turno: Turno = RESUELTO): RespuestaFalsa {
  return {
    cuerpo: { ...turno, google_calendar_event_id: null, customer_phone: null, calendario: { estado: "no_aplica" }, aviso },
  };
}

function error(status: number, codigo: string, mensaje: string): RespuestaFalsa {
  return { status, cuerpo: { detail: { codigo, mensaje } } };
}

const lista = (turnos: Turno[]): RespuestaFalsa => ({ cuerpo: { turnos, limite: 200, offset: 0 } });

/** La agenda muestra los turnos de la lista de cambios que caen en el día pedido; no hay turnos nuevos por aprobar. */
function backend(cambios: Turno[] | (() => Turno[]), extra: Rutas = {}, sesion = OWNER, agenda?: () => Turno[]) {
  const actuales = () => (typeof cambios === "function" ? cambios() : cambios);
  return instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /profesionales": [{ cuerpo: [{ id: "p-1", name: "Ana", is_active: true, tenant_user_id: null }] }],
    "GET /servicios": [{ cuerpo: [] }],
    "GET /clientes": [{ cuerpo: { clientes: [] } }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    "GET /turnos": (_c, url) => {
      if (url.includes("cambio_pendiente=true")) return lista(actuales());
      if (!url.includes("estado=confirmed")) return lista([]);
      const desde = new URL(url, "http://x").searchParams.get("desde")?.slice(0, 10);
      return lista((agenda ? agenda() : actuales()).filter((t) => t.start_at.startsWith(desde ?? "")));
    },
    "GET /reglas-disponibilidad": [{ cuerpo: [] }],
    "GET /bloqueos-disponibilidad": [{ cuerpo: [] }],
    "GET /packs": [{ cuerpo: { packs: [] } }],
    ...extra,
  });
}

const listasDeCambios = (b: ReturnType<typeof backend>) =>
  b.llamadas.filter((l) => l.clave === "GET /turnos" && l.url.includes("cambio_pendiente=true")).length;

async function montar(dia = DIA) {
  const u = userEvent.setup();
  montarConSesion(<PaginaTurnos />);
  const a = await screen.findByRole("region", { name: "Agenda" });
  fireEvent.change(within(a).getByLabelText("Fecha"), { target: { value: dia } });
  return { u, a };
}

/** Toca el bloque del turno y devuelve la hoja con su talón. */
async function abrir(cliente = /Lucía P\./, dia = DIA) {
  const { u, a } = await montar(dia);
  await u.click(await within(a).findByRole("button", { name: cliente }));
  return { u, a, hoja: screen.getByRole("dialog") };
}

describe("pedido de cambio de horario", () => {
  it("marca el bloque original y el horario pedido, aunque sea otro día, y los dos abren el mismo detalle", async () => {
    const b = backend([VIGENTE]);
    const { u, a } = await montar();
    const original = await within(a).findByRole("button", { name: /⇄ Pide cambio · Corte/ });
    expect(original).toHaveClass("bloque-cambio");
    fireEvent.change(within(a).getByLabelText("Fecha"), { target: { value: DIA_PEDIDO } });
    const pedido = await within(a).findByRole("button", { name: /Pide pasar acá/ });
    expect(pedido).toHaveClass("bloque-pedido");
    await u.click(pedido);
    const hoja = screen.getByRole("dialog", { name: "Turno de Lucía Pérez: pide cambio de horario" });
    expect(within(hoja).getByText("Ahora").nextElementSibling).toHaveTextContent("jue 8 · 10:00");
    expect(within(hoja).getByText("Pide").nextElementSibling).toHaveTextContent("vie 9 · 12:00");
    expect(within(hoja).getByText("El pedido vence el mié 7 a las 17:00.")).toBeInTheDocument();
    expect(within(hoja).getByRole("button", { name: "Aprobar cambio" })).toBeEnabled();
    expect(within(hoja).getByRole("button", { name: "Rechazar cambio" })).toBeEnabled();
    // Con un cambio pedido no se mueve: primero se responde el pedido.
    expect(within(hoja).queryByRole("button", { name: "Mover" })).toBeNull();
    expect(within(hoja).getByRole("button", { name: "Cancelar turno" })).toBeEnabled();
    expect(b.llamadas.find((l) => l.url.includes("cambio_pendiente=true"))?.url).not.toMatch(/desde|hasta/);
  });

  it("vencido: no marca el horario pedido y solo admite rechazar", async () => {
    backend([VENCIDO]);
    const { a, hoja } = await abrir(/Marta G\./);
    expect(within(hoja).getByText("El pedido venció. Sigue el horario original.")).toBeInTheDocument();
    expect(within(hoja).queryByRole("button", { name: "Aprobar cambio" })).toBeNull();
    expect(within(hoja).getByRole("button", { name: "Rechazar cambio" })).toBeEnabled();
    fireEvent.change(within(a).getByLabelText("Fecha"), { target: { value: DIA_PEDIDO } });
    expect(await within(a).findByText("Nadie todavía.")).toBeInTheDocument();
    expect(within(a).queryByRole("button", { name: /Pide pasar acá/ })).toBeNull();
  });

  it("aprobar se aplica al tocar y confirma que se le avisa", async () => {
    let resuelto = false;
    const b = backend(
      () => (resuelto ? [] : [VIGENTE]),
      {
        "POST /turnos/t-9/cambio/aprobar": () => {
          resuelto = true;
          return resultado("programado");
        },
      },
      OWNER,
      () => (resuelto ? [RESUELTO] : [VIGENTE]),
    );
    const { u, a, hoja } = await abrir();
    await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
    expect(await within(a).findByRole("status")).toHaveTextContent(/^Cambiado\. Le avisamos a Lucía\.$/);
    expect(screen.queryByRole("dialog")).toBeNull();
    // La confirmación aparece antes de que se recargue la agenda: se espera el bloque ya sin el pedido.
    await waitFor(() => {
      expect(within(a).getByRole("button", { name: /Lucía P\./ })).toBeInTheDocument();
      expect(within(a).queryByRole("button", { name: /Pide cambio/ })).toBeNull();
    });
    expect(b.llamadas.find((l) => l.clave === "POST /turnos/t-9/cambio/aprobar")?.cuerpo).toBeUndefined();
  });

  it("rechazar pide confirmación y no usa la ruta de rechazar turnos", async () => {
    const b = backend([VIGENTE], { "POST /turnos/t-9/cambio/rechazar": () => resultado("no_aplica") });
    const { u, a, hoja } = await abrir();
    await u.click(within(hoja).getByRole("button", { name: "Rechazar cambio" }));
    expect(within(hoja).getByText("¿Rechazar el cambio de Lucía?")).toBeInTheDocument();
    expect(within(hoja).getByText("Sigue el jue 8 a las 10:00.")).toBeInTheDocument();
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    expect(b.cuantas("POST /turnos/t-9/cambio/rechazar")).toBe(0);
    await u.click(within(hoja).getByRole("button", { name: "Rechazar cambio" }));
    await u.click(within(hoja).getByRole("button", { name: "Sí, rechazar" }));
    expect(await within(a).findByRole("status")).toHaveTextContent(/^Cambio rechazado\.$/);
    expect(b.cuantas("POST /turnos/t-9/cambio/rechazar")).toBe(1);
    expect(b.cuantas("POST /turnos/t-9/rechazar")).toBe(0);
  });

  it("en la hoja de pedidos un cambio vencido se puede rechazar", async () => {
    const b = backend([VENCIDO], { "POST /turnos/t-10/cambio/rechazar": () => resultado("programado") });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    await u.click(await screen.findByRole("button", { name: "Revisar" }));
    const hoja = screen.getByRole("dialog", { name: "Esperan tu OK" });
    expect(within(hoja).queryByRole("button", { name: "Aprobar cambio" })).toBeNull();
    await u.click(within(hoja).getByRole("button", { name: "Rechazar cambio" }));
    await u.click(within(hoja).getByRole("button", { name: "Sí, rechazar" }));
    expect(b.cuantas("POST /turnos/t-10/cambio/rechazar")).toBe(1);
  });

  it("mientras la operación está en vuelo no queda ninguna otra acción del turno y no se envía dos veces", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((resolver) => (soltar = resolver));
    const b = backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => retenida });
    const { u, hoja } = await abrir();
    const aprobar = within(hoja).getByRole("button", { name: "Aprobar cambio" });
    await u.click(aprobar);
    await waitFor(() => expect(aprobar).toBeDisabled());
    for (const nombre of ["Rechazar cambio", "Cancelar turno"]) {
      expect(within(hoja).getByRole("button", { name: nombre })).toBeDisabled();
    }
    await u.click(aprobar);
    expect(b.cuantas("POST /turnos/t-9/cambio/aprobar")).toBe(1);
    soltar(resultado("programado"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("con la operación en vuelo la hoja no se cierra, y el error se ve en ella", async () => {
    let soltar: (r: RespuestaFalsa) => void = () => undefined;
    const retenida = new Promise<RespuestaFalsa>((resolver) => (soltar = resolver));
    backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => retenida });
    const { u, hoja } = await abrir();
    await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
    await u.keyboard("{Escape}");
    await u.click(hoja.parentElement!);
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    expect(screen.getByRole("dialog")).toBe(hoja);
    expect(document.body).not.toHaveFocus();
    soltar(error(403, "sin_permiso", "Falta el permiso."));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent(/No tenés permiso/);
  });

  it.each([
    ["error", /no se pudo avisar al cliente/i],
    ["sin_integracion", /no hay una integración/i],
    ["cliente_anonimizado", /anonimizado/i],
    ["sin_canal", /no tiene un canal verificado/i],
  ])("muestra el aviso %s", async (aviso, texto) => {
    backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => resultado(aviso) });
    const { u, a, hoja } = await abrir();
    await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
    expect(await within(a).findByRole("status")).toHaveTextContent(texto);
  });

  describe("errores del servidor", () => {
    const REFRESCAN: [string, string, RegExp][] = [
      ["cambio_no_pendiente", "El turno no tiene un cambio de horario pendiente.", /ya no tiene un cambio de horario pendiente/],
      ["cambio_vencido", "El cambio de horario venció.", /venció o el turno ya empezó.*rechazarlo/],
    ];

    it.each(REFRESCAN)("409 %s: muestra el texto y vuelve a pedir la lista", async (codigo, mensaje, texto) => {
      const b = backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => error(409, codigo, mensaje) });
      const { u, hoja } = await abrir();
      const antes = listasDeCambios(b);
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(texto);
      await waitFor(() => expect(listasDeCambios(b)).toBeGreaterThan(antes));
    });

    it("si el pedido desapareció entre que se mostró y se tocó, la hoja se cierra y queda el mensaje", async () => {
      let revertido = false;
      backend(
        () => (revertido ? [] : [VIGENTE]),
        {
          "POST /turnos/t-9/cambio/aprobar": () => {
            revertido = true;
            return error(409, "cambio_no_pendiente", "Ya no está.");
          },
        },
        OWNER,
        () => (revertido ? [] : [VIGENTE]),
      );
      const { u, a, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(within(a).getByRole("alert")).toHaveTextContent(/ya no tiene un cambio de horario pendiente/);
      expect(within(a).queryByText(/pedido espera tu OK/)).toBeNull();
    });

    const SIN_REFRESCAR: [string, number, string, RegExp][] = [
      ["operacion_concurrente", 409, "Hay otra operación en curso.", /Otro cambio sobre este turno está en curso/],
      ["sin_permiso", 403, "Falta el permiso.", /No tenés permiso para hacer este cambio/],
      ["turno_no_encontrado", 404, "No existe ese turno.", /No existe ese turno\./],
    ];

    it.each(SIN_REFRESCAR)("%s (%i): muestra el texto en el talón y deja reintentar", async (codigo, status, mensaje, texto) => {
      const b = backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => error(status, codigo, mensaje) });
      const { u, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      expect(await within(hoja).findByRole("alert")).toHaveTextContent(texto);
      expect(within(hoja).getByRole("button", { name: "Aprobar cambio" })).toBeEnabled();
      expect(b.cuantas("POST /turnos/t-9/cambio/aprobar")).toBe(1);
    });

    const ocupado = () => error(409, "horario_ocupado", "El horario nuevo se superpone.");

    it("si el horario pedido se ocupó lo dice y deja solo rechazar, también al reabrir", async () => {
      backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": ocupado });
      const { u, a, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      expect(await within(hoja).findByRole("alert")).toHaveTextContent("Ese horario ya no está libre.");
      expect(within(hoja).queryByRole("button", { name: "Aprobar cambio" })).toBeNull();
      await waitFor(() => expect(within(hoja).getByRole("button", { name: "Rechazar cambio" })).toHaveFocus());
      await u.keyboard("{Escape}");
      await u.click(within(a).getByRole("button", { name: /Lucía P\./ }));
      const otraVez = screen.getByRole("dialog");
      expect(within(otraVez).getByRole("alert")).toHaveTextContent("Ese horario ya no está libre.");
      expect(within(otraVez).queryByRole("button", { name: "Aprobar cambio" })).toBeNull();
    });

    it("en la hoja de pedidos, un horario ya ocupado deja solo rechazar", async () => {
      backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": ocupado });
      const { u, a } = await montar();
      await u.click(await within(a).findByRole("button", { name: "Revisar" }));
      const hoja = screen.getByRole("dialog", { name: "Esperan tu OK" });
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      expect(await within(hoja).findByRole("alert")).toHaveTextContent("Ese horario ya no está libre.");
      expect(within(hoja).queryByRole("button", { name: "Aprobar cambio" })).toBeNull();
      expect(within(hoja).getByRole("button", { name: "Rechazar cambio" })).toBeEnabled();
    });

    it.each([
      ["un 500", () => error(500, "error_interno", "Falló la base.")],
      ["un corte de red", () => Promise.reject(new TypeError("Failed to fetch"))],
      ])("ante %s no afirma nada y solo deja ver cómo quedó", async (_caso, falla) => {
      backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": falla });
      const { u, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
      expect(within(aviso).getAllByRole("button")).toHaveLength(1);
    });

    it("cancelar avisa que también se cierra el pedido de cambio", async () => {
      backend([VIGENTE]);
      const { u, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Cancelar turno" }));
      expect(within(hoja).getByText("Se le avisa al cliente. También se cierra el pedido de cambio.")).toBeInTheDocument();
    });

    it("mientras se aprueba el cambio el botón dice que espera", async () => {
      backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => new Promise<RespuestaFalsa>(() => undefined) });
      const { u, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      expect(within(hoja).getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    });

    it("un error se limpia al reintentar", async () => {
      backend([VIGENTE], {
        "POST /turnos/t-9/cambio/aprobar": [error(403, "sin_permiso", "Falta el permiso."), resultado("programado")],
      });
      const { u, hoja } = await abrir();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      expect(await within(hoja).findByRole("alert")).toBeInTheDocument();
      await u.click(within(hoja).getByRole("button", { name: "Aprobar cambio" }));
      await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    });
  });

  it("si no cargan los pedidos lo dice y deja reintentar", async () => {
    let falla = true;
    backend([VIGENTE], {
      "GET /turnos": (_c, url) =>
        !url.includes("cambio_pendiente=true")
          ? lista([])
          : falla
            ? error(500, "error_interno", "No se pudieron cargar los cambios.")
            : lista([VIGENTE]),
    });
    const u = userEvent.setup();
    montarConSesion(<PaginaTurnos />);
    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudieron cargar los cambios.");
    falla = false;
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("1 pedido espera tu OK")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  describe("permisos", () => {
    it("un usuario no dueño con approve_bookings ve la franja y puede resolver", async () => {
      const b = backend([VIGENTE], { "POST /turnos/t-9/cambio/aprobar": () => resultado("programado") }, SOLO_APROBAR);
      const u = userEvent.setup();
      montarConSesion(<PaginaTurnos />);
      await u.click(await screen.findByRole("button", { name: "Revisar" }));
      await u.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Aprobar cambio" }));
      await waitFor(() => expect(b.cuantas("POST /turnos/t-9/cambio/aprobar")).toBe(1));
    });

    it("sin approve_bookings ve las marcas del pedido pero no la franja ni botones", async () => {
      conAncho(1366);
      backend([VIGENTE], {}, SOLO_VER);
      const { u, a } = await montar();
      const panel = await within(a).findByRole("complementary");
      await u.click((await within(a).findAllByRole("button", { name: /Pide cambio/ }))[0]!);
      expect(await within(panel).findByText("Pide")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Revisar" })).toBeNull();
      expect(screen.queryByRole("button", { name: /Aprobar|Rechazar|Mover|Cancelar turno/ })).toBeNull();
    });
  });
});
