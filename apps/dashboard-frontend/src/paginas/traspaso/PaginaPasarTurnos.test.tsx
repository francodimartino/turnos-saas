import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TurnoFuturo } from "../../api/bajas";
import { reiniciarClavesPendientes } from "../../api/idempotencia";
import { instalarBackend, retenida, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { mirarComoQuedo } from "../../test/sinSaber";
import { PaginaPasarTurnos } from "./PaginaPasarTurnos";

// Todos los datos son inventados.

beforeEach(() => reiniciarClavesPendientes());
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SOLO_VE = sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings", "manage_staff"] });
const JUANITA = { id: "p-1", name: "Juanita", is_active: false, tenant_user_id: null };
const PEDRO = { id: "p-2", name: "Pedro" };
const ANA = { id: "p-3", name: "Ana" };

const LISTA = "GET /profesionales/p-1/turnos-futuros";
const PASAR = "POST /profesionales/p-1/turnos-futuros/pasar";
const TITULO = "Turnos de Juanita";

function turno(n: number, cambios: Partial<TurnoFuturo> = {}): TurnoFuturo {
  const hora = String(10 + (n % 10)).padStart(2, "0");
  const dia = String(5 + Math.floor((n - 1) / 10)).padStart(2, "0");
  return {
    id: `t-${n}`,
    start_at: `2099-01-${dia}T${hora}:00:00-03:00`,
    end_at: `2099-01-${dia}T${hora}:30:00-03:00`,
    status: "confirmed",
    service_id: "s-1",
    service_name: "Corte de pelo",
    customer_name: `Cliente ${n}`,
    cambio_pendiente: false,
    pueden_tomarlo: [PEDRO],
    ...cambios,
  };
}

/** Un backend con estado: lo que se pasa o cancela deja de estar en la lista. */
function servidor(iniciales: TurnoFuturo[]) {
  const estado = { turnos: iniciales };
  const listar: ManejadorFalso = (_c, url) => {
    const q = new URL(url, "http://x").searchParams;
    const id = q.get("turno_id");
    const desde = Number(q.get("desde"));
    const filtrados = id === null ? estado.turnos : estado.turnos.filter((t) => t.id === id);
    return { cuerpo: { total: estado.turnos.length, tope: 20, turnos: filtrados.slice(desde, desde + Number(q.get("limite"))) } };
  };
  const pasar = (cambios: { aviso?: (id: string) => string; fallan?: Record<string, string>; calendario?: string } = {}): ManejadorFalso => (cuerpo) => {
    const { asignaciones } = cuerpo as { asignaciones: { turno_id: string; profesional_id: string }[] };
    const fallan = cambios.fallan ?? {};
    const pasados = asignaciones
      .filter((a) => fallan[a.turno_id] === undefined)
      .map((a) => ({
        turno_id: a.turno_id,
        profesional_id: a.profesional_id,
        profesional_name: "Pedro",
        calendario: { estado: cambios.calendario ?? "sin_conexion" },
        calendario_anterior: null,
        aviso: cambios.aviso?.(a.turno_id) ?? "encolado",
      }));
    estado.turnos = estado.turnos.filter((t) => !pasados.some((p) => p.turno_id === t.id));
    return {
      cuerpo: {
        pasados,
        no_pasados: asignaciones.filter((a) => fallan[a.turno_id] !== undefined).map((a) => ({ turno_id: a.turno_id, motivo: fallan[a.turno_id] })),
        restantes: estado.turnos.length,
        tope: 20,
      },
    };
  };
  return { estado, listar, pasar };
}

function montar(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]>, { sesion = OWNER, ruta = "/profesionales/p-1/turnos" } = {}) {
  const backend = instalarBackend({ "GET /auth/sesion": [sesion], "GET /profesionales": [{ cuerpo: [JUANITA] }], ...rutas });
  montarConSesion(
    <Routes>
      <Route path="/profesionales/:profesionalId/turnos" element={<PaginaPasarTurnos />} />
      <Route path="/profesionales" element={<h1>Lista de profesionales</h1>} />
    </Routes>,
    ruta,
  );
  return { backend, u: userEvent.setup() };
}

const cuerpos = (backend: ReturnType<typeof instalarBackend>, clave: string) => backend.llamadas.filter((l) => l.clave === clave);
const confirmarEnvio = async (u: ReturnType<typeof userEvent.setup>) => u.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Sí, pasar y avisar" }));

describe("pasar los turnos: estados de carga", () => {
  it("mientras carga dice que está buscando quién está libre", async () => {
    const r = retenida();
    montar({ [LISTA]: r.manejador });
    expect(await screen.findByText("Buscando quién está libre…")).toBeInTheDocument();
    await r.responder({ cuerpo: { total: 0, tope: 20, turnos: [] } });
    expect(await screen.findByText("No queda ningún turno de Juanita.")).toBeInTheDocument();
    expect(screen.queryByText("Buscando quién está libre…")).toBeNull();
    expect(screen.queryByText(/sin resolver/)).toBeNull();
  });

  it("si no carga se puede reintentar", async () => {
    const s = servidor([turno(1)]);
    let veces = 0;
    const { u } = montar({ [LISTA]: (c, url) => (veces++ === 0 ? { status: 500, cuerpo: {} } : s.listar(c, url)) });
    expect(await screen.findByText("No pudimos cargar los turnos.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("1 turno sin resolver")).toBeInTheDocument();
  });

  it("sin poder mover turnos no se pide nada", async () => {
    const { backend } = montar({}, { sesion: SOLO_VE });
    expect(await screen.findByText("Esta parte la maneja quien administra el negocio.")).toBeInTheDocument();
    expect(backend.cuantas(LISTA)).toBe(0);
  });

  it("sin conexión no deja pasar y lo dice", async () => {
    const s = servidor([turno(1)]);
    const { u } = montar({ [LISTA]: s.listar });
    await u.selectOptions(await screen.findByRole("combobox", { name: "Pasar a" }), "p-2");
    const boton = screen.getByRole("button", { name: "Pasar el turno" });
    expect(boton).toBeEnabled();
    const red = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("offline")));
    expect(boton).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("Sin conexión. Para pasar turnos necesitás internet.");
    red.mockReturnValue(true);
    act(() => void window.dispatchEvent(new Event("online")));
    expect(boton).toBeEnabled();
  });
});

describe("pasar los turnos", () => {
  it("uno solo: sin 'Pasar todos', se pregunta antes y queda en 'Listo'", async () => {
    const s = servidor([turno(1)]);
    const retenido = retenida();
    const { backend, u } = montar({ [LISTA]: s.listar, [PASAR]: retenido.manejador });
    expect(await screen.findByRole("heading", { name: TITULO })).toHaveFocus();
    const fila = screen.getByRole("group", { name: /Cliente 1 · Corte de pelo/ });
    expect(fila).toHaveAccessibleName("Lun 5 ene · 11:00 Cliente 1 · Corte de pelo");
    expect(screen.queryByText("Pasar todos a")).toBeNull();
    const boton = screen.getByRole("button", { name: "Pasar el turno" });
    expect(boton).toBeDisabled();
    await u.selectOptions(within(fila).getByRole("combobox"), "p-2");
    await u.click(boton);
    const hoja = screen.getByRole("dialog", { name: "¿Pasar el turno?" });
    expect(hoja).toHaveTextContent("Se mantienen día, hora y servicio. Le avisamos a cada cliente.");
    expect(backend.cuantas(PASAR)).toBe(0);
    await u.dblClick(within(hoja).getByRole("button", { name: "Sí, pasar y avisar" }));
    expect(within(hoja).getByRole("button", { name: "Pasando…" })).toBeDisabled();
    expect(within(hoja).getByRole("button", { name: "Volver" })).toBeDisabled();
    const r = s.pasar()({ asignaciones: [{ turno_id: "t-1", profesional_id: "p-2" }] }, "") as RespuestaFalsa;
    await retenido.responder(r);
    expect(await screen.findByText("Listo. No queda ningún turno de Juanita.")).toBeInTheDocument();
    expect(screen.queryByText(/Pasamos/)).toBeNull();
    expect(backend.cuantas(PASAR)).toBe(1);
    expect(cuerpos(backend, PASAR)[0]?.cuerpo).toEqual({ asignaciones: [{ turno_id: "t-1", profesional_id: "p-2" }] });
    expect(cuerpos(backend, PASAR)[0]?.claveIdempotencia).toBeTruthy();
    await u.click(screen.getAllByRole("button", { name: "Volver a Profesionales" })[1]!);
    expect(screen.getByRole("heading", { name: "Lista de profesionales" })).toBeInTheDocument();
  });

  it("varios: una pastilla por persona con cuántos puede, agrupados por día y cada fila se cambia", async () => {
    const turnos = [turno(1, { pueden_tomarlo: [PEDRO, ANA] }), turno(2), turno(11, { pueden_tomarlo: [ANA] })];
    const { u } = montar({ [LISTA]: servidor(turnos).listar });
    const todos = await screen.findByRole("group", { name: "Pasar todos a" });
    expect(todos).toHaveTextContent("Los que no puede hacer quedan abajo.");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Pasar todos a", "Lunes 5 de enero", "Martes 6 de enero"]);
    expect(screen.getByRole("button", { name: "Pasar 0 turnos" })).toBeDisabled();
    const pedro = within(todos).getByRole("button", { name: "Pedro · 2 de 3" });
    await u.click(pedro);
    expect(pedro).toHaveAttribute("aria-pressed", "true");
    const selects = screen.getAllByRole("combobox");
    expect(selects.map((s) => (s as HTMLSelectElement).value)).toEqual(["p-2", "p-2", ""]);
    await u.click(within(todos).getByRole("button", { name: "Ana · 2 de 3" }));
    expect(selects.map((s) => (s as HTMLSelectElement).value)).toEqual(["p-3", "p-2", "p-3"]);
    expect(pedro).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Pasar 3 turnos" })).toBeEnabled();
    await u.selectOptions(selects[0]!, "");
    expect(screen.getByRole("button", { name: "Pasar 2 turnos" })).toBeEnabled();
  });

  it("más de 20: se carga todo en tandas y se pasa en pedidos de 20, cada uno con su clave", async () => {
    const s = servidor(Array.from({ length: 45 }, (_, i) => turno(i + 1)));
    const { backend, u } = montar({ [LISTA]: s.listar, [PASAR]: s.pasar() });
    await u.click(await screen.findByRole("button", { name: "Pedro · 45 de 45" }));
    expect(cuerpos(backend, LISTA).map((l) => new URL(l.url, "http://x").searchParams.get("desde"))).toEqual(["0", "20", "40"]);
    await u.click(screen.getByRole("button", { name: "Pasar 45 turnos" }));
    expect(screen.getByRole("dialog", { name: "¿Pasar 45 turnos?" })).toBeInTheDocument();
    await confirmarEnvio(u);
    expect(await screen.findByText("Listo. No queda ningún turno de Juanita.")).toBeInTheDocument();
    const pedidos = cuerpos(backend, PASAR);
    expect(pedidos.map((p) => (p.cuerpo as { asignaciones: unknown[] }).asignaciones.length)).toEqual([20, 20, 5]);
    expect(new Set(pedidos.map((p) => p.claveIdempotencia)).size).toBe(3);
  });

  it("algunos sí: dice cuántos, deja los que no y avisa a quién hay que escribirle", async () => {
    const turnos = [turno(1), turno(2), turno(3, { pueden_tomarlo: [] })];
    const s = servidor(turnos);
    const { u } = montar({
      [LISTA]: s.listar,
      [PASAR]: s.pasar({ fallan: { "t-2": "tope_diario_de_traspasos" }, aviso: () => "sin_canal", calendario: "error" }),
    });
    await u.click(await screen.findByRole("button", { name: "Pedro · 2 de 3" }));
    await u.click(screen.getByRole("button", { name: "Pasar 2 turnos" }));
    await confirmarEnvio(u);
    expect(await screen.findByText("Pasamos 1 de 3.")).toBeInTheDocument();
    expect(screen.getByText("2 no se pudieron pasar. Siguen a nombre de Juanita.")).toBeInTheDocument();
    expect(screen.getByText("1 cliente no recibe el aviso: avisale vos. Cliente 1.")).toBeInTheDocument();
    expect(screen.getByText(/no se pudo actualizar Google Calendar/)).toBeInTheDocument();
    expect(screen.getByText("Ya se pasó varias veces hoy. Probá mañana.")).toBeInTheDocument();
    expect(screen.getByText("2 turnos sin resolver")).toBeInTheDocument();
    expect(screen.getByText("Pasamos 1 de 3.").closest('[role="status"]')).toHaveFocus();
  });

  it("varios sin canal se nombran y los anonimizados no", async () => {
    const s = servidor([turno(1), turno(2), turno(3)]);
    const { u } = montar({ [LISTA]: s.listar, [PASAR]: s.pasar({ aviso: (id) => (id === "t-3" ? "cliente_anonimizado" : "sin_canal") }) });
    await u.click(await screen.findByRole("button", { name: "Pedro · 3 de 3" }));
    await u.click(screen.getByRole("button", { name: "Pasar 3 turnos" }));
    await confirmarEnvio(u);
    expect(await screen.findByText("2 clientes no reciben el aviso: avisales vos. Cliente 1, Cliente 2.")).toBeInTheDocument();
  });

  it("si una tanda se rechaza, cuenta lo que sí salió y no manda las siguientes", async () => {
    const s = servidor(Array.from({ length: 45 }, (_, i) => turno(i + 1)));
    let pedido = 0;
    const pasar = s.pasar();
    const { backend, u } = montar({
      [LISTA]: s.listar,
      [PASAR]: (c, url) => (pedido++ === 0 ? pasar(c, url) : { status: 409, cuerpo: { detail: { codigo: "operacion_concurrente", mensaje: "x" } } }),
    });
    await u.click(await screen.findByRole("button", { name: "Pedro · 45 de 45" }));
    await u.click(screen.getByRole("button", { name: "Pasar 45 turnos" }));
    await confirmarEnvio(u);
    expect(await screen.findByText("Pasamos 20 de 45.")).toBeInTheDocument();
    expect(screen.getByText("25 no se pudieron pasar. Siguen a nombre de Juanita.")).toBeInTheDocument();
    expect(screen.getByText(/Otro cambio sobre este turno está en curso/)).toBeInTheDocument();
    expect(backend.cuantas(PASAR)).toBe(2);
  });

  it("sin respuesta, repite una vez con la misma clave y contenido, y nombra a quien no recibe el aviso", async () => {
    const s = servidor([turno(1), turno(2)]);
    const pasar = s.pasar({ aviso: (id) => (id === "t-2" ? "sin_canal" : "encolado") });
    let guardada: RespuestaFalsa | undefined;
    const { backend, u } = montar({
      [LISTA]: s.listar,
      // La primera vez se guarda y la respuesta se corta; la segunda el servidor devuelve lo guardado.
      [PASAR]: async (c, url) => {
        if (guardada !== undefined) return guardada;
        guardada = await pasar(c, url);
        return { status: 502, cuerpo: {} };
      },
    });
    await u.click(await screen.findByRole("button", { name: "Pedro · 2 de 2" }));
    await u.click(screen.getByRole("button", { name: "Pasar 2 turnos" }));
    await confirmarEnvio(u);
    expect(await screen.findByText("1 cliente no recibe el aviso: avisale vos. Cliente 2.")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.queryByText(/Puede haber clientes sin avisar/)).toBeNull();
    const [primera, segunda, ...mas] = cuerpos(backend, PASAR);
    expect(mas).toEqual([]);
    expect(segunda?.claveIdempotencia).toBe(primera?.claveIdempotencia);
    expect(segunda?.cuerpo).toEqual(primera?.cuerpo);
  });

  it("si tampoco responde la repetición, mira cómo quedó y avisa que puede haber clientes sin avisar", async () => {
    const s = servidor([turno(1), turno(2)]);
    const pasar = s.pasar();
    const { backend, u } = montar({
      [LISTA]: s.listar,
      // Se guardó, pero la respuesta no llegó.
      [PASAR]: (c, url) => {
        void pasar(c, url);
        return { status: 502, cuerpo: {} };
      },
    });
    await u.click(await screen.findByRole("button", { name: "Pedro · 2 de 2" }));
    await u.click(screen.getByRole("button", { name: "Pasar 2 turnos" }));
    await confirmarEnvio(u);
    await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    expect(screen.queryByText(/Pasamos|Listo/)).toBeNull();
    await mirarComoQuedo(u);
    expect(await screen.findByText("Listo. No queda ningún turno de Juanita.")).toBeInTheDocument();
    expect(screen.getByText("Puede haber clientes sin avisar.")).toBeInTheDocument();
    expect(backend.cuantas(PASAR)).toBe(2);
  });

  it("desde un turno se ve solo ese y al pasarlo aparecen los demás", async () => {
    const s = servidor([turno(1), turno(2)]);
    const { backend, u } = montar({ [LISTA]: s.listar, [PASAR]: s.pasar() }, { ruta: "/profesionales/p-1/turnos?turno=t-2" });
    expect(await screen.findByText("1 turno sin resolver")).toBeInTheDocument();
    expect(screen.queryByText(/Cliente 1 ·/)).toBeNull();
    expect(cuerpos(backend, LISTA)[0]?.url).toContain("turno_id=t-2");
    await u.selectOptions(screen.getByRole("combobox"), "p-2");
    await u.click(screen.getByRole("button", { name: "Pasar el turno" }));
    await confirmarEnvio(u);
    expect(await screen.findByText("Pasamos 1 de 1.")).toBeInTheDocument();
    expect(await screen.findByText(/Cliente 1 ·/)).toBeInTheDocument();
    expect(screen.queryByText(/No queda ningún turno/)).toBeNull();
  });
});

describe("nadie libre", () => {
  it("no ofrece mover ni pasar: solo cancelar, y nada se cancela sin confirmarlo", async () => {
    const s = servidor([turno(1, { pueden_tomarlo: [] }), turno(2, { pueden_tomarlo: [], cambio_pendiente: true })]);
    const { backend, u } = montar({
      [LISTA]: s.listar,
      "POST /turnos/t-1/cancelar": () => {
        s.estado.turnos = s.estado.turnos.filter((t) => t.id !== "t-1");
        return { cuerpo: { aviso: "sin_canal" } };
      },
    });
    expect(await screen.findByText("Nadie está libre para estos turnos. Podés cancelarlos.")).toBeInTheDocument();
    expect(screen.getAllByText("Nadie está libre")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Mover" })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Pasar/ })).toBeNull();
    await u.click(screen.getAllByRole("button", { name: "Cancelar turno" })[0]!);
    const hoja = screen.getByRole("dialog", { name: "¿Cancelar el turno de Cliente?" });
    expect(backend.cuantas("POST /turnos/t-1/cancelar")).toBe(0);
    await u.click(within(hoja).getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByText("Cancelado. El horario quedó libre.")).toBeInTheDocument();
    expect(screen.getByText(/no tiene un canal verificado/)).toBeInTheDocument();
    expect(screen.getByText("1 turno sin resolver")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Cancelar turno" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("También se cierra el pedido de cambio.");
  });

  it("un turno por aprobar se rechaza, no se cancela", async () => {
    const s = servidor([turno(1, { status: "pending", pueden_tomarlo: [] })]);
    const { backend, u } = montar({
      [LISTA]: s.listar,
      "POST /turnos/t-1/rechazar": () => {
        s.estado.turnos = [];
        return { cuerpo: {} };
      },
    });
    expect(await screen.findByRole("button", { name: "Rechazar turno" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancelar turno" })).toBeNull();
    await u.click(screen.getByRole("button", { name: "Rechazar turno" }));
    await u.type(screen.getByLabelText("Motivo (opcional)"), "No hay lugar");
    await u.click(screen.getByRole("button", { name: "Sí, rechazar" }));
    expect(await screen.findByText("Listo. No queda ningún turno de Juanita.")).toBeInTheDocument();
    expect(screen.getByText("Turno rechazado.")).toBeInTheDocument();
    expect(cuerpos(backend, "POST /turnos/t-1/rechazar")[0]?.cuerpo).toEqual({ motivo: "No hay lugar" });
    expect(backend.cuantas("POST /turnos/t-1/cancelar")).toBe(0);
  });
});
