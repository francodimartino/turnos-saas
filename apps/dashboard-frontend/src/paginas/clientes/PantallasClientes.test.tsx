import { readFileSync } from "node:fs";
import { join } from "node:path";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarPantalla } from "../../test/montar";
import { instalarClientes, VISITAS_DE_FICHA, VISITAS_DE_FILA } from "./datosDePrueba";
import { PaginaClientes } from "./PaginaClientes";

afterEach(() => vi.unstubAllGlobals());

type Usuario = ReturnType<typeof userEvent.setup>;

const ANA = {
  ...VISITAS_DE_FILA,
  id: "c-1",
  channel: null,
  phone: "+5491155551234",
  email: "ana@ejemplo.com",
  canales: [],
  name: "Ana Pérez",
  deleted_at: null,
  created_at: "2026-01-01T10:00:00Z",
  sin_cliente_identificable: false,
};
const BETO = { ...ANA, id: "c-2", name: "Beto Gómez", phone: "+5491166660000", email: null };
const FICHA_ANA = { ...VISITAS_DE_FICHA, ...ANA, extra_data: {} };
const FICHA_BETO = { ...VISITAS_DE_FICHA, ...BETO, extra_data: {} };
const SERVICIO = { id: "s-1", name: "Corte de pelo", is_active: true };
const PACK = {
  id: "p-1",
  end_customer_id: "c-1",
  service_id: "s-1",
  total_sessions: 10,
  used_sessions: 3,
  origin: "manual_grant",
  payment_status: "not_required",
  expires_at: null as string | null,
  created_at: "2026-01-01T10:00:00Z",
};

const LISTA = (...clientes: unknown[]): RespuestaFalsa => ({ cuerpo: { clientes, limite: 50, offset: 0 } });
const PACKS = (...packs: unknown[]): RespuestaFalsa => ({ cuerpo: { packs, limite: 200, offset: 0 } });
const FALLO: RespuestaFalsa = { status: 500, cuerpo: { detail: { codigo: "error_interno", mensaje: "TEXTO-DEL-SERVIDOR" } } };

const RUTAS = {
  "GET /clientes": [LISTA(ANA, BETO)],
  "GET /clientes/c-1": [{ cuerpo: FICHA_ANA }],
  "GET /clientes/c-2": [{ cuerpo: FICHA_BETO }],
  "GET /servicios": [{ cuerpo: [SERVICIO] }],
};

/** Una respuesta que no llega hasta que el test la suelta. */
function retenida(respuesta: RespuestaFalsa) {
  let soltar: () => void = () => undefined;
  const compuerta = new Promise<void>((res) => {
    soltar = res;
  });
  return { manejador: async () => compuerta.then(() => respuesta), soltar: () => soltar() };
}

async function abrirFicha(u: Usuario, nombre = "Ana Pérez") {
  await u.click(await screen.findByRole("button", { name: `Ver ${nombre}` }));
  return screen.findByRole("region", { name: "Detalle del cliente" });
}

const boton = (nombre: string) => screen.findByRole("button", { name: nombre });

function montar(rutas: Parameters<typeof instalarClientes>[0] = {}, ruta = "/") {
  const backend = instalarClientes({ ...RUTAS, ...rutas });
  const u = userEvent.setup();
  montarPantalla(<PaginaClientes />, ruta);
  return { backend, u };
}

describe("lista", () => {
  it("mientras carga avisa que está ocupada y dibuja los bloques recién pasados 300 ms", async () => {
    const { manejador, soltar } = retenida(LISTA(ANA));
    montar({ "GET /clientes": manejador });
    const espera = screen.getByText("Cargando los clientes…").parentElement as HTMLElement;
    expect(espera).toHaveAttribute("aria-busy", "true");
    expect(espera.querySelectorAll(".clientes-bloque")).toHaveLength(0);
    await waitFor(() => expect(espera.querySelectorAll(".clientes-bloque")).toHaveLength(3));
    soltar();
    expect(await boton("Ver Ana Pérez")).toBeInTheDocument();
    expect(screen.queryByText("Cargando los clientes…")).not.toBeInTheDocument();
  });

  it("vacía: lo dice y ofrece un solo «Nuevo cliente»", async () => {
    montar({ "GET /clientes": [LISTA()] });
    expect(await screen.findByText("Todavía no hay clientes.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Nuevo cliente" })).toHaveLength(1);
  });

  it("vacía y sin permiso de edición no ofrece el alta", async () => {
    montar({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })],
      "GET /clientes": [LISTA()],
    });
    expect(await screen.findByText("Todavía no hay clientes.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nuevo cliente" })).not.toBeInTheDocument();
  });

  it("sin resultados nombra lo buscado y ofrece crear el cliente", async () => {
    const { u } = montar({ "GET /clientes": (_c, url) => (url.includes("busqueda=") ? LISTA() : LISTA(ANA)) });
    await u.type(await screen.findByRole("searchbox", { name: "Buscar por nombre o teléfono" }), "Zoe");
    expect(await screen.findByText("No encontramos a «Zoe».")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Crear cliente" }));
    expect(screen.getByRole("dialog", { name: "Nuevo cliente" })).toBeInTheDocument();
  });

  it("busca sola al dejar de escribir, una sola vez", async () => {
    const { backend, u } = montar();
    await boton("Ver Ana Pérez");
    await u.type(screen.getByRole("searchbox"), "Beto");
    await waitFor(() => expect(backend.cuantas("GET /clientes")).toBe(2));
    expect(backend.llamadas.filter((l) => l.url.includes("busqueda="))).toHaveLength(1);
    expect(backend.llamadas.at(-1)?.url).toContain("busqueda=Beto");
  });

  it("si falla lo explica sin texto interno y deja reintentar", async () => {
    const { u } = montar({ "GET /clientes": [FALLO, LISTA(ANA)] });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No pudimos cargar los clientes. Tus turnos siguen guardados.",
    );
    expect(screen.getByText("Algo se trabó.")).toBeInTheDocument();
    expect(screen.queryByText(/TEXTO-DEL-SERVIDOR/)).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await boton("Ver Ana Pérez")).toBeInTheDocument();
  });

  it("cada fila lleva un solo dato de visitas", async () => {
    montar({
      "GET /clientes": [
        LISTA(
          { ...ANA, proximo_turno: "2030-05-02T10:00:00-03:00", ultima_visita: "2025-03-01" },
          { ...BETO, ultima_visita: "2025-03-09" },
        ),
      ],
    });
    expect(await boton("Ver Ana Pérez")).toHaveAccessibleDescription(/· viene el jue 2 may 2030$/);
    expect(await boton("Ver Beto Gómez")).toHaveAccessibleDescription("+54 9 11 6666-0000 · vino el 9 mar 2025");
  });
});

describe("ficha", () => {
  it("al abrirse toma el foco su nombre y al volver lo recupera la fila", async () => {
    const { u } = montar();
    const ficha = await abrirFicha(u);
    expect(await within(ficha).findByRole("heading", { name: "Ana Pérez" })).toHaveFocus();
    await u.click(within(ficha).getByRole("button", { name: "‹ Clientes" }));
    expect(screen.queryByRole("region", { name: "Detalle del cliente" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver Ana Pérez" })).toHaveFocus();
  });

  it("con menos de tres visitas no inventa un ritmo", async () => {
    const { u } = montar();
    const cifras = within(await abrirFicha(u));
    const lista = await cifras.findByRole("list", { name: "Visitas" });
    expect(lista).toHaveTextContent("0visitas—viene cadaTodavía no hay un ritmo—última vez");
    expect(cifras.queryByRole("region", { name: "Próximo turno" })).not.toBeInTheDocument();
    expect(cifras.queryByText(/Notas/)).not.toBeInTheDocument();
  });

  it("muestra las tres cifras y el próximo turno", async () => {
    const ficha = {
      ...FICHA_ANA,
      visitas: 7,
      intervalo_dias: 21,
      ultima_visita: "2025-12-09",
      proximo_turno: "2030-05-02T17:00:00-03:00",
    };
    const { u } = montar({ "GET /clientes/c-1": [{ cuerpo: ficha }] });
    const dentro = within(await abrirFicha(u));
    expect(await dentro.findByRole("list", { name: "Visitas" })).toHaveTextContent(
      "7visitas3 sem.viene cada9 dic 2025última vez",
    );
    expect(dentro.getByRole("region", { name: "Próximo turno" })).toHaveTextContent("Jue 2 may 2030 · 17:00");
  });

  it("mientras carga avisa que está ocupada", async () => {
    const { manejador, soltar } = retenida({ cuerpo: FICHA_ANA });
    const { u } = montar({ "GET /clientes/c-1": manejador });
    const ficha = await abrirFicha(u);
    expect(within(ficha).getByText("Cargando la ficha…").parentElement).toHaveAttribute("aria-busy", "true");
    soltar();
    expect(await within(ficha).findByRole("heading", { name: "Ana Pérez" })).toBeInTheDocument();
  });

  it.each([
    [500, "No pudimos cargar la ficha. Tus turnos siguen guardados."],
    [403, "Esta parte la maneja quien administra el negocio."],
    [404, "Acá no hay nada."],
  ])("un %i al cargarla se explica y se puede reintentar", async (status, texto) => {
    const { u } = montar({ "GET /clientes/c-1": [{ ...FALLO, status }, { cuerpo: FICHA_ANA }] });
    const ficha = await abrirFicha(u);
    expect(await within(ficha).findByRole("alert")).toHaveTextContent(texto);
    await u.click(within(ficha).getByRole("button", { name: "Reintentar" }));
    expect(await within(ficha).findByRole("heading", { name: "Ana Pérez" })).toBeInTheDocument();
  });
});

describe("packs en la ficha", () => {
  it("piden solo los de esa persona; vacío lo dice", async () => {
    const { backend, u } = montar();
    const ficha = await abrirFicha(u);
    expect(await within(ficha).findByText("Todavía no hay packs.")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "GET /packs")?.url).toContain("end_customer_id=c-1");
  });

  it("cada talón dice lo usado y el vencimiento; agotados y vencidos van al final", async () => {
    const { u } = montar({
      "GET /packs": [
        PACKS(
          { ...PACK, id: "agotado", total_sessions: 2, used_sessions: 2 },
          { ...PACK, id: "vencido", expires_at: "2025-02-01T12:00:00-03:00" },
          { ...PACK, id: "grande", total_sessions: 30, origin: "purchase", expires_at: "2030-06-30T12:00:00-03:00" },
          PACK,
        ),
      ],
    });
    const packs = within(await abrirFicha(u));
    const talones = within(await packs.findByRole("region", { name: "Packs" })).getAllByRole("listitem");
    expect(talones[0]).toHaveTextContent("3 de 30 usadasCompra · vence el 30 jun 2030");
    expect(talones[1]).toHaveTextContent("Corte de pelo3 de 10 usadasAsignado por el local · sin vencimiento");
    expect(talones[2]).toHaveTextContent("Agotado");
    expect(talones[3]).toHaveTextContent("Venció el 1 feb 2025");
    expect(within(talones[0] as HTMLElement).getByRole("progressbar")).toHaveAttribute("value", "3");
    expect(talones[1]?.querySelectorAll('[data-usada="true"]')).toHaveLength(3);
    expect(talones[1]?.querySelectorAll("[data-usada]")).toHaveLength(10);
    expect(talones[2]).toHaveClass("clientes-talon-terminado");
  });

  it("si fallan se explica y se puede reintentar, sin perder la ficha", async () => {
    const { u } = montar({ "GET /packs": [FALLO, PACKS(PACK)] });
    const ficha = await abrirFicha(u);
    expect(await within(ficha).findByRole("alert")).toHaveTextContent("No pudimos cargar los packs.");
    expect(within(ficha).queryByRole("button", { name: "Asignar pack" })).not.toBeInTheDocument();
    await u.click(within(ficha).getByRole("button", { name: "Reintentar" }));
    expect(await within(ficha).findByText("3 de 10 usadas")).toBeInTheDocument();
  });

  it("mientras cargan avisa que está ocupado", async () => {
    const { manejador, soltar } = retenida(PACKS());
    const { u } = montar({ "GET /packs": manejador });
    const ficha = await abrirFicha(u);
    expect((await within(ficha).findByText("Cargando los packs…")).parentElement).toHaveAttribute("aria-busy", "true");
    soltar();
    expect(await within(ficha).findByText("Todavía no hay packs.")).toBeInTheDocument();
  });

  it("asignar exige approve_bookings", async () => {
    const { u } = montar({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings", "manage_customers"] })],
    });
    const ficha = await abrirFicha(u);
    await within(ficha).findByText("Todavía no hay packs.");
    expect(within(ficha).queryByRole("button", { name: "Asignar pack" })).not.toBeInTheDocument();
  });

  it("valida, avisa que guarda, conserva lo escrito si falla y confirma al asignar", async () => {
    let intentos = 0;
    const primero = retenida(FALLO);
    const { backend, u } = montar({
      "POST /packs": () => (intentos++ === 0 ? primero.manejador() : { status: 201, cuerpo: PACK }),
      "GET /packs": [PACKS(), PACKS(PACK)],
    });
    await abrirFicha(u);
    await u.click(await boton("Asignar pack"));
    const hoja = screen.getByRole("dialog", { name: "Asignar pack" });
    const enviar = within(hoja).getByRole("button", { name: "Asignar pack" });
    expect(within(hoja).getByLabelText("Cliente")).toHaveValue("Ana Pérez");
    expect(within(hoja).getByLabelText("Cliente")).toHaveAttribute("readonly");

    await u.click(enviar);
    expect(within(hoja).getByLabelText("Servicio")).toHaveAccessibleDescription("Elegí un servicio.");
    expect(within(hoja).getByLabelText("Cantidad de sesiones")).toHaveAccessibleDescription("Poné cuántas sesiones.");
    expect(enviar).toHaveFocus();
    expect(backend.cuantas("POST /packs")).toBe(0);

    await u.selectOptions(within(hoja).getByLabelText("Servicio"), "s-1");
    await u.type(within(hoja).getByLabelText("Cantidad de sesiones"), "10");
    await u.click(enviar);
    expect(within(hoja).getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(within(hoja).getByRole("button", { name: "Volver" })).toBeDisabled();
    await u.keyboard("{Escape}");
    expect(hoja).toBeInTheDocument();
    primero.soltar();
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
    expect(within(hoja).getByLabelText("Cantidad de sesiones")).toHaveValue(10);
    expect(hoja).toContainElement(document.activeElement as HTMLElement);

    await u.click(within(hoja).getByRole("button", { name: "Asignar pack" }));
    expect(await screen.findByText("Pack asignado.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const posts = backend.llamadas.filter((l) => l.clave === "POST /packs");
    expect(posts[1]?.cuerpo).toEqual({ end_customer_id: "c-1", service_id: "s-1", total_sessions: 10 });
    // Tras una falla incierta se reintenta con la misma clave: no se asigna dos veces.
    expect(posts[1]?.claveIdempotencia).toBe(posts[0]?.claveIdempotencia);
  });

  it("el error y la confirmación no pasan a otra hoja ni a otra ficha", async () => {
    const { u } = montar({ "POST /packs": [FALLO, { status: 201, cuerpo: PACK }] });
    await abrirFicha(u);
    async function completar() {
      await u.click(await boton("Asignar pack"));
      const hoja = screen.getByRole("dialog");
      expect(within(hoja).queryByRole("alert")).not.toBeInTheDocument();
      await u.selectOptions(within(hoja).getByLabelText("Servicio"), "s-1");
      await u.type(within(hoja).getByLabelText("Cantidad de sesiones"), "5");
      await u.click(within(hoja).getByRole("button", { name: "Asignar pack" }));
      return hoja;
    }
    const hoja = await completar();
    await within(hoja).findByRole("alert");
    await u.click(within(hoja).getByRole("button", { name: "Volver" }));
    await completar();
    expect(await screen.findByText("Pack asignado.")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Ver Beto Gómez" }));
    await screen.findByRole("heading", { name: "Beto Gómez" });
    expect(screen.queryByText("Pack asignado.")).not.toBeInTheDocument();
  });
});

describe("guardar un cliente", () => {
  it.each([
    ["alta", "Nuevo cliente", "POST /clientes"],
    ["edición", "Editar", "PATCH /clientes/c-1"],
  ])("%s: avisa que guarda y, si falla, no borra lo escrito", async (_caso, abrir, ruta) => {
    const envio = retenida(FALLO);
    const { u } = montar({ [ruta]: envio.manejador });
    if (abrir === "Editar") await abrirFicha(u);
    await u.click(await boton(abrir));
    const hoja = screen.getByRole("dialog");
    await u.clear(within(hoja).getByLabelText("Teléfono"));
    await u.type(within(hoja).getByLabelText("Teléfono"), "1122223333");
    await u.clear(within(hoja).getByLabelText("Nombre"));
    await u.type(within(hoja).getByLabelText("Nombre"), "Zoe");
    await u.click(within(hoja).getByRole("button", { name: "Guardar" }));
    expect(within(hoja).getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(within(hoja).getByRole("button", { name: "Cancelar" })).toBeDisabled();
    await u.keyboard("{Escape}");
    expect(hoja).toBeInTheDocument();
    envio.soltar();
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
    expect(within(hoja).getByLabelText("Nombre")).toHaveValue("Zoe");
    // Al reabrir no queda nada de ese intento.
    await u.keyboard("{Escape}");
    await u.click(await boton(abrir));
    expect(within(screen.getByRole("dialog")).queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("unir fichas", () => {
  async function llegarAElegir(u: Usuario) {
    await abrirFicha(u);
    await u.click(await boton("Unir con otra ficha"));
    const hoja = screen.getByRole("dialog", { name: "¿Con cuál la unís?" });
    await u.type(within(hoja).getByLabelText(/Buscar la otra ficha/), "Beto");
    await u.click(within(hoja).getByRole("button", { name: "Buscar ficha" }));
    await u.click(await within(hoja).findByRole("button", { name: "Elegir a Beto Gómez" }));
    return screen.getByRole("dialog", { name: "¿Cuál ficha queda?" });
  }

  const UNIDAS = (cliente: unknown) => ({
    cuerpo: { cliente, absorbida_id: "x", turnos: 1, packs: 0, canales: 0, avisos: 0, registros_envio: 0 },
  });

  it("compara visitas y packs, con la ficha abierta preseleccionada", async () => {
    const { u } = montar({
      "GET /clientes/c-1": [{ cuerpo: { ...FICHA_ANA, visitas: 7 } }],
      "GET /clientes/c-2": [{ cuerpo: { ...FICHA_BETO, visitas: 1 } }],
      "GET /packs": (_c, url) => (url.includes("c-1") ? PACKS(PACK) : PACKS()),
    });
    const hoja = await llegarAElegir(u);
    expect(hoja).toContainElement(document.activeElement as HTMLElement);
    await waitFor(() => expect(within(hoja).getByRole("radio", { name: /Ana/ })).toHaveAccessibleName(/7 visitas · 1 pack$/));
    expect(within(hoja).getByRole("radio", { name: /Beto/ })).toHaveAccessibleName(/1 visita · 0 packs$/);
    expect(within(hoja).getByRole("radio", { name: /Ana/ })).toBeChecked();
  });

  it("si no se pueden leer las visitas o los packs lo dice", async () => {
    const { u } = montar({ "GET /clientes/c-2": [FALLO] });
    const hoja = await llegarAElegir(u);
    expect(await within(hoja).findByText("No pudimos cargar todas las visitas y los packs.")).toBeInTheDocument();
  });

  it("se puede dejar la otra: se une hacia ella y se abre su ficha", async () => {
    const { backend, u } = montar({ "POST /clientes/c-2/unir": [UNIDAS(FICHA_BETO)] });
    const hoja = await llegarAElegir(u);
    await u.click(within(hoja).getByRole("radio", { name: /Beto/ }));
    expect(hoja).toHaveTextContent(/pasan a «Beto Gómez»/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(await screen.findByRole("heading", { name: "Beto Gómez" })).toHaveFocus();
    expect(screen.getByText(/Las fichas se unieron/)).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "POST /clientes/c-2/unir")?.cuerpo).toEqual({ absorber_id: "c-1" });
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(0);
    // El aviso es de esa ficha: no aparece en otra.
    await u.click(screen.getByRole("button", { name: "Ver Ana Pérez" }));
    await screen.findByRole("heading", { name: "Ana Pérez" });
    expect(screen.queryByText(/Las fichas se unieron/)).not.toBeInTheDocument();
  });

  it("con la unión en curso avisa y no deja salir; el error no queda para la próxima", async () => {
    const envio = retenida({ status: 409, cuerpo: { detail: { codigo: "canal_en_conflicto", mensaje: "x" } } });
    const { u } = montar({ "POST /clientes/c-1/unir": envio.manejador });
    const hoja = await llegarAElegir(u);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(within(hoja).getByRole("button", { name: "Uniendo…" })).toBeDisabled();
    await u.keyboard("{Escape}");
    expect(hoja).toBeInTheDocument();
    envio.soltar();
    expect(await within(hoja).findByRole("alert")).toHaveTextContent(/mismo canal/);
    await u.keyboard("{Escape}");
    await u.click(screen.getByRole("button", { name: "Unir con otra ficha" }));
    expect(within(screen.getByRole("dialog")).queryByRole("alert")).not.toBeInTheDocument();
    expect(within(screen.getByRole("dialog")).getByLabelText(/Buscar la otra ficha/)).toHaveValue("");
  });
});

describe("hojas", () => {
  const HOJAS: [string, boolean, string][] = [
    ["Nuevo cliente", false, "Cancelar"],
    ["Editar", true, "Cancelar"],
    ["Asignar pack", true, "Volver"],
    ["Unir con otra ficha", true, "Volver"],
    ["Anonimizar ficha", true, "Volver"],
  ];

  it.each(HOJAS)("«%s»: el foco queda adentro y al cerrar vuelve a lo que la abrió", async (abrir, conFicha, cerrar) => {
    const { u } = montar();
    if (conFicha) await abrirFicha(u);
    const disparador = await boton(abrir);

    async function abrirHoja() {
      await u.click(disparador);
      const hoja = screen.getByRole("dialog");
      expect(hoja).toHaveAttribute("aria-modal", "true");
      expect(hoja).toContainElement(document.activeElement as HTMLElement);
      return hoja;
    }
    function quedoCerrada() {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(disparador).toHaveFocus();
    }

    const hoja = await abrirHoja();
    for (let i = 0; i < 12; i++) {
      await u.tab();
      expect(hoja).toContainElement(document.activeElement as HTMLElement);
    }
    await u.tab({ shift: true });
    expect(hoja).toContainElement(document.activeElement as HTMLElement);
    await u.keyboard("{Escape}");
    quedoCerrada();

    await u.click(within(await abrirHoja()).getByRole("button", { name: cerrar }));
    quedoCerrada();

    await u.click((await abrirHoja()).parentElement as HTMLElement);
    quedoCerrada();
  });

  it("el diálogo que confirma la identidad queda por encima: recibe el foco y su Escape no cierra la hoja", async () => {
    const { u } = montar({
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2", factor_mfa_id: "f-1" })],
      "POST /clientes/c-1/anonimizar": [
        { status: 403, cuerpo: { detail: { codigo: "reautenticacion_requerida", mensaje: "x" } } },
      ],
    });
    await abrirFicha(u);
    await u.click(await boton("Anonimizar ficha"));
    const hoja = screen.getByRole("dialog", { name: "¿Anonimizar a Ana Pérez?" });
    await u.type(within(hoja).getByLabelText(/para confirmar/), "ANONIMIZAR");
    await u.click(within(hoja).getByRole("button", { name: "Anonimizar ficha" }));
    const codigo = await screen.findByLabelText("Código de 6 dígitos");
    expect(codigo).toHaveFocus();
    await u.keyboard("{Escape}");
    expect(screen.queryByLabelText("Código de 6 dígitos")).not.toBeInTheDocument();
    expect(hoja).toBeInTheDocument();
    await waitFor(() => expect(hoja).toContainElement(document.activeElement as HTMLElement));
  });
});

describe("áreas táctiles", () => {
  const css = readFileSync(join(import.meta.dirname, "clientes.css"), "utf8");
  // Las comas de adentro de `:is()` no separan selectores.
  const reglaDe = (selector: string) =>
    [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)]
      .filter(([, selectores = ""]) => selectores.split(/,(?![^(]*\))/).some((s) => s.trim().endsWith(selector)))
      .map(([, , cuerpo]) => cuerpo)
      .join("");

  it.each([
    ".clientes-primario",
    ".clientes-contorno",
    ".clientes-enlace",
    ".clientes-volver",
    ".clientes-buscador",
    ".clientes-fila",
    ".clientes-opcion",
    ".campo :is(input, select)",
  ])("%s mide al menos 44 px de alto", (selector) => {
    expect(reglaDe(selector)).toMatch(/min-height: (var\(--ui-alto(-boton)?\)|3rem|4rem)/);
  });
});
