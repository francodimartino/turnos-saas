import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, useLocation } from "react-router-dom";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Esquemas } from "../api/tipos";
import { asentar, errorDePrueba, huecosDePrueba, instalarBackend, negocioDePrueba, retenida, type RespuestaFalsa, type Retenida } from "../test/falsoBackend";
import { escribirHoja } from "../test/estilos";

const SLUG = "barberia-del-centro";
const TOKEN = "tok_Abc-123";
const NEGOCIO = `GET /negocios/${SLUG}`;
const VER = `POST /negocios/${SLUG}/enlace-turno`;
const CONFIRMAR = `${VER}/confirmar`;
const CANCELAR = `${VER}/cancelar`;
const HORARIOS = `${VER}/horarios`;
const MOVER = `${VER}/mover`;
const AHORA = new Date("2026-12-30T09:00:00-03:00");
const NUEVO = "2026-12-31T10:00:00-03:00";

function turno(cambios: Partial<Esquemas["EnlaceTurnoOut"]> = {}): Esquemas["EnlaceTurnoOut"] {
  return {
    negocio: "Barbería del Centro",
    codigo: "K7M4",
    servicio: "Corte de pelo",
    profesional: "Ana",
    inicio: "2026-12-30T15:00:00-03:00",
    fin: "2026-12-30T15:30:00-03:00",
    estado: "confirmed",
    confirmado: false,
    inicio_propuesto: null,
    fin_propuesto: null,
    cambio_vence_en: null,
    atendia_antes: null,
    profesional_atiende: true,
    en_plazo: true,
    horas_plazo: 2,
    contacto: null,
    ...cambios,
  };
}

const ve = (cambios: Partial<Esquemas["EnlaceTurnoOut"]> = {}): RespuestaFalsa => ({ cuerpo: turno(cambios) });
const MOVIDO: Esquemas["MovimientoOut"] = {
  id: "c4d5e6f7-0a1b-4c2d-8e3f-a1b2c3d4e5f6",
  codigo: "K7M4",
  resultado: "movido",
  inicio: NUEVO,
  fin: "2026-12-31T10:30:00-03:00",
  inicio_propuesto: null,
  fin_propuesto: null,
  cambio_vence_en: null,
};
const CANCELADO: RespuestaFalsa = { cuerpo: { id: MOVIDO.id, estado: "cancelled", inicio: turno().inicio, fin: turno().fin, codigo: "Z9X8" } };
const CAIDA = () => Promise.reject(new TypeError("Failed to fetch"));

type Rutas = Parameters<typeof instalarBackend>[0];
const backend = (rutas: Rutas) => instalarBackend({ [NEGOCIO]: [{ cuerpo: negocioDePrueba() }], [VER]: [ve()], ...rutas });

function Ubicacion() {
  const u = useLocation();
  return (
    <p data-testid="ubicacion">
      {u.pathname}|{u.search}|{u.hash}|{JSON.stringify(u.state)}
    </p>
  );
}

function abrir(entrada: string | { pathname: string; state: unknown } = `/${SLUG}/turno#${TOKEN}`) {
  return render(
    <MemoryRouter initialEntries={[entrada]}>
      <App />
      <Ubicacion />
      <Link to={`/${SLUG}/turno#otro-token`}>otro enlace</Link>
    </MemoryRouter>,
  );
}

const titulo = (nombre: string) => screen.findByRole("heading", { level: 2, name: nombre });
const boton = (nombre: string) => screen.getByRole("button", { name: nombre });
const tocar = (nombre: string) => userEvent.click(boton(nombre));
const hoja = () => within(screen.getByRole("dialog"));
const cuerpos = (b: ReturnType<typeof instalarBackend>, clave: string) => b.llamadas.filter((l) => l.clave === clave).map((l) => l.cuerpo);

async function abrirHoja(cual: "Cancelar" | "Cambiar") {
  await userEvent.click(await screen.findByRole("button", { name: cual }));
}

async function elegirHorario() {
  await abrirHoja("Cambiar");
  await userEvent.click(await hoja().findByRole("radio", { name: /jueves,? 31 de diciembre/i }));
  await userEvent.click(await hoja().findByRole("radio", { name: "10:00" }));
}

const huecos = { cuerpo: { ...huecosDePrueba([NUEVO]), limite_alcanzado: true, ultima_fecha: "2026-12-31" } };

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: AHORA });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  delete window.turnstile;
  document.title = "";
});

describe("/<slug>/turno: el token", () => {
  it("viaja solo en el cuerpo: se saca de la dirección, queda en el historial y no en el navegador", async () => {
    const b = backend({});
    abrir();
    await titulo("¿Venís?");
    expect(cuerpos(b, VER)).toEqual([{ token: TOKEN }]);
    for (const l of b.llamadas) expect(l.url).not.toContain(TOKEN);
    await waitFor(() => expect(screen.getByTestId("ubicacion")).toHaveTextContent(`/${SLUG}/turno|||{"enlace":"${TOKEN}"}`));
    expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
    expect(document.cookie).toBe("");
    expect(document.querySelector(".pagina-enlace")!.innerHTML).not.toContain(TOKEN);
  });

  it("al recargar o volver atrás lo toma del historial", async () => {
    const b = backend({});
    abrir({ pathname: `/${SLUG}/turno`, state: { enlace: TOKEN } });
    await titulo("¿Venís?");
    expect(cuerpos(b, VER)).toEqual([{ token: TOKEN }]);
  });

  it("un slug anterior lleva al vigente sin perderlo", async () => {
    const b = instalarBackend({ "GET /negocios/nombre-viejo": [{ cuerpo: negocioDePrueba() }], [NEGOCIO]: [{ cuerpo: negocioDePrueba() }], [VER]: [ve()] });
    abrir(`/nombre-viejo/turno#${TOKEN}`);
    await titulo("¿Venís?");
    await waitFor(() => expect(screen.getByTestId("ubicacion")).toHaveTextContent(`/${SLUG}/turno|||{"enlace":"${TOKEN}"}`));
    expect(cuerpos(b, VER).at(-1)).toEqual({ token: TOKEN });
  });

  it("la respuesta tardía de un enlace no pisa la del que se abrió después", async () => {
    const primera = retenida();
    let pedidos = 0;
    backend({ [VER]: (_u, cuerpo) => (++pedidos === 1 ? primera.manejar() : ve({ codigo: (cuerpo as { token: string }).token === "otro-token" ? "OTRO" : "MAL" })) });
    abrir();
    await primera.llego;
    await userEvent.click(screen.getByRole("link", { name: "otro enlace" }));
    await screen.findByText("Tu turno · OTRO");
    await primera.soltar(ve({ codigo: "VIEJO" }));
    await asentar();
    expect(screen.queryByText("Tu turno · VIEJO")).not.toBeInTheDocument();
  });

  it("sin token, o con uno que no sirve, dice que el enlace no funciona y ofrece Mis turnos", async () => {
    const b = backend({ [VER]: [errorDePrueba(404, "enlace_no_disponible")] });
    const vista = abrir(`/${SLUG}/turno`);
    await titulo("Este enlace no funciona.");
    expect(screen.getByRole("link", { name: "Ver mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    expect(b.cuantas(VER)).toBe(0);
    vista.unmount();
    abrir();
    await titulo("Este enlace no funciona.");
    expect(b.cuantas(VER)).toBe(1);
  });
});

describe("/<slug>/turno: ver", () => {
  it("mientras carga lo anuncia; después muestra el talón, el plazo y las acciones", async () => {
    const carga = retenida();
    backend({ [VER]: carga.manejar });
    abrir();
    const estado = (await screen.findByText("Cargando tu turno…")).parentElement!;
    expect(estado).toHaveAttribute("role", "status");
    expect(estado).toHaveAttribute("aria-busy", "true");
    await carga.soltar(ve());
    await titulo("¿Venís?");
    const talon = within(screen.getByRole("article", { name: "Tu turno" }));
    expect(talon.getByText("Tu turno · K7M4")).toBeInTheDocument();
    expect(talon.getByText("15:00")).toBeInTheDocument();
    expect(talon.getByText("miércoles 30 de diciembre")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Tu turno" })).toHaveTextContent("Corte de pelo con Ana · 30 min");
    expect(talon.getByText("AGENDADO")).toBeInTheDocument();
    expect(screen.getByText("Podés cambiarlo o cancelarlo hasta las 13:00 de hoy.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    expect(screen.getByRole("button", { name: "Reportar este negocio" })).toBeInTheDocument();
    for (const nombre of ["Confirmo", "Cambiar", "Cancelar"]) expect(boton(nombre)).toBeEnabled();
    await waitFor(() => expect(document.title).toBe("Tu turno — Barbería del Centro"));
  });

  it.each([
    ["2026-12-31T15:00:00-03:00", "las 13:00 de mañana"],
    ["2027-01-04T15:00:00-03:00", "las 13:00 del lunes, 4 de enero"],
  ])("el plazo de un turno del %s se dice como %s", async (inicio, cuando) => {
    backend({ [VER]: [ve({ inicio, fin: inicio })] });
    abrir();
    await titulo("¿Venís?");
    expect(document.body).toHaveTextContent(new RegExp(`hasta ${cuando.replace(",", ",?")}\\.`));
  });

  it.each([
    ["sin conexión", CAIDA, "Sin conexión. Revisá internet y probá de nuevo."],
    ["429", () => errorDePrueba(429, "demasiados_intentos", { "Retry-After": "120" }), "Probaste muchas veces. Probá de nuevo en 2 minutos."],
    ["503", () => errorDePrueba(503, "base_no_disponible", { "Retry-After": "4" }), "El servicio no está disponible en este momento. Probá de nuevo en 4 segundos."],
    ["500", () => errorDePrueba(500, "error_interno"), "No pudimos cargar tu turno. Probá de nuevo en unos instantes."],
  ] as const)("%s: lo dice y reintentar vuelve a pedirlo", async (_n, falla, mensaje) => {
    let pedidos = 0;
    const b = backend({ [VER]: () => (++pedidos === 1 ? falla() : ve()) });
    abrir();
    await titulo("Algo se trabó.");
    expect(screen.getByRole("alert")).toHaveTextContent(mensaje);
    await tocar("Reintentar");
    await titulo("¿Venís?");
    expect(b.cuantas(VER)).toBe(2);
  });

  it("un turno por aprobar lleva EN ESPERA y, al confirmar, sigue esperando al local", async () => {
    backend({ [VER]: [ve({ estado: "pending" })], [CONFIRMAR]: [ve({ estado: "pending", confirmado: true })] });
    abrir();
    await titulo("Falta el OK del local.");
    expect(screen.getByText("EN ESPERA")).toBeInTheDocument();
    await tocar("Confirmo");
    expect(await screen.findByText("Anotamos que venís.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirmo" })).not.toBeInTheDocument();
  });

  it("con un cambio pedido lo dice y no ofrece cambiar de nuevo", async () => {
    backend({ [VER]: [ve({ inicio_propuesto: NUEVO })] });
    abrir();
    expect(await screen.findByText(/Pediste moverlo al jueves,? 31 de diciembre, 10:00 hs\. Tu turno sigue en su horario hasta que el negocio responda\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cambiar" })).not.toBeInTheDocument();
    expect(boton("Cancelar")).toBeEnabled();
  });

  it.each([".", ",", ")", ".\"", "…"])("ignora la puntuación que se pegó al final del enlace (%s) y nada más", async (cola) => {
    const b = backend({});
    abrir(`/${SLUG}/turno#${TOKEN}${cola}`);
    await screen.findByRole("article", { name: "Tu turno" });
    expect(cuerpos(b, VER)).toEqual([{ token: TOKEN }]);
  });

  it.each([`.${TOKEN}`, `${TOKEN}-_`, `${TOKEN}.x`])("lo que puede ser del token se manda tal cual (%s)", async (escrito) => {
    const b = backend({});
    abrir(`/${SLUG}/turno#${escrito}`);
    await waitFor(() => expect(cuerpos(b, VER)).toEqual([{ token: escrito }]));
  });

  it("el contacto va bajo 'Contacto del local', después de las acciones, como texto y nunca como enlace", async () => {
    backend({ [VER]: [ve({ contacto: "Instagram @barberia o al fijo 341 555-0100" })] });
    abrir();
    const texto = await screen.findByText("Instagram @barberia o al fijo 341 555-0100");
    expect(texto.closest("a, button")).toBeNull();
    expect(screen.getByText("Contacto del local")).toBeInTheDocument();
    expect(boton("Cancelar").compareDocumentPosition(texto) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it.each([null, "", "   "])("sin contacto (%j) no muestra nada", async (contacto) => {
    backend({ [VER]: [ve({ en_plazo: false, contacto })] });
    abrir();
    await titulo("Ya no se puede cambiar online.");
    expect(screen.queryByText("Contacto del local")).not.toBeInTheDocument();
  });

  it("fuera de plazo muestra el contacto como texto y deja solo confirmar", async () => {
    backend({ [VER]: [ve({ en_plazo: false, contacto: "11 5555-0000" })] });
    abrir();
    await titulo("Ya no se puede cambiar online.");
    expect(screen.getByText("Para cambios, escribile al local.")).toBeInTheDocument();
    expect(screen.getByText("Contacto del local")).toBeInTheDocument();
    expect(screen.getByText("11 5555-0000").closest("a")).toBeNull();
    expect(boton("Confirmo")).toBeEnabled();
    expect(screen.queryByRole("button", { name: /Cambiar|Cancelar/ })).not.toBeInTheDocument();
  });
});

/** Toca dos veces y comprueba la espera: un solo pedido, todo deshabilitado y el foco fuera de la página. */
async function esperaBloqueada(b: ReturnType<typeof instalarBackend>, clave: string, enEspera: string, retenido: Retenida, otros: string[]) {
  await retenido.llego;
  const ocupado = await screen.findByRole("button", { name: enEspera });
  expect(ocupado).toBeDisabled();
  await userEvent.click(ocupado);
  for (const nombre of otros) expect(boton(nombre)).toBeDisabled();
  expect(document.activeElement).not.toBe(document.body);
  expect(b.cuantas(clave)).toBe(1);
}

describe("/<slug>/turno: confirmar", () => {
  it("mientras espera no se repite; después sella CONFIRMADO y lleva el foco al título", async () => {
    const pedido = retenida();
    const b = backend({ [CONFIRMAR]: pedido.manejar });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmo" }));
    await esperaBloqueada(b, CONFIRMAR, "Confirmando…", pedido, ["Cambiar", "Cancelar"]);
    await pedido.soltar(ve({ confirmado: true }));
    const t = await titulo("Genial. Te esperamos.");
    expect(screen.getByText("CONFIRMADO")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirmo" })).not.toBeInTheDocument();
    await waitFor(() => expect(t).toHaveFocus());
    expect(cuerpos(b, CONFIRMAR)).toEqual([{ token: TOKEN }]);
  });

  it.each([
    ["el servidor falla", () => errorDePrueba(500, "error_interno")],
    ["se cae la red", CAIDA],
  ] as const)("si %s relee el turno: si quedó anotado, lo da por hecho", async (_n, falla) => {
    backend({ [VER]: [ve(), ve({ confirmado: true })], [CONFIRMAR]: () => falla() });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmo" }));
    await titulo("Genial. Te esperamos.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("si al releer no figura, no afirma que no se hizo", async () => {
    backend({ [CONFIRMAR]: [errorDePrueba(500, "error_interno")] });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmo" }));
    expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Confirmo" })).not.toBeInTheDocument();
    await tocar("Ver cómo quedó");
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos confirmar si quedó anotado que venís. Probá de nuevo en unos instantes.");
    expect(boton("Confirmo")).toBeEnabled();
  });

  it("si tampoco se puede releer, lo dice y solo ofrece ver cómo quedó", async () => {
    let lecturas = 0;
    const relectura = retenida();
    const b = backend({
      [VER]: () => (++lecturas === 1 ? ve() : lecturas === 2 ? CAIDA() : relectura.manejar()),
      [CONFIRMAR]: CAIDA,
    });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmo" }));
    expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toHaveFocus();
    expect(screen.getByText("Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.")).toBeInTheDocument();
    for (const nombre of ["Confirmo", "Cambiar", "Cancelar"]) expect(screen.queryByRole("button", { name: nombre })).not.toBeInTheDocument();
    await tocar("Ver cómo quedó");
    await relectura.llego;
    const ocupado = boton("Revisando…");
    expect(ocupado).toBeDisabled();
    await userEvent.click(ocupado);
    expect(document.activeElement).not.toBe(document.body);
    await relectura.soltar(ve({ confirmado: true }));
    await titulo("Genial. Te esperamos.");
    expect(b.cuantas(CONFIRMAR)).toBe(1);
  });

  it("un pedido ya vencido responde turno_no_modificable: lo dice y saca las acciones", async () => {
    backend({ [VER]: [ve({ estado: "pending" })], [CONFIRMAR]: [errorDePrueba(409, "turno_no_modificable")] });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Este turno ya no se puede modificar: ya estaba cancelado o terminó.");
    for (const nombre of ["Confirmo", "Cambiar", "Cancelar"]) expect(screen.queryByRole("button", { name: nombre })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sacar otro turno" })).toHaveAttribute("href", `/${SLUG}`);
  });
});

describe("/<slug>/turno: cancelar", () => {
  it.each([
    ["Cancelar", "¿Cancelar tu turno?", "Volver", "Cerrar"],
    ["Cambiar", "Cambiar", "Cerrar", "Volver"],
  ] as const)("la hoja de %s se titula %s y se cierra solo con %s", async (cual, nombre, cierre, otro) => {
    backend({ [HORARIOS]: [huecos] });
    abrir();
    await screen.findByRole("article", { name: "Tu turno" });
    await abrirHoja(cual);
    expect(screen.getByRole("dialog", { name: nombre })).toBeInTheDocument();
    expect(hoja().getByRole("button", { name: cierre })).toBeEnabled();
    expect(hoja().queryByRole("button", { name: otro })).not.toBeInTheDocument();
  });

  it("pregunta en una hoja que se cierra con Volver, Escape o el velo y devuelve el foco", async () => {
    const b = backend({});
    abrir();
    for (const cerrar of [() => userEvent.click(hoja().getByRole("button", { name: "Volver" })), () => userEvent.keyboard("{Escape}"), () => userEvent.click(document.querySelector(".ui-velo")!)]) {
      await abrirHoja("Cancelar");
      const dialogo = screen.getByRole("dialog", { name: "¿Cancelar tu turno?" });
      expect(dialogo).toHaveTextContent("Miércoles 30 a las 15:00.");
      await cerrar();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(boton("Cancelar")).toHaveFocus();
    }
    expect(b.cuantas(CANCELAR)).toBe(0);
  });

  it("mientras espera no se cierra ni se repite; después muestra CANCELADO con el código de la respuesta", async () => {
    const pedido = retenida();
    const b = backend({ [CANCELAR]: pedido.manejar });
    abrir();
    await abrirHoja("Cancelar");
    await userEvent.click(hoja().getByRole("button", { name: "Sí, cancelar" }));
    await pedido.llego;
    expect(hoja().getByRole("button", { name: "Cancelando…" })).toBeDisabled();
    expect(hoja().getByRole("button", { name: "Volver" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(document.querySelector(".ui-velo")!);
    await userEvent.click(hoja().getByRole("button", { name: "Cancelando…" }));
    expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement);
    expect(b.cuantas(CANCELAR)).toBe(1);
    await pedido.soltar(CANCELADO);
    const t = await titulo("Cancelaste tu turno.");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("CANCELADO")).toBeInTheDocument();
    expect(screen.getByText("Tu turno · Z9X8")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sacar otro turno" })).toHaveAttribute("href", `/${SLUG}`);
    await waitFor(() => expect(t).toHaveFocus());
  });

  it("sin respuesta, si el turno sigue no afirma que no se canceló", async () => {
    backend({ [CANCELAR]: CAIDA });
    abrir();
    await abrirHoja("Cancelar");
    await userEvent.click(hoja().getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("heading", { name: "No sabemos si tu baja quedó guardada." })).toHaveFocus();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancelar" })).not.toBeInTheDocument();
    await tocar("Ver cómo quedó");
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos confirmar si se canceló. Por ahora sigue agendado. Esperá unos instantes antes de volver a intentar.");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  const MIS_TURNOS = `GET /negocios/${SLUG}/mis-turnos`;
  const REVOCADO = errorDePrueba(404, "enlace_no_disponible");
  const CANCELADO_EN_MIS_TURNOS: RespuestaFalsa = {
    cuerpo: {
      turnos: [],
      cancelados: [{ id: MOVIDO.id, codigo: "K7M4", servicio: "Corte de pelo", profesional: "Ana", inicio: turno().inicio, fin: turno().fin, desenlace: "cancelado", motivo: null }],
    },
  };

  /** Cancelar revoca el enlace: no saber si la baja quedó es esa pantalla, con su único botón. */
  async function sinSaberLaBaja() {
    expect(await screen.findByRole("heading", { name: "No sabemos si tu baja quedó guardada." })).toHaveFocus();
    expect(screen.getByText("Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.")).toBeInTheDocument();
    const botones = within(document.querySelector<HTMLElement>(".no-sabemos")!).getAllByRole("button");
    expect(botones.map((x) => x.textContent)).toEqual(["Ver cómo quedó"]);
    for (const nombre of ["Confirmo", "Cambiar", "Cancelar", "Sí, cancelar"]) expect(screen.queryByRole("button", { name: nombre })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Este enlace no funciona." })).not.toBeInTheDocument();
  }

  async function quedaEnMisTurnos() {
    await waitFor(() => expect(screen.getByTestId("ubicacion")).toHaveTextContent(`/${SLUG}/mis-turnos|`));
    expect(await screen.findByRole("list", { name: "No se hicieron" })).toHaveTextContent("Corte de pelo");
    expect(screen.queryByText("Este enlace no funciona.")).not.toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
  }

  async function cancelar() {
    abrir();
    await abrirHoja("Cancelar");
    await userEvent.click(hoja().getByRole("button", { name: "Sí, cancelar" }));
  }

  it("sin respuesta, si la baja revocó el enlace no afirma nada y muestra el estado real en Mis turnos", async () => {
    const b = backend({ [VER]: [ve(), REVOCADO], [CANCELAR]: [errorDePrueba(500, "error_interno")], [MIS_TURNOS]: [CANCELADO_EN_MIS_TURNOS] });
    await cancelar();
    await sinSaberLaBaja();
    await tocar("Ver cómo quedó");
    await quedaEnMisTurnos();
    expect(b.cuantas(CANCELAR)).toBe(1);
  });

  it("sin conexión, al volver la red con el enlace ya revocado lleva al estado real", async () => {
    let lecturas = 0;
    const b = backend({
      [VER]: () => {
        lecturas += 1;
        return lecturas === 1 ? ve() : lecturas < 4 ? CAIDA() : REVOCADO;
      },
      [CANCELAR]: CAIDA,
      [MIS_TURNOS]: [CANCELADO_EN_MIS_TURNOS],
    });
    await cancelar();
    await sinSaberLaBaja();
    await tocar("Ver cómo quedó");
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    expect(screen.getByRole("heading", { name: "No sabemos si tu baja quedó guardada." })).toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
    await tocar("Ver cómo quedó");
    await quedaEnMisTurnos();
    expect(b.cuantas(CANCELAR)).toBe(1);
  });

  it("si el plazo venció mientras miraba, pasa a fuera de plazo con el contacto de la respuesta", async () => {
    backend({ [CANCELAR]: [{ status: 409, cuerpo: { detail: { codigo: "fuera_de_plazo", mensaje: "x", horas_plazo: 2, contacto: "Instagram @barberia" } } }] });
    abrir();
    await abrirHoja("Cancelar");
    await userEvent.click(hoja().getByRole("button", { name: "Sí, cancelar" }));
    await titulo("Ya no se puede cambiar online.");
    expect(screen.getByText("Instagram @barberia")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("/<slug>/turno: cambiar de horario", () => {
  it("elige solo día y hora, no repite mientras guarda y avisa el horario nuevo", async () => {
    const pedido = retenida();
    const b = backend({ [VER]: [ve(), ve({ inicio: NUEVO, fin: NUEVO })], [HORARIOS]: [huecos], [MOVER]: pedido.manejar });
    abrir();
    await abrirHoja("Cambiar");
    // La hoja se llama como el botón que la abrió y tiene un solo botón de cierre.
    expect(screen.getByRole("dialog", { name: "Cambiar" })).toBeInTheDocument();
    expect(hoja().queryByRole("button", { name: "Volver" })).not.toBeInTheDocument();
    expect(hoja().getByRole("button", { name: "Guardar cambio" })).toBeDisabled();
    await userEvent.click(hoja().getByRole("button", { name: "Cerrar" }));
    await elegirHorario();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    await pedido.llego;
    expect(hoja().getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(hoja().getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(document.querySelector(".ui-velo")!);
    await userEvent.click(hoja().getByRole("button", { name: "Guardando…" }));
    expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement);
    expect(b.cuantas(MOVER)).toBe(1);
    await pedido.soltar({ cuerpo: MOVIDO });
    expect(await screen.findByText(/Listo: tu turno ahora es el jueves,? 31 de diciembre, 10:00 hs\./)).toHaveAttribute("role", "status");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(cuerpos(b, MOVER)).toEqual([{ token: TOKEN, inicio: NUEVO }]);
    expect(cuerpos(b, HORARIOS).at(-1)).toMatchObject({ token: TOKEN, desde: "2026-12-30" });
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "¿Venís?" })).toHaveFocus());
  });

  it("si el negocio tiene que aprobarlo, dice que sigue el horario original", async () => {
    backend({
      [VER]: [ve(), ve({ inicio_propuesto: NUEVO })],
      [HORARIOS]: [huecos],
      [MOVER]: [{ cuerpo: { ...MOVIDO, resultado: "pendiente_de_aprobacion", inicio: turno().inicio, fin: turno().fin, inicio_propuesto: NUEVO } }],
    });
    abrir();
    await elegirHorario();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByText(/Pedimos mover tu turno al .*Tu turno sigue en su horario original/)).toHaveAttribute("role", "status");
  });

  it("si el horario se ocupó ofrece las alternativas y elegir una lo mueve", async () => {
    const otra = "2026-12-31T11:00:00-03:00";
    const ocupado = { status: 409, cuerpo: { detail: { codigo: "horario_ocupado", mensaje: "x", alternativas: [{ inicio: otra, fin: otra, profesional_id: "p", profesional: "Ana" }] } } };
    const b = backend({ [VER]: [ve()], [HORARIOS]: [huecos], [MOVER]: [ocupado, { cuerpo: { ...MOVIDO, inicio: otra, fin: otra } }] });
    abrir();
    await elegirHorario();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    expect(await hoja().findByRole("alert")).toHaveTextContent("Uy, ese horario se acaba de ocupar. Probá con estos:");
    await userEvent.click(hoja().getByRole("button", { name: /jueves,? 31 de diciembre, 11:00 hs/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(cuerpos(b, MOVER)[1]).toEqual({ token: TOKEN, inicio: otra });
  });

  it.each([
    ["quedó en el horario pedido", ve({ inicio: NUEVO, fin: NUEVO }), "status", /Listo: tu turno ahora es el/],
    ["sigue en el de antes", ve(), "alert", /No pudimos confirmar si se cambió\. Por ahora sigue el miércoles,? 30 de diciembre, 15:00 hs\./],
  ] as const)("sin respuesta, si al releer %s lo dice así", async (_n, relectura, rol, texto) => {
    backend({ [VER]: [ve(), relectura], [HORARIOS]: [huecos], [MOVER]: CAIDA });
    abrir();
    await elegirHorario();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    if (rol === "alert") {
      await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." });
      await tocar("Ver cómo quedó");
    }
    expect(await screen.findByText(texto)).toHaveAttribute("role", rol);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["demasiados_cambios", "Llegaste al máximo de cambios de horario permitidos. Para cambiar este turno, comunicate con el negocio."],
    ["cambio_ya_pendiente", "Este turno ya tiene un cambio de horario esperando la respuesta del negocio."],
  ])("%s al guardar: lo dice, saca Cambiar y deja Cancelar", async (codigo, mensaje) => {
    backend({ [HORARIOS]: [huecos], [MOVER]: [errorDePrueba(409, codigo)] });
    abrir();
    await elegirHorario();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByRole("button", { name: "Cambiar" })).not.toBeInTheDocument();
    expect(boton("Cancelar")).toBeEnabled();
  });

  it("un rechazo del horario queda en la hoja para elegir otro", async () => {
    backend({ [HORARIOS]: [huecos], [MOVER]: [errorDePrueba(422, "horario_pasado")] });
    abrir();
    await elegirHorario();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    expect(await hoja().findByRole("alert")).toHaveTextContent("Ese horario ya no se puede reservar. Elegí otro.");
    expect(hoja().getByRole("button", { name: "Guardar cambio" })).toBeDisabled();
  });

  it("si al pedir los horarios el enlace ya no sirve, cierra la hoja y lo dice", async () => {
    backend({ [HORARIOS]: [errorDePrueba(404, "enlace_no_disponible")] });
    abrir();
    await abrirHoja("Cambiar");
    await titulo("Este enlace no funciona.");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("medidas y contraste con la raíz de 17 px", () => {
  const hojaDeEstilos = document.createElement("style");
  beforeAll(() => {
    escribirHoja(hojaDeEstilos, ["compartido/ui/componentes.css", "estilos.css", "paginas/negocio/reserva/reserva.css", "paginas/negocio/enlace/enlace.css"]
      .map((r) => readFileSync(join(import.meta.dirname, "..", r), "utf8"))
      .join("\n"));
    document.head.append(hojaDeEstilos);
  });
  afterAll(() => hojaDeEstilos.remove());

  it.each([
    ["ui-boton ui-boton-primario", "48px", "16px"],
    ["ui-boton ui-boton-contorno", "48px", "16px"],
    ["ui-boton ui-boton-cliente", "64px", "19px"],
  ])("`%s` mide %s de alto con letra de %s", (clase, alto, letra) => {
    const b = document.body.appendChild(document.createElement("button"));
    b.className = clase;
    expect([getComputedStyle(b).minHeight, getComputedStyle(b).fontSize]).toEqual([alto, letra]);
    b.remove();
  });

  it("el botón principal del enlace mide 64 px", () => {
    const pagina = document.body.appendChild(document.createElement("div"));
    pagina.className = "pagina-reserva pagina-enlace";
    const b = pagina.appendChild(document.createElement("button"));
    b.className = "reserva-principal";
    expect([getComputedStyle(b).minHeight, getComputedStyle(b).fontSize]).toEqual(["64px", "19px"]);
    pagina.remove();
  });
});

describe("/<slug>/turno: otros rechazos", () => {
  it.each([
    ["demasiados_intentos", errorDePrueba(429, "demasiados_intentos", { "Retry-After": "120" }), "Probaste muchas veces. Probá de nuevo en 2 minutos."],
    ["un rechazo no previsto", errorDePrueba(422, "otra_cosa"), "No pudimos completar la operación. Probá de nuevo en unos instantes."],
  ])("al confirmar, %s se explica", async (_n, respuesta, mensaje) => {
    backend({ [CONFIRMAR]: [respuesta] });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmo" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(boton("Confirmo")).toBeEnabled();
  });

  it("al cancelar, un enlace que dejó de servir lo dice", async () => {
    backend({ [CANCELAR]: [errorDePrueba(404, "enlace_no_disponible")] });
    abrir();
    await abrirHoja("Cancelar");
    await userEvent.click(hoja().getByRole("button", { name: "Sí, cancelar" }));
    await titulo("Este enlace no funciona.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["horario_sin_cambios", errorDePrueba(422, "horario_sin_cambios"), "Elegiste el mismo horario que ya tenés. Elegí otro."],
    ["horario_ocupado sin alternativas", errorDePrueba(409, "horario_ocupado"), "Ese horario se acaba de ocupar. Elegí otro."],
  ])("al guardar, %s queda en la hoja", async (_n, respuesta, mensaje) => {
    backend({ [HORARIOS]: [huecos], [MOVER]: [respuesta] });
    abrir();
    await elegirHorario();
    expect(hoja().getByText(/Nuevo horario: jueves,? 31 de diciembre, 10:00 hs\./)).toBeInTheDocument();
    expect(hoja().getByText("Si el negocio tiene que aprobar el cambio, tu turno sigue en su horario original hasta que responda.")).toBeInTheDocument();
    await userEvent.click(hoja().getByRole("button", { name: "Guardar cambio" }));
    expect(await hoja().findByRole("alert")).toHaveTextContent(mensaje);
  });
});

describe("cuando cambió quién atiende", () => {
  it("debajo del talón dice quién atendía antes y quién ahora", async () => {
    backend({ [VER]: [{ cuerpo: { ...turno({ profesional: "Pedro" }), atendia_antes: "Juanita" } }] });
    abrir();
    const franja = await screen.findByText("Juanita ya no atiende. Ahora es con Pedro.");
    expect(franja.parentElement).toHaveTextContent("Cambió quién te atiende.");
  });

  it("sin resolver: 'Cambiar' dice que escriba al local y no pide horarios", async () => {
    const servidor = backend({ [VER]: [{ cuerpo: { ...turno(), profesional_atiende: false } }] });
    const u = userEvent.setup();
    abrir();
    await u.click(await screen.findByRole("button", { name: "Cambiar" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Ana ya no atiende. Para cambiarlo, escribile al local.");
    expect(servidor.cuantas(HORARIOS)).toBe(0);
  });
});
