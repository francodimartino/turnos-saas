import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Borrador } from "../../api/tiposDeHoy";
import { instalarBackend, retenida, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { HojaDeMensajes, type TareaConMensajes } from "./HojaDeMensajes";

const persona = (n: number, nombre: string, enviado = false) => ({
  booking_id: `t-${n}`,
  end_customer_id: `c-${n}`,
  customer_name: nombre,
  service_name: "Corte",
  professional_name: "Ana",
  start_at: "2030-03-06T16:00:00-03:00",
  enviado,
  enviado_at: null,
});

const TAREA: TareaConMensajes = {
  tipo: "confirmar",
  cantidad: 3,
  destinatarios: [persona(1, "Juana Inventada", true), persona(2, "Pedro Inventado"), persona(3, "Lía Inventada")],
};

const borradores: ManejadorFalso = (cuerpo) => {
  const turno = (cuerpo as { booking_id: string }).booking_id;
  const b: Borrador = {
    tipo: "recordatorio",
    end_customer_id: turno.replace("t-", "c-"),
    customer_name: "x",
    customer_phone: "+5491155500101",
    texto: `Recordatorio de ${turno}.`,
    enlace: "https://ejemplo.test/t",
    whatsapp_url: "https://wa.me/5491155500101?text=x",
    booking_id: turno,
    aviso_hueco_id: null,
    start_at: null,
  };
  return { cuerpo: b };
};

const ENVIADO: RespuestaFalsa = { status: 201, cuerpo: { id: "e-1" } };

afterEach(() => vi.restoreAllMocks());

async function montar(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}) {
  vi.spyOn(window, "open").mockReturnValue(null);
  const backend = instalarBackend({
    "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2" })],
    "POST /mensajes/borradores/recordatorio": borradores,
    "POST /mensajes/envios": [ENVIADO],
    ...rutas,
  });
  const alCerrar = vi.fn();
  const u = userEvent.setup();
  montarConSesion(<HojaDeMensajes tarea={TAREA} hueco={null} alCerrar={alCerrar} alCambiar={() => undefined} />);
  const hoja = await screen.findByRole("dialog", { name: "Recordarles" });
  await within(hoja).findByRole("button", { name: "Abrir WhatsApp" });
  return { ...backend, u, alCerrar, hoja };
}

const boton = (nombre: string) => screen.getByRole("button", { name: nombre });

describe("ventana de mensajes", () => {
  it("cuenta los enviados, marca a quien ya se le escribió y abajo queda solo 'Cerrar'", async () => {
    const { hoja } = await montar();
    expect(within(hoja).getByText("1 de 3 enviados")).toBeInTheDocument();
    expect(within(hoja).getByRole("button", { name: /Juana/ })).toHaveTextContent("✓ Enviado");
    expect(within(hoja).getByRole("button", { name: /Pedro/ })).toHaveAttribute("aria-current", "true");
    const nombres = within(hoja).getAllByRole("button").slice(3).map((b) => b.textContent);
    expect(nombres).toEqual(["Abrir WhatsApp", "Cerrar"]);
  });

  it("'Abrir WhatsApp' se reemplaza por la pregunta; 'Todavía no' vuelve atrás y no registra nada", async () => {
    const { u, cuantas } = await montar();
    await u.click(boton("Abrir WhatsApp"));
    expect(screen.queryByRole("button", { name: "Abrir WhatsApp" })).toBeNull();
    const pregunta = screen.getByRole("group", { name: "¿Lo enviaste?" });
    expect(within(pregunta).getAllByRole("button").map((b) => b.textContent)).toEqual(["Sí, lo envié", "Todavía no"]);
    expect(screen.getByText("¿Lo enviaste?")).toHaveFocus();
    await u.click(boton("Todavía no"));
    expect(screen.queryByRole("group", { name: "¿Lo enviaste?" })).toBeNull();
    await waitFor(() => expect(boton("Abrir WhatsApp")).toHaveFocus());
    expect(screen.getByText("1 de 3 enviados")).toBeInTheDocument();
    expect(cuantas("POST /mensajes/envios")).toBe(0);
  });

  it("guardando: el doble click anota una vez, no se cierra con Escape ni tocando afuera y el foco no se va al body", async () => {
    const envio = retenida();
    const { u, cuantas, alCerrar, hoja } = await montar({ "POST /mensajes/envios": envio.manejador });
    await u.click(boton("Abrir WhatsApp"));
    await u.dblClick(boton("Sí, lo envié"));
    expect(boton("Guardando…")).toBeDisabled();
    expect(boton("Cerrar")).toBeDisabled();
    await u.keyboard("{Escape}");
    await u.click(hoja.parentElement!);
    await u.keyboard("{Tab}");
    expect(alCerrar).not.toHaveBeenCalled();
    expect(document.body).not.toHaveFocus();
    expect(cuantas("POST /mensajes/envios")).toBe(1);
    await envio.responder(ENVIADO);
    expect(screen.getByText("2 de 3 enviados")).toBeInTheDocument();
  });

  it("'Sí, lo envié' pasa a la siguiente persona y al terminar lo dice, con 'Cerrar'", async () => {
    const { u } = await montar();
    await u.click(boton("Abrir WhatsApp"));
    await u.click(boton("Sí, lo envié"));
    expect(await screen.findByDisplayValue("Recordatorio de t-3.")).toBeInTheDocument();
    await waitFor(() => expect(boton("Abrir WhatsApp")).toHaveFocus());
    await u.click(boton("Abrir WhatsApp"));
    await u.click(boton("Sí, lo envié"));
    const final = await screen.findByText("Listo, marcaste todos como enviados.");
    await waitFor(() => expect(final).toHaveFocus());
    expect(screen.getByText("3 de 3 enviados")).toBeInTheDocument();
    expect(boton("Cerrar")).toBeEnabled();
  });
});
