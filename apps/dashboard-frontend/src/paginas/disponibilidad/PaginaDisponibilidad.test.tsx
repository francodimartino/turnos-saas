import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { PaginaDisponibilidad } from "./PaginaDisponibilidad";
import { mirarComoQuedo } from "../../test/sinSaber";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null };
const BETO = { id: "p-2", name: "Beto", is_active: false, tenant_user_id: null };
const regla = (id: string, day_of_week: number, desde: string, hasta: string, professional_id = "p-1") => ({
  id,
  professional_id,
  day_of_week,
  start_time: `${desde}:00`,
  end_time: `${hasta}:00`,
});
const LUNES = regla("r-1", 1, "09:00", "13:00");
const LUNES_TARDE = regla("r-2", 1, "14:00", "18:00");
const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
// 2027-01-01 00:00 en Buenos Aires = 03:00 UTC.
const FERIADO = { id: "b-1", professional_id: null, start_at: "2027-01-01T03:00:00+00:00", end_at: "2027-01-02T03:00:00+00:00", reason: null };
const VACACIONES = { id: "b-2", professional_id: "p-1", start_at: "2027-01-11T03:00:00+00:00", end_at: "2027-01-25T03:00:00+00:00", reason: "Vacaciones" };
const NO_GUARDADO = "No se guardó. Probá de nuevo.";
const falla = (status: number, mensaje = "Falló", codigo = "x"): RespuestaFalsa => ({ status, cuerpo: { detail: { codigo, mensaje } } });

function base(extra: Parameters<typeof instalarBackend>[0] = {}) {
  return instalarBackend({
    "GET /auth/sesion": [OWNER],
    "GET /profesionales": [{ cuerpo: [ANA, BETO] }],
    "GET /reglas-disponibilidad": (_c, url) => ({ cuerpo: url.includes("p-1") ? [LUNES, LUNES_TARDE] : [] }),
    "GET /bloqueos-disponibilidad": [{ cuerpo: [FERIADO, VACACIONES] }],
    "POST /reglas-disponibilidad": (cuerpo) => ({ status: 201, cuerpo: { id: "r-9", ...(cuerpo as object) } }),
    ...extra,
  });
}

/** Una respuesta que se suelta cuando el test quiere. */
function retenida() {
  let soltar!: (r: RespuestaFalsa) => void;
  const promesa = new Promise<RespuestaFalsa>((resolver) => (soltar = resolver));
  return { manejador: () => promesa, soltar: (r: RespuestaFalsa) => act(async () => soltar(r)) };
}

async function montar(extra: Parameters<typeof instalarBackend>[0] = {}) {
  const backend = base(extra);
  const u = userEvent.setup();
  montarConSesion(<PaginaDisponibilidad />);
  return { backend, u };
}

async function enHorarios(extra: Parameters<typeof instalarBackend>[0] = {}) {
  const r = await montar(extra);
  await screen.findByRole("button", { name: "9:00 a 13:00, lunes" });
  return r;
}

async function enBloqueos(extra: Parameters<typeof instalarBackend>[0] = {}) {
  const r = await montar(extra);
  await r.u.click(await screen.findByRole("button", { name: "Bloqueos" }));
  await screen.findByRole("button", { name: "Nuevo bloqueo" });
  return r;
}

type Usuario = ReturnType<typeof userEvent.setup>;
const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const guardar = (u: Usuario) => u.click(boton("Guardar horarios"));
const dia = (nombre: string) => screen.getByRole("listitem", { name: nombre });
const interruptor = (nombre: string) => screen.getByRole("switch", { name: `Atiende el ${nombre}` });
const poner = (etiqueta: string, valor: string) => fireEvent.change(screen.getByLabelText(etiqueta), { target: { value: valor } });
const pregunta = () => screen.queryByRole("alertdialog", { name: "Tenés cambios sin guardar." });
const hoja = () => screen.queryByRole("dialog");

async function agregar(u: Usuario, nombreDia: string, desde: string, hasta: string) {
  await u.click(boton(`+ Otro horario, ${nombreDia}`));
  poner("Desde", desde);
  poner("Hasta", hasta);
  await u.click(boton("Listo"));
}

describe("Disponibilidad: horarios", () => {
  it("muestra una fila por día, de lunes a domingo, con sus franjas", async () => {
    await enHorarios();
    expect(screen.getAllByRole("listitem").map((li) => li.getAttribute("aria-label"))).toEqual([
      "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo",
    ]);
    expect(dia("Lunes")).toHaveTextContent("LunSí9:00 a 13:0014:00 a 18:00+ Otro horario");
    expect(dia("Domingo")).toHaveTextContent("DomNoNo atiende+ Otro horario");
    expect(interruptor("lunes")).toBeChecked();
    expect(interruptor("domingo")).not.toBeChecked();
    expect(screen.getByRole("link", { name: "Volver a Hoy" })).toHaveTextContent("‹ Hoy");
    expect(boton("Ana")).toHaveAttribute("aria-pressed", "true");
    expect(boton("Beto (inactivo)")).toHaveAttribute("aria-pressed", "false");
  });

  it("agregar, cambiar y quitar no piden nada hasta Guardar horarios; después, un pedido por franja", async () => {
    const { backend, u } = await enHorarios({
      "PATCH /reglas-disponibilidad/r-1": () => ({ cuerpo: {} }),
      "DELETE /reglas-disponibilidad/r-2": [{ status: 204 }],
    });
    await agregar(u, "miércoles", "14:00", "18:30");
    expect(boton("14:00 a 18:30, miércoles")).toHaveFocus();
    await u.click(boton("9:00 a 13:00, lunes"));
    expect(screen.getByRole("dialog", { name: "Lunes" })).toBeInTheDocument();
    poner("Hasta", "12:00");
    await u.click(boton("Listo"));
    // Una franja nueva no se titula con el día sino con el botón que la abrió.
    await u.click(boton("+ Otro horario, jueves"));
    expect(screen.getByRole("dialog", { name: "Otro horario" })).toBeInTheDocument();
    await u.click(boton("Cerrar"));
    await u.click(boton("14:00 a 18:00, lunes"));
    await u.click(boton("Quitar"));
    expect(boton("+ Otro horario, lunes")).toHaveFocus();
    expect(backend.llamadas.filter((l) => !l.clave.startsWith("GET"))).toEqual([]);

    await guardar(u);
    expect(await screen.findByRole("status")).toHaveTextContent("Guardado");
    expect(screen.getByRole("status")).toHaveFocus();
    const escrituras = backend.llamadas.filter((l) => !l.clave.startsWith("GET"));
    expect(escrituras.map((l) => [l.clave, l.cuerpo])).toEqual([
      ["POST /reglas-disponibilidad", { professional_id: "p-1", day_of_week: 3, start_time: "14:00", end_time: "18:30" }],
      ["PATCH /reglas-disponibilidad/r-1", { day_of_week: 1, start_time: "09:00", end_time: "12:00" }],
      ["DELETE /reglas-disponibilidad/r-2", undefined],
    ]);
    // Sin cambios falsos: se cambia de profesional sin preguntar y el aviso no pasa al otro.
    await u.click(boton("Beto (inactivo)"));
    expect(pregunta()).not.toBeInTheDocument();
    expect(await screen.findByText("Este profesional no tiene horarios cargados: no se le ofrecen turnos.")).toBeInTheDocument();
    expect(screen.queryByText("Guardado")).not.toBeInTheDocument();
  });

  it("mientras guarda dice Guardando… y no se puede tocar nada", async () => {
    const espera = retenida();
    const { u } = await enHorarios({ "POST /reglas-disponibilidad": espera.manejador });
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    for (const b of [boton("Guardando…"), boton("Ana"), boton("Beto (inactivo)"), boton("Horarios"), boton("Bloqueos"),
      boton("9:00 a 13:00, lunes"), boton("+ Otro horario, lunes"), interruptor("lunes")]) {
      expect(b).toBeDisabled();
    }
    await espera.soltar({ status: 201, cuerpo: { id: "r-9" } });
    await waitFor(() => expect(screen.getByRole("status")).toHaveFocus());
    expect(screen.getByRole("status")).toHaveTextContent("Guardado");
    expect(boton("Guardar horarios")).toBeEnabled();
    expect(boton("Bloqueos")).toBeEnabled();
  });

  it("apagar un día quita sus franjas; volver a prenderlo las devuelve", async () => {
    const { backend, u } = await enHorarios({
      "DELETE /reglas-disponibilidad/r-1": [{ status: 204 }],
      "DELETE /reglas-disponibilidad/r-2": [{ status: 204 }],
    });
    await u.click(interruptor("lunes"));
    expect(dia("Lunes")).toHaveTextContent("No atiende");
    await u.click(interruptor("lunes"));
    await guardar(u);
    expect(screen.getByRole("status")).toHaveTextContent("No hay cambios para guardar");
    await u.click(interruptor("lunes"));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await guardar(u);
    await screen.findByText("Guardado");
    expect(backend.cuantas("DELETE /reglas-disponibilidad/r-1") + backend.cuantas("DELETE /reglas-disponibilidad/r-2")).toBe(2);
    await u.click(interruptor("martes"));
    expect(boton("9:00 a 18:00, martes")).toBeInTheDocument();
  });

  it.each([
    ["09:00", "08:00", "Hasta", "La hora de fin tiene que ser después del inicio."],
    ["09:00", "09:00", "Hasta", "La hora de fin tiene que ser después del inicio."],
    ["", "10:00", "Desde", "Ingresá la hora de inicio"],
    ["09:00", "", "Hasta", "Ingresá la hora de fin"],
  ])("de %s a %s: marca %s, lo enfoca y no cierra la hoja", async (desde, hasta, campo, mensaje) => {
    const { u } = await enHorarios();
    await agregar(u, "martes", desde, hasta);
    const control = screen.getByLabelText(campo);
    expect(control).toHaveAttribute("aria-invalid", "true");
    expect(control).toHaveAccessibleDescription(mensaje);
    expect(control).toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent(mensaje);
    // Al volver a abrir no queda el error.
    await u.click(boton("Cerrar"));
    if (pregunta()) await u.click(boton("Salir igual"));
    await u.click(boton("+ Otro horario, miércoles"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("las franjas superpuestas se aceptan, como hasta ahora", async () => {
    const { backend, u } = await enHorarios();
    await agregar(u, "lunes", "10:00", "11:00");
    await guardar(u);
    await screen.findByText("Guardado");
    expect(backend.cuantas("POST /reglas-disponibilidad")).toBe(1);
  });

  it.each(["Cerrar", "Escape", "velo"])("cerrar la hoja con cambios por %s pregunta antes", async (como) => {
    const { u } = await enHorarios();
    const cerrar = async () => {
      if (como === "Cerrar") await u.click(boton("Cerrar"));
      else if (como === "Escape") await u.keyboard("{Escape}");
      else fireEvent.mouseDown(document.querySelector(".ui-velo")!);
    };
    await u.click(boton("9:00 a 13:00, lunes"));
    poner("Hasta", "12:00");
    await cerrar();
    expect(pregunta()).toBeInTheDocument();
    // Escape sobre la pregunta la cierra a ella sola: no vuelve a preguntar.
    await u.keyboard("{Escape}");
    expect(pregunta()).not.toBeInTheDocument();
    expect(screen.getByLabelText("Hasta")).toHaveValue("12:00");
    await cerrar();
    await u.click(boton("Salir igual"));
    expect(hoja()).not.toBeInTheDocument();
    expect(boton("9:00 a 13:00, lunes")).toHaveFocus();
  });

  it("cerrar la hoja sin cambios no pregunta y devuelve el foco", async () => {
    const { u } = await enHorarios();
    await u.click(boton("+ Otro horario, lunes"));
    await u.keyboard("{Escape}");
    expect(pregunta()).not.toBeInTheDocument();
    expect(hoja()).not.toBeInTheDocument();
    expect(boton("+ Otro horario, lunes")).toHaveFocus();
  });

  it.each(["Beto (inactivo)", "Bloqueos"])("con cambios sin guardar, tocar %s pregunta", async (destino) => {
    const { u } = await enHorarios();
    await u.click(interruptor("lunes"));
    await u.click(boton(destino));
    await u.click(boton("Seguir editando"));
    expect(dia("Lunes")).toHaveTextContent("No atiende");
    await u.click(boton(destino));
    await u.click(boton("Salir igual"));
    expect(boton(destino)).toHaveAttribute("aria-pressed", "true");
    await u.click(boton(destino === "Bloqueos" ? "Horarios" : "Ana"));
    expect(await screen.findByRole("button", { name: "9:00 a 13:00, lunes" })).toBeInTheDocument();
  });

  it.each([
    ["un 500", () => falla(500)],
    ["la red", () => Promise.reject<RespuestaFalsa>(new TypeError("sin red"))],
  ])("si falla %s: avisa, conserva lo escrito y al reintentar no repite lo que entró", async (_n, fallar) => {
    let guardadas = [LUNES, LUNES_TARDE];
    let altas = 0;
    const { backend, u } = await enHorarios({
      "GET /reglas-disponibilidad": () => ({ cuerpo: guardadas }),
      "POST /reglas-disponibilidad": (cuerpo) => {
        altas += 1;
        if (altas === 2) return fallar();
        const nueva = { id: `r-${altas + 10}`, ...(cuerpo as Omit<typeof LUNES, "id">) };
        guardadas = [...guardadas, nueva];
        return { status: 201, cuerpo: nueva };
      },
    });
    await agregar(u, "martes", "09:00", "10:00");
    await agregar(u, "jueves", "09:00", "10:00");
    await guardar(u);
    await mirarComoQuedo(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(NO_GUARDADO);
    expect(alerta).toHaveFocus();
    expect(boton("9:00 a 10:00, jueves")).toBeInTheDocument();
    await guardar(u);
    await screen.findByText("Guardado");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(backend.cuantas("POST /reglas-disponibilidad")).toBe(3);
    expect(screen.getAllByRole("button", { name: "9:00 a 10:00, martes" })).toHaveLength(1);
  });

  it("si falla una baja a mitad de camino: lo demás queda guardado y al reintentar solo se quita lo que faltaba", async () => {
    let guardadas = [LUNES, LUNES_TARDE];
    let bajas = 0;
    const { backend, u } = await enHorarios({
      "GET /reglas-disponibilidad": () => ({ cuerpo: guardadas }),
      "POST /reglas-disponibilidad": (cuerpo) => {
        const nueva = { id: "r-9", ...(cuerpo as Omit<typeof LUNES, "id">) };
        guardadas = [...guardadas, nueva];
        return { status: 201, cuerpo: nueva };
      },
      "DELETE /reglas-disponibilidad/r-1": () => {
        guardadas = guardadas.filter((r) => r.id !== "r-1");
        return { status: 204 };
      },
      "DELETE /reglas-disponibilidad/r-2": () => {
        if (++bajas === 1) return falla(500);
        guardadas = guardadas.filter((r) => r.id !== "r-2");
        return { status: 204 };
      },
    });
    await u.click(interruptor("lunes"));
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    await mirarComoQuedo(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(NO_GUARDADO);
    expect(alerta).toHaveFocus();
    expect(dia("Lunes")).toHaveTextContent("No atiende");
    await guardar(u);
    await screen.findByText("Guardado");
    expect(backend.cuantas("POST /reglas-disponibilidad")).toBe(1);
    expect(backend.cuantas("DELETE /reglas-disponibilidad/r-1")).toBe(1);
    expect(backend.cuantas("DELETE /reglas-disponibilidad/r-2")).toBe(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("lo que otra persona cambió o quitó no se pisa ni se vuelve a crear al reintentar", async () => {
    let lecturas = 0;
    const despues = [{ ...LUNES_TARDE, end_time: "19:00:00" }];
    const { backend, u } = await enHorarios({
      "GET /reglas-disponibilidad": () => ({ cuerpo: ++lecturas === 1 ? [LUNES, LUNES_TARDE] : despues }),
      "POST /reglas-disponibilidad": () => falla(500),
    });
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    await mirarComoQuedo(u);
    await screen.findByRole("alert");
    expect(screen.queryByRole("button", { name: "9:00 a 13:00, lunes" })).not.toBeInTheDocument();
    expect(boton("14:00 a 19:00, lunes")).toBeInTheDocument();
    await guardar(u);
    await mirarComoQuedo(u);
    await screen.findByRole("alert");
    expect(backend.llamadas.filter((l) => /^(PATCH|DELETE)/.test(l.clave))).toEqual([]);
    expect(backend.llamadas.filter((l) => l.clave.startsWith("POST /reglas")).map((l) => (l.cuerpo as { day_of_week: number }).day_of_week)).toEqual([2, 2]);
  });

  it("si se cruza con un cambio ajeno lo dice y conserva lo escrito", async () => {
    let lecturas = 0;
    const { u } = await enHorarios({
      "GET /reglas-disponibilidad": () => ({ cuerpo: ++lecturas === 1 ? [LUNES] : [{ ...LUNES, end_time: "11:00:00" }] }),
      "PATCH /reglas-disponibilidad/r-1": () => falla(500),
    });
    await u.click(boton("9:00 a 13:00, lunes"));
    poner("Hasta", "12:00");
    await u.click(boton("Listo"));
    await guardar(u);
    await mirarComoQuedo(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(NO_GUARDADO);
    expect(alerta).toHaveTextContent("Otra persona dejó ese horario en lunes 9:00 a 11:00.");
    expect(boton("9:00 a 12:00, lunes")).toBeInTheDocument();
  });

  it("si no se pudo releer, no deja repetir hasta leer y no vuelve a mandar un alta que había entrado", async () => {
    let lecturas = 0;
    const { backend, u } = await enHorarios({
      "GET /reglas-disponibilidad": () => {
        lecturas += 1;
        if (lecturas === 2 || lecturas === 3) return falla(500);
        return { cuerpo: lecturas === 1 ? [LUNES] : [LUNES, regla("r-5", 2, "09:00", "10:00")] };
      },
      "POST /reglas-disponibilidad": () => falla(500),
    });
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    const ver = () => u.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
    await ver();
    expect(await screen.findByText("Seguimos sin conexión. Probá de nuevo en un rato.")).toBeInTheDocument();
    await ver();
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.cuantas("POST /reglas-disponibilidad")).toBe(1);
  });

  it("si el pedido falló pero el cambio entró, no anuncia un error", async () => {
    let lecturas = 0;
    await enHorarios({
      "GET /reglas-disponibilidad": () => ({ cuerpo: ++lecturas === 1 ? [LUNES] : [LUNES, regla("r-5", 2, "09:00", "10:00")] }),
      "POST /reglas-disponibilidad": () => falla(503, "No se pudo confirmar", "resultado_incierto"),
    });
    const u = userEvent.setup();
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si no se sabe si quedó guardado, se dice eso", async () => {
    let lecturas = 0;
    const { u } = await enHorarios({
      "GET /reglas-disponibilidad": () => (++lecturas === 1 ? { cuerpo: [LUNES] } : falla(500)),
      "POST /reglas-disponibilidad": () => falla(503, "No se pudo confirmar si el cambio se guardó.", "resultado_incierto"),
    });
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    await u.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText("Seguimos sin conexión. Probá de nuevo en un rato.")).toBeInTheDocument();
    expect(screen.queryByText(/No se guardó/)).toBeNull();
  });

  it("un 403 dice que falta permiso, y el aviso no sigue en otro profesional ni al seguir editando", async () => {
    const { u } = await enHorarios({ "POST /reglas-disponibilidad": () => falla(403) });
    await agregar(u, "martes", "09:00", "10:00");
    await guardar(u);
    expect(await screen.findByRole("alert")).toHaveTextContent("No tenés permiso para hacer este cambio");
    await u.click(interruptor("jueves"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await guardar(u);
    await screen.findByRole("alert");
    await u.click(boton("Beto (inactivo)"));
    await u.click(boton("Salir igual"));
    await screen.findByText(/no tiene horarios cargados/);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("un 422 del servidor abre la franja con el campo marcado y enfocado", async () => {
    const { u } = await enHorarios({
      "PATCH /reglas-disponibilidad/r-1": () => falla(422, "La hora de fin debe ser posterior a la hora de inicio.", "valor_invalido"),
    });
    await u.click(boton("9:00 a 13:00, lunes"));
    poner("Hasta", "12:00");
    await u.click(boton("Listo"));
    await guardar(u);
    const hasta = await screen.findByLabelText("Hasta");
    expect(hasta).toHaveAttribute("aria-invalid", "true");
    expect(hasta).toHaveAccessibleDescription("La hora de fin debe ser posterior a la hora de inicio.");
    await waitFor(() => expect(hasta).toHaveFocus());
  });

  it("mientras carga dice Cargando…, con bloques que aparecen a los 300 ms", async () => {
    const espera = retenida();
    await montar({ "GET /reglas-disponibilidad": espera.manejador });
    await screen.findByRole("button", { name: "Ana" });
    const cargando = screen.getByRole("status");
    expect(cargando).toHaveTextContent("Cargando…");
    expect(cargando).toHaveAttribute("aria-busy", "true");
    expect(cargando.querySelectorAll(".disp-esqueleto-fila")).toHaveLength(0);
    await waitFor(() => expect(cargando.querySelectorAll(".disp-esqueleto-fila")).toHaveLength(3));
    await espera.soltar({ cuerpo: [] });
    expect(screen.queryByText("Cargando…")).not.toBeInTheDocument();
  });

  it.each([
    ["GET /profesionales", "los profesionales"],
    ["GET /reglas-disponibilidad", "los horarios"],
    ["GET /bloqueos-disponibilidad", "los bloqueos"],
  ])("si falla %s lo dice y Reintentar vuelve a pedir", async (clave, que) => {
    const espera = retenida();
    let veces = 0;
    const { u } = await montar({ [clave]: () => (++veces === 1 ? falla(500) : espera.manejador()) });
    if (clave.includes("bloqueos")) await u.click(await screen.findByRole("button", { name: "Bloqueos" }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(`Algo se trabó.No pudimos cargar ${que}. Tus turnos siguen guardados.`);
    await u.click(boton("Reintentar"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveFocus();
    await espera.soltar({ cuerpo: [] });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("la respuesta tardía de un profesional no pisa la del que se eligió después", async () => {
    const espera = retenida();
    const { u } = await montar({
      "GET /reglas-disponibilidad": (_c, url) => (url.includes("p-1") ? espera.manejador() : { cuerpo: [regla("r-3", 5, "10:00", "11:00", "p-2")] }),
    });
    await u.click(await screen.findByRole("button", { name: "Beto (inactivo)" }));
    await screen.findByRole("button", { name: "10:00 a 11:00, viernes" });
    await espera.soltar({ cuerpo: [LUNES] });
    expect(screen.queryByRole("button", { name: "9:00 a 13:00, lunes" })).not.toBeInTheDocument();
  });

  it("sin manage_schedule se ve todo y no se puede tocar nada", async () => {
    const { u } = await montar({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] })] });
    await screen.findByText("9:00 a 13:00");
    // Sin interruptor, el nombre del día va escrito (no solo como etiqueta de la fila).
    for (const nombre of ["Lunes", "Domingo"]) {
      expect(within(dia(nombre)).getByText(nombre)).toHaveClass("ui-solo-lectores");
    }
    expect(screen.getByText(/Solo podés ver la disponibilidad/)).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Guardar|Otro horario|9:00/ })).not.toBeInTheDocument();
    await u.click(boton("Bloqueos"));
    await screen.findByText("Vie 1 de enero");
    expect(screen.queryByRole("button", { name: /Nuevo bloqueo|enero/ })).not.toBeInTheDocument();
    expect(screen.queryByText("›")).not.toBeInTheDocument();
  });

  it("con manage_schedule sin ser owner aparecen las acciones", async () => {
    await enHorarios({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_schedule"] })] });
    expect(boton("Guardar horarios")).toBeInTheDocument();
  });

  it("sin profesionales indica cargar uno primero y los bloqueos del local siguen disponibles", async () => {
    const { u } = await montar({ "GET /profesionales": [{ cuerpo: [] }] });
    expect(await screen.findByText("Primero cargá un profesional en la sección Profesionales.")).toBeInTheDocument();
    await u.click(boton("Bloqueos"));
    expect(await screen.findByText("Vie 1 de enero")).toBeInTheDocument();
  });
});

const DESDE = "Desde";
const HASTA = "Hasta";

describe("Disponibilidad: bloqueos", () => {
  it("lista fecha o rango, a quién alcanza y el motivo, en la zona del negocio aunque el equipo esté en otra", async () => {
    vi.stubEnv("TZ", "Asia/Tokyo");
    await enBloqueos();
    expect(screen.getByRole("heading", { name: "Feriados y vacaciones" })).toBeInTheDocument();
    const filas = within(await screen.findByRole("list", { name: "Bloqueos" })).getAllByRole("button");
    expect(filas.map((f) => f.textContent)).toEqual(["Vie 1 de eneroTodo el local›", "11 al 24 de eneroAna · Vacaciones›"]);
  });

  it("vacío", async () => {
    await enBloqueos({ "GET /bloqueos-disponibilidad": [{ cuerpo: [] }] });
    expect(await screen.findByText("No hay bloqueos cargados.")).toBeInTheDocument();
  });

  it("da de alta con la zona del negocio: Guardando… y después Guardado sobre la lista", async () => {
    vi.stubEnv("TZ", "Asia/Tokyo");
    const espera = retenida();
    const { backend, u } = await enBloqueos({ "POST /bloqueos-disponibilidad": espera.manejador });
    await u.click(boton("Nuevo bloqueo"));
    expect(screen.getByRole("heading", { name: "Nuevo bloqueo" })).toHaveFocus();
    expect(screen.queryByRole("heading", { name: "Disponibilidad" })).not.toBeInTheDocument();
    await u.selectOptions(screen.getByLabelText("¿De quién?"), "p-2");
    poner(DESDE, "2027-03-01T10:00");
    poner(HASTA, "2027-03-01T11:00");
    await u.type(screen.getByLabelText("Motivo (opcional)"), "Médico");
    await u.click(boton("Guardar bloqueo"));
    for (const b of [boton("Guardando…"), boton("‹ Disponibilidad"), screen.getByLabelText(DESDE), screen.getByLabelText("Motivo (opcional)")]) {
      expect(b).toBeDisabled();
    }
    await espera.soltar({ status: 201, cuerpo: {} });
    expect(await screen.findByText("Guardado")).toHaveFocus();
    expect(backend.llamadas.find((l) => l.clave === "POST /bloqueos-disponibilidad")?.cuerpo).toEqual({
      professional_id: "p-2",
      start_at: "2027-03-01T10:00:00-03:00",
      end_at: "2027-03-01T11:00:00-03:00",
      reason: "Médico",
    });
    expect(backend.cuantas("GET /bloqueos-disponibilidad")).toBe(2);
    expect(pregunta()).not.toBeInTheDocument();
    await u.click(boton("Nuevo bloqueo"));
    await u.click(boton("‹ Disponibilidad"));
    expect(screen.queryByText("Guardado")).not.toBeInTheDocument();
  });

  it("edita lo guardado sin cambiar el alcance", async () => {
    const { backend, u } = await enBloqueos({ "PATCH /bloqueos-disponibilidad/b-2": () => ({ cuerpo: {} }) });
    await u.click(await screen.findByRole("button", { name: /11 al 24 de enero/ }));
    expect(screen.getByLabelText("¿De quién?")).toBeDisabled();
    expect(screen.getByLabelText(DESDE)).toHaveValue("2027-01-11T00:00");
    await u.click(boton("Guardar bloqueo"));
    await screen.findByText("Guardado");
    expect(backend.llamadas.find((l) => l.clave === "PATCH /bloqueos-disponibilidad/b-2")?.cuerpo).toEqual({
      start_at: "2027-01-11T00:00:00-03:00",
      end_at: "2027-01-25T00:00:00-03:00",
      reason: "Vacaciones",
    });
  });

  it("volver sin cambios no pregunta ni vuelve a pedir la lista, y el foco va a la fila", async () => {
    const { backend, u } = await enBloqueos();
    await u.click(await screen.findByRole("button", { name: /11 al 24 de enero/ }));
    await u.click(boton("‹ Disponibilidad"));
    expect(boton(/11 al 24 de enero/)).toHaveFocus();
    expect(backend.cuantas("GET /bloqueos-disponibilidad")).toBe(1);
    await u.click(boton("Nuevo bloqueo"));
    await u.click(boton("‹ Disponibilidad"));
    expect(boton("Nuevo bloqueo")).toHaveFocus();
  });

  it("volver con cambios pregunta", async () => {
    const { u } = await enBloqueos();
    await u.click(boton("Nuevo bloqueo"));
    await u.type(screen.getByLabelText("Motivo (opcional)"), "Feriado");
    await u.click(boton("‹ Disponibilidad"));
    await u.click(boton("Seguir editando"));
    expect(screen.getByLabelText("Motivo (opcional)")).toHaveValue("Feriado");
    await u.click(boton("‹ Disponibilidad"));
    await u.click(boton("Salir igual"));
    expect(boton("Nuevo bloqueo")).toHaveFocus();
  });

  it.each([
    ["", "", DESDE, "Ingresá cuándo empieza el bloqueo"],
    ["2027-01-01T10:00", "", HASTA, "Ingresá cuándo termina el bloqueo"],
    ["2027-01-01T10:00", "2027-01-01T09:00", HASTA, "El fin debe ser posterior al inicio"],
  ])("de «%s» a «%s»: marca y enfoca %s", async (desde, hasta, campo, mensaje) => {
    const { backend, u } = await enBloqueos();
    await u.click(boton("Nuevo bloqueo"));
    poner(DESDE, desde);
    poner(HASTA, hasta);
    await u.click(boton("Guardar bloqueo"));
    const control = screen.getByLabelText(campo);
    expect(control).toHaveAttribute("aria-invalid", "true");
    expect(control).toHaveAccessibleDescription(`Hora de Buenos Aires. ${mensaje}`);
    expect(control).toHaveFocus();
    expect(backend.cuantas("POST /bloqueos-disponibilidad")).toBe(0);
  });

  it("un 422 del servidor va junto al campo, y no aparece en otro bloqueo", async () => {
    const { u } = await enBloqueos({
      "PATCH /bloqueos-disponibilidad/b-1": () => falla(422, "El bloqueo debe durar más de cero.", "valor_invalido"),
    });
    await u.click(await screen.findByRole("button", { name: /Vie 1 de enero/ }));
    await u.click(boton("Guardar bloqueo"));
    await waitFor(() => expect(screen.getByLabelText(HASTA)).toHaveFocus());
    expect(screen.getByLabelText(HASTA)).toHaveAccessibleDescription(/más de cero/);
    await u.click(boton("‹ Disponibilidad"));
    await u.click(boton(/11 al 24 de enero/));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["un 500", () => falla(500)],
    ["la red", () => Promise.reject<RespuestaFalsa>(new TypeError("sin red"))],
  ])("si al guardar falla %s: avisa y conserva lo escrito", async (_n, fallar) => {
    const { u } = await enBloqueos({ "POST /bloqueos-disponibilidad": fallar });
    await u.click(boton("Nuevo bloqueo"));
    poner(DESDE, "2027-01-01T10:00");
    poner(HASTA, "2027-01-01T11:00");
    await u.click(boton("Guardar bloqueo"));
    await mirarComoQuedo(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(NO_GUARDADO);
    expect(alerta).toHaveFocus();
    expect(screen.getByLabelText(HASTA)).toHaveValue("2027-01-01T11:00");
    expect(boton("Guardar bloqueo")).toBeEnabled();
  });

  const NUEVO = { id: "b-9", professional_id: null, start_at: "2027-03-01T13:00:00+00:00", end_at: "2027-03-01T14:00:00+00:00", reason: null };
  const INCIERTO = () => falla(503, "No se pudo confirmar si el cambio se guardó.", "resultado_incierto");

  async function altaQueFalla(u: Usuario) {
    await u.click(boton("Nuevo bloqueo"));
    poner(DESDE, "2027-03-01T10:00");
    poner(HASTA, "2027-03-01T11:00");
    await u.click(boton("Guardar bloqueo"));
  }

  it.each([
    ["resultado incierto", INCIERTO],
    ["un 500", () => falla(500)],
  ])("tras %s vuelve a leer: si el bloqueo entró, queda Guardado y no se puede cargar dos veces", async (_n, fallar) => {
    let lecturas = 0;
    const { backend, u } = await enBloqueos({
      "GET /bloqueos-disponibilidad": () => ({ cuerpo: ++lecturas === 1 ? [] : [NUEVO] }),
      "POST /bloqueos-disponibilidad": fallar,
    });
    await altaQueFalla(u);
    await mirarComoQuedo(u);
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(await screen.findByText("Lun 1 de marzo, 10:00 a 11:00")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(backend.cuantas("POST /bloqueos-disponibilidad")).toBe(1);
  });

  it("tras un resultado incierto que no entró, la lista se vuelve a leer y el foco no se pierde", async () => {
    const { backend, u } = await enBloqueos({ "POST /bloqueos-disponibilidad": INCIERTO });
    await altaQueFalla(u);
    await mirarComoQuedo(u);
    expect(await screen.findByRole("alert")).toHaveTextContent(NO_GUARDADO);
    await waitFor(() => expect(backend.cuantas("GET /bloqueos-disponibilidad")).toBeGreaterThanOrEqual(3));
    expect(screen.getByLabelText(HASTA)).toHaveValue("2027-03-01T11:00");
    await u.click(boton("‹ Disponibilidad"));
    await u.click(boton("Salir igual"));
    expect(boton("Nuevo bloqueo")).toHaveFocus();
  });

  it("si es incierto y no se puede releer, lo dice; al mirar de nuevo encuentra lo que entr, lo dice; al reintentar mira antes de volver a mandar", async () => {
    let lecturas = 0;
    const { backend, u } = await enBloqueos({
      "GET /bloqueos-disponibilidad": () => {
        lecturas += 1;
        if (lecturas === 1) return { cuerpo: [] };
        return lecturas <= 3 ? falla(500) : { cuerpo: [NUEVO] };
      },
      "POST /bloqueos-disponibilidad": INCIERTO,
    });
    await altaQueFalla(u);
    await u.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText("Seguimos sin conexión. Probá de nuevo en un rato.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    expect(backend.cuantas("POST /bloqueos-disponibilidad")).toBe(1);
  });

  async function pedirBorrado(u: Usuario) {
    await u.click(await screen.findByRole("button", { name: /11 al 24 de enero/ }));
    await u.click(boton("Quitar bloqueo"));
    return screen.getByRole("alertdialog", { name: "¿Quitar este bloqueo?" });
  }

  it("Volver, Escape y el velo no borran y devuelven el foco al enlace", async () => {
    const { backend, u } = await enBloqueos();
    for (const cerrar of [
      () => u.click(boton("Volver")),
      () => u.keyboard("{Escape}"),
      async () => void fireEvent.click(document.querySelector(".aviso-cambios-velo")!),
    ]) {
      if (screen.queryByRole("button", { name: "Quitar bloqueo" })) await u.click(boton("Quitar bloqueo"));
      else await pedirBorrado(u);
      expect(boton("Volver")).toHaveFocus();
      await cerrar();
      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
      expect(boton("Quitar bloqueo")).toHaveFocus();
    }
    expect(backend.cuantas("DELETE /bloqueos-disponibilidad/b-2")).toBe(0);
  });

  it("mientras borra dice Borrando… y no se cierra; después vuelve a la lista", async () => {
    const espera = retenida();
    let lecturas = 0;
    const { u } = await enBloqueos({
      "DELETE /bloqueos-disponibilidad/b-2": espera.manejador,
      "GET /bloqueos-disponibilidad": () => ({ cuerpo: ++lecturas === 1 ? [FERIADO, VACACIONES] : [FERIADO] }),
    });
    const dialogo = await pedirBorrado(u);
    await u.click(boton("Sí, eliminar"));
    expect(boton("Borrando…")).toBeDisabled();
    expect(boton("Volver")).toBeDisabled();
    expect(boton("Guardar bloqueo")).toBeDisabled();
    expect(boton("Quitar bloqueo")).toBeDisabled();
    expect(dialogo).toHaveFocus();
    await u.keyboard("{Escape}");
    fireEvent.click(document.querySelector(".aviso-cambios-velo")!);
    expect(dialogo).toBeInTheDocument();
    await espera.soltar({ status: 204 });
    await waitFor(() => expect(boton("Nuevo bloqueo")).toHaveFocus());
    await screen.findByText("Vie 1 de enero");
    expect(screen.queryByText("11 al 24 de enero")).not.toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it.each([
    ["un 403", () => falla(403), "No tenés permiso para hacer este cambio"],
    ["un 409", () => falla(409, "Otro cambio se cruzó con este y no se guardó. Reintentá.", "conflicto_concurrente"), "Otro cambio se cruzó con este y no se guardó. Reintentá."],
    ["un 500", () => falla(500, "texto interno"), NO_GUARDADO],
    ["la red", () => Promise.reject<RespuestaFalsa>(new TypeError("sin red")), NO_GUARDADO],
  ])("si al borrar falla %s lo dice en el formulario", async (_n, fallar, mensaje) => {
    const { u } = await enBloqueos({ "DELETE /bloqueos-disponibilidad/b-2": fallar });
    await pedirBorrado(u);
    await u.click(boton("Sí, eliminar"));
    if (mensaje === NO_GUARDADO) await mirarComoQuedo(u);
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(mensaje);
    expect(alerta).toHaveFocus();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it.each([
    ["el servidor falló pero lo había borrado", () => falla(500)],
    ["ya no existía", () => falla(404, "El bloqueo no existe", "no_encontrado")],
  ])("si %s, vuelve a la lista sin anunciar un error", async (_n, fallar) => {
    let lecturas = 0;
    const { u } = await enBloqueos({
      "GET /bloqueos-disponibilidad": () => ({ cuerpo: ++lecturas === 1 ? [FERIADO, VACACIONES] : [FERIADO] }),
      "DELETE /bloqueos-disponibilidad/b-2": fallar,
    });
    await pedirBorrado(u);
    
    await u.click(boton("Sí, eliminar"));
    if (_n.includes("falló")) await mirarComoQuedo(u);
    await waitFor(() => expect(boton("Nuevo bloqueo")).toHaveFocus());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si no se puede saber si se borró, no afirma que no", async () => {
    let lecturas = 0;
    const { u } = await enBloqueos({
      "GET /bloqueos-disponibilidad": () => (++lecturas === 1 ? { cuerpo: [VACACIONES] } : falla(500)),
      "DELETE /bloqueos-disponibilidad/b-2": () => falla(500),
    });
    await pedirBorrado(u);
    await u.click(boton("Sí, eliminar"));
    await u.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByText("Seguimos sin conexión. Probá de nuevo en un rato.")).toBeInTheDocument();
    expect(screen.queryByText(NO_GUARDADO)).not.toBeInTheDocument();
  });
});
