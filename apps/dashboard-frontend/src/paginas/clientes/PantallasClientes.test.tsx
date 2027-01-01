import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { sesionDe, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion, montarPantalla } from "../../test/montar";
import { instalarClientes, VISITAS_DE_FICHA, VISITAS_DE_FILA, ANTICIPO, elegirFicha } from "./datosDePrueba";
import { PaginaClientes } from "./PaginaClientes";
import { mirarComoQuedo } from "../../test/sinSaber";
import { calculado, escribirHoja, pixeles } from "../../test/estilos";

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
  "GET /clientes/c-1/unir": [ANTICIPO("ana@ejemplo.test")],
  "GET /clientes/c-2/unir": [ANTICIPO("beto@ejemplo.test")],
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
  // Con una sesión propia se prueban permisos: la pantalla se monta cuando ya se sabe quién es.
  (rutas["GET /auth/sesion"] ? montarConSesion : montarPantalla)(<PaginaClientes />, ruta);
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
    expect(await screen.findAllByRole("button", { name: "Nuevo cliente" })).toHaveLength(1);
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
    await u.click(await screen.findByRole("button", { name: "Crear cliente" }));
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
    const talones = await within(await packs.findByRole("region", { name: "Packs" })).findAllByRole("listitem");
    expect(talones[0]).toHaveTextContent("3 de 30 usadasCompra · vence el 30 jun 2030");
    expect(talones[1]).toHaveTextContent("Corte de pelo3 de 10 usadasAsignado por el local · sin vencimiento");
    expect(talones[2]).toHaveTextContent("Agotado");
    expect(talones[3]).toHaveTextContent("Venció el 1 feb 2025");
    expect(within(talones[0] as HTMLElement).getByRole("progressbar")).toHaveAttribute("value", "3");
    expect(talones[1]?.querySelectorAll('[data-usada="true"]')).toHaveLength(3);
    expect(talones[1]?.querySelectorAll("[data-usada]")).toHaveLength(10);
    expect(talones[2]?.querySelector("article")).toHaveClass("ui-talon", "clientes-pack-terminado");
    expect(talones[1]?.querySelector("article")).not.toHaveClass("clientes-pack-terminado");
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

  it("valida, avisa que guarda, si no se sabe cómo salió deja mirar y confirma al asignar", async () => {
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
    expect(within(hoja).getByLabelText("Servicio")).toHaveFocus();
    expect(backend.cuantas("POST /packs")).toBe(0);

    await u.selectOptions(within(hoja).getByLabelText("Servicio"), "s-1");
    await u.type(within(hoja).getByLabelText("Cantidad de sesiones"), "10");
    await u.click(enviar);
    expect(within(hoja).getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await u.keyboard("{Escape}");
    expect(hoja).toBeInTheDocument();
    primero.soltar();
    await mirarComoQuedo(u);
    expect(screen.queryByRole("dialog")).toBeNull();

    await u.click(await boton("Asignar pack"));
    const otra = screen.getByRole("dialog");
    await u.selectOptions(within(otra).getByLabelText("Servicio"), "s-1");
    await u.type(within(otra).getByLabelText("Cantidad de sesiones"), "10");
    await u.click(within(otra).getByRole("button", { name: "Asignar pack" }));
    expect(await screen.findByText("Pack asignado.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const posts = backend.llamadas.filter((l) => l.clave === "POST /packs");
    expect(posts[1]?.cuerpo).toEqual({ end_customer_id: "c-1", service_id: "s-1", total_sessions: 10 });
    // Tras una falla incierta se reintenta con la misma clave: no se asigna dos veces.
    expect(posts[1]?.claveIdempotencia).toBe(posts[0]?.claveIdempotencia);
  });

  it("el error y la confirmación no pasan a otra hoja ni a otra ficha", async () => {
    const { u } = montar({ "POST /packs": [{ status: 409 }, { status: 201, cuerpo: PACK }] });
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
    await u.click(within(hoja).getByRole("button", { name: "Cerrar" }));
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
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
    const envio = retenida({ status: 409, cuerpo: { detail: { codigo: "otro", mensaje: "Rechazado." } } });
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
    expect(within(hoja).getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await u.keyboard("{Escape}");
    expect(hoja).toBeInTheDocument();
    envio.soltar();
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("Rechazado.");
    expect(within(hoja).getByLabelText("Nombre")).toHaveValue("Zoe");
    // Al reabrir no queda nada de ese intento.
    await u.keyboard("{Escape}");
    await u.click(screen.getByRole("button", { name: "Salir igual" }));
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

  it("compara email, visitas y packs, sin nada marcado y con «Unir fichas» apagado", async () => {
    const { u } = montar({
      "GET /clientes/c-1": [{ cuerpo: { ...FICHA_ANA, visitas: 7 } }],
      "GET /clientes/c-2": [{ cuerpo: { ...FICHA_BETO, visitas: 1 } }],
      "GET /packs": (_c, url) => (url.includes("c-1") ? PACKS(PACK) : PACKS()),
    });
    const hoja = await llegarAElegir(u);
    expect(hoja).toContainElement(document.activeElement as HTMLElement);
    await waitFor(() => expect(within(hoja).getByRole("radio", { name: /Ana/ })).toHaveAccessibleName(/7 visitas · 1 pack$/));
    expect(within(hoja).getByRole("radio", { name: /Beto/ })).toHaveAccessibleName(/Sin email · 1 visita$/);
    for (const opcion of within(hoja).getAllByRole("radio")) expect(opcion).not.toBeChecked();
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeDisabled();
    expect(hoja).toHaveTextContent("No se puede deshacer.");
    // Una sola salida, y es la resaltada.
    expect(within(hoja).getByRole("button", { name: "Volver" })).toHaveClass("clientes-primario");
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toHaveClass("clientes-contorno");
  });

  it("si no se pueden leer las visitas o los packs lo dice", async () => {
    const { u } = montar({ "GET /clientes/c-2": [FALLO] });
    const hoja = await llegarAElegir(u);
    expect(await within(hoja).findByText("No pudimos cargar todas las visitas y los packs.")).toBeInTheDocument();
  });

  it("se puede dejar la otra: se une hacia ella y se abre su ficha", async () => {
    const { backend, u } = montar({ "POST /clientes/c-2/unir": [UNIDAS(FICHA_BETO)] });
    const hoja = await llegarAElegir(u);
    await elegirFicha(u, hoja, /Beto/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    // El título toma el foco un instante después de dibujarse.
    const titulo = await screen.findByRole("heading", { name: "Beto Gómez" });
    await waitFor(() => expect(titulo).toHaveFocus());
    expect(screen.getByText(/Las fichas se unieron/)).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "POST /clientes/c-2/unir")?.cuerpo).toEqual({
      absorber_id: "c-1",
      email_mostrado: "beto@ejemplo.test",
    });
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(0);
    // El aviso es de esa ficha: no aparece en otra.
    await u.click(screen.getByRole("button", { name: "Ver Ana Pérez" }));
    await screen.findByRole("heading", { name: "Ana Pérez" });
    expect(screen.queryByText(/Las fichas se unieron/)).not.toBeInTheDocument();
  });

  it("el email que muestra es el que anticipa el servidor para la ficha elegida, no el de su renglón", async () => {
    const { backend, u } = montar({
      "GET /clientes/c-1/unir": [ANTICIPO("otra@ejemplo.test")],
      "GET /clientes/c-2/unir": [ANTICIPO(null)],
    });
    const hoja = await llegarAElegir(u);
    await elegirFicha(u, hoja, /Ana/);
    expect(within(hoja).getByText("otra@ejemplo.test")).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === "GET /clientes/c-1/unir")?.url).toContain("absorber_id=c-2");
    await elegirFicha(u, hoja, /Beto/);
    // Sin ningún email no se muestra el recuadro, ni queda el de la elección anterior.
    expect(hoja).not.toHaveTextContent("Con este email");
    expect(backend.llamadas.find((l) => l.clave === "GET /clientes/c-2/unir")?.url).toContain("absorber_id=c-1");
  });

  it("hasta saber el email no deja unir, ni muestra el de otra elección", async () => {
    const envio = retenida(ANTICIPO("tarde@ejemplo.test"));
    const { u } = montar({ "GET /clientes/c-2/unir": envio.manejador });
    const hoja = await llegarAElegir(u);
    await elegirFicha(u, hoja, /Ana/);
    await u.click(within(hoja).getByRole("radio", { name: /Beto/ }));
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeDisabled();
    expect(hoja).not.toHaveTextContent("Con este email");
    // La respuesta de Beto llega cuando ya se volvió a Ana: no pisa nada.
    await elegirFicha(u, hoja, /Ana/);
    await act(async () => envio.soltar());
    expect(hoja).not.toHaveTextContent("tarde@ejemplo.test");
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeEnabled();
  });

  it("si no se pueden unir lo explica, sin mostrar ningún email", async () => {
    const { u } = montar({ "GET /clientes/c-1/unir": [ANTICIPO(null, true)] });
    const hoja = await llegarAElegir(u);
    await u.click(within(hoja).getByRole("radio", { name: /Ana/ }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent(/dos emails verificados\). No se pueden unir/);
    expect(hoja).not.toHaveTextContent("Con este email");
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeDisabled();
  });

  it("si no se puede saber el email, no deja unir y permite reintentar", async () => {
    const { u } = montar({ "GET /clientes/c-1/unir": [FALLO, ANTICIPO("ana@ejemplo.test")] });
    const hoja = await llegarAElegir(u);
    await u.click(within(hoja).getByRole("radio", { name: /Ana/ }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent(
      "No pudimos ver con qué email se va a entrar. Probá de nuevo.",
    );
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeDisabled();
    await u.click(within(hoja).getByRole("button", { name: "Reintentar" }));
    expect(await within(hoja).findByText("ana@ejemplo.test")).toBeInTheDocument();
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeEnabled();
  });

  const EMAIL_CAMBIADO = { status: 409, cuerpo: { detail: { codigo: "email_cambiado", mensaje: "x" } } };

  it.each([
    ["ana@ejemplo.test", "nuevo@ejemplo.test"],
    [null, "recien@ejemplo.test"],
  ])("si el email cambió (había %s) no une: avisa, muestra %s y pide confirmar de nuevo", async (antes, despues) => {
    const nuevo = retenida(ANTICIPO(despues));
    let pedidos = 0;
    const { backend, u } = montar({
      "GET /clientes/c-1/unir": () => (pedidos++ === 0 ? ANTICIPO(antes) : nuevo.manejador()),
      "POST /clientes/c-1/unir": [EMAIL_CAMBIADO, UNIDAS(FICHA_ANA)],
    });
    const hoja = await llegarAElegir(u);
    await elegirFicha(u, hoja, /Ana/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent(
      "El email cambió mientras lo mirabas. Revisalo antes de unir.",
    );
    // Hasta que llegue el email nuevo no se puede confirmar ni queda el viejo a la vista.
    expect(within(hoja).getByRole("button", { name: "Unir fichas" })).toBeDisabled();
    expect(hoja).not.toHaveTextContent("Con este email");
    await act(async () => nuevo.soltar());
    expect(await within(hoja).findByText(despues)).toBeInTheDocument();
    expect(backend.cuantas("POST /clientes/c-1/unir")).toBe(1);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(await screen.findByText(/Las fichas se unieron/)).toBeInTheDocument();
    const envios = backend.llamadas.filter((l) => l.clave === "POST /clientes/c-1/unir").map((l) => l.cuerpo);
    expect(envios).toEqual([
      { absorber_id: "c-2", email_mostrado: antes },
      { absorber_id: "c-2", email_mostrado: despues },
    ]);
  });

  it.each([
    ["nuevo@ejemplo.test", /Ana Pérez.*nuevo@ejemplo\.test/],
    [null, /Ana Pérez.*Sin email/],
  ])("tras el aviso, los renglones se vuelven a pedir y no queda el email viejo (ahora %s)", async (despues, renglon) => {
    let cambiado = false;
    const { u } = montar({
      "GET /clientes/c-1": () => ({ cuerpo: { ...FICHA_ANA, email: cambiado ? despues : FICHA_ANA.email } }),
      "POST /clientes/c-1/unir": () => {
        cambiado = true;
        return EMAIL_CAMBIADO;
      },
    });
    const hoja = await llegarAElegir(u);
    await elegirFicha(u, hoja, /Ana/);
    expect(within(hoja).getByRole("radio", { name: /Ana/ })).toHaveAccessibleName(/ana@ejemplo\.com/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    await waitFor(() => expect(within(hoja).getByRole("radio", { name: /Ana/ })).toHaveAccessibleName(renglon));
    expect(within(hoja).getByRole("radio", { name: /Ana/ })).not.toHaveAccessibleName(/ana@ejemplo\.com/);
    expect(within(hoja).getByRole("radio", { name: /Beto/ })).toHaveAccessibleName(/Sin email/);
  });

  it("con la unión en curso avisa y no deja salir; el error no queda para la próxima", async () => {
    const envio = retenida({ status: 409, cuerpo: { detail: { codigo: "canal_en_conflicto", mensaje: "x" } } });
    const { u } = montar({ "POST /clientes/c-1/unir": envio.manejador });
    const hoja = await llegarAElegir(u);
    await elegirFicha(u, hoja, /Ana/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(within(hoja).getByRole("button", { name: "Uniendo…" })).toBeDisabled();
    expect(within(hoja).getByRole("button", { name: "Volver" })).toBeDisabled();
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
    ["Nuevo cliente", false, "Cerrar"],
    ["Editar", true, "Cerrar"],
    ["Asignar pack", true, "Cerrar"],
    ["Unir con otra ficha", true, "Cerrar"],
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
      "GET /auth/sesion": [sesionDe({ is_owner: true, aal: "aal2", factor_mfa_id: "factor-1" })],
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

describe("sin conexión o con el servidor caído al guardar", () => {
  const CAIDAS: [string, () => Promise<RespuestaFalsa>][] = [
    ["sin conexión", () => Promise.reject(new TypeError("Failed to fetch"))],
    ["500", async () => FALLO],
    ["503", async () => ({ status: 503 })],
  ];

  async function completarCliente(u: Usuario, abrir: string) {
    if (abrir === "Editar") await abrirFicha(u);
    await u.click(await boton(abrir));
    const hoja = screen.getByRole("dialog");
    for (const [campo, valor] of [["Teléfono", "1122223333"], ["Nombre", "Zoe"]] as const) {
      await u.clear(within(hoja).getByLabelText(campo));
      await u.type(within(hoja).getByLabelText(campo), valor);
    }
    await u.click(within(hoja).getByRole("button", { name: "Guardar" }));
    return () => expect(within(hoja).getByLabelText("Nombre")).toHaveValue("Zoe");
  }
  async function completarPack(u: Usuario) {
    await abrirFicha(u);
    await u.click(await boton("Asignar pack"));
    const hoja = screen.getByRole("dialog");
    await u.selectOptions(within(hoja).getByLabelText("Servicio"), "s-1");
    await u.type(within(hoja).getByLabelText("Cantidad de sesiones"), "5");
    await u.click(within(hoja).getByRole("button", { name: "Asignar pack" }));
    return () => expect(within(hoja).getByLabelText("Cantidad de sesiones")).toHaveValue(5);
  }
  async function completarUnion(u: Usuario) {
    await abrirFicha(u);
    await u.click(await boton("Unir con otra ficha"));
    const hoja = screen.getByRole("dialog");
    await u.click(within(hoja).getByRole("button", { name: "Buscar ficha" }));
    await u.click(await within(hoja).findByRole("button", { name: "Elegir a Beto Gómez" }));
    await elegirFicha(u, hoja, /Beto/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    return () => expect(within(hoja).getByRole("radio", { name: /Beto/ })).toBeChecked();
  }
  async function completarAnonimizacion(u: Usuario) {
    await abrirFicha(u);
    await u.click(await boton("Anonimizar ficha"));
    const hoja = screen.getByRole("dialog");
    await u.type(within(hoja).getByLabelText(/para confirmar/), "ANONIMIZAR");
    await u.click(within(hoja).getByRole("button", { name: "Anonimizar ficha" }));
    return () => expect(within(hoja).getByLabelText(/para confirmar/)).toHaveValue("ANONIMIZAR");
  }

  const GUARDADOS: [string, string, (u: Usuario) => Promise<() => void>][] = [
    ["alta", "POST /clientes", (u) => completarCliente(u, "Nuevo cliente")],
    ["edición", "PATCH /clientes/c-1", (u) => completarCliente(u, "Editar")],
    ["pack", "POST /packs", completarPack],
  ];

  it.each([
    ["unión", "POST /clientes/c-2/unir", completarUnion],
    ["anonimización", "POST /clientes/c-1/anonimizar", completarAnonimizacion],
  ])("%s sin respuesta: no ofrece repetir, solo ver cómo quedó", async (_nombre, ruta, completar) => {
    for (const [, responder] of CAIDAS) {
      const { u } = montar({ [ruta]: responder });
      await completar(u);
      const aviso = await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." });
      expect(within(aviso).getAllByRole("button")).toHaveLength(1);
      await u.click(within(aviso).getByRole("button", { name: "Ver cómo quedó" }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      expect(screen.queryByRole("alertdialog")).toBeNull();
      cleanup();
    }
  });

  describe.each(GUARDADOS)("%s", (_nombre, ruta, completar) => {
    it.each(CAIDAS)("%s: no afirma qué pasó; se mira cómo quedó y la hoja se cierra", async (_caida, responder) => {
      const { u } = montar({ [ruta]: responder });
      await completar(u);
      await mirarComoQuedo(u);
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });
});

describe("errores de campo: marcan el campo, lo asocian al mensaje y le dan el foco", () => {
  async function abrirAlta(u: Usuario) {
    await u.click(await boton("Nuevo cliente"));
    return within(screen.getByRole("dialog"));
  }
  function marcado(campo: HTMLElement, mensaje: RegExp | string) {
    expect(campo).toHaveAttribute("aria-invalid", "true");
    expect(campo).toHaveAccessibleDescription(expect.stringMatching(mensaje));
    expect(campo).toHaveFocus();
  }

  it.each([
    ["Teléfono", "", "a@b.com", "Zoe", /Ingresá el teléfono/],
    ["Email", "1122223333", "mal", "Zoe", /email válido/],
    ["Nombre", "1122223333", "a@b.com", "", /Ingresá el nombre/],
  ])("validación de %s", async (etiqueta, telefono, email, nombre, mensaje) => {
    const { u } = montar();
    const hoja = await abrirAlta(u);
    for (const [campo, valor] of [["Teléfono", telefono], ["Email", email], ["Nombre", nombre]] as const) {
      if (valor) await u.type(hoja.getByLabelText(campo), valor);
    }
    await u.click(hoja.getByRole("button", { name: "Guardar" }));
    marcado(hoja.getByLabelText(etiqueta), mensaje);
  });

  it.each([
    [409, "cliente_duplicado", "Teléfono", /Ya existe un cliente con ese teléfono/],
    [409, "cliente_existente", "Email", /Ya existe un cliente con ese email/],
    [422, "email_invalido", "Email", /email válido/],
    [422, "telefono_invalido", "Teléfono", /respuesta/],
    [422, "nombre_invalido", "Nombre", /respuesta/],
  ])("respuesta %i %s", async (status, codigo, etiqueta, mensaje) => {
    const { u } = montar({ "POST /clientes": [{ status, cuerpo: { detail: { codigo, mensaje: "respuesta" } } }] });
    const hoja = await abrirAlta(u);
    await u.type(hoja.getByLabelText("Teléfono"), "1122223333");
    await u.type(hoja.getByLabelText("Nombre"), "Zoe");
    await u.click(hoja.getByRole("button", { name: "Guardar" }));
    await waitFor(() => marcado(hoja.getByLabelText(etiqueta), mensaje));
  });

  it("el pack marca cada campo y enfoca el primero", async () => {
    const { u } = montar();
    await abrirFicha(u);
    await u.click(await boton("Asignar pack"));
    const hoja = within(screen.getByRole("dialog"));
    await u.click(hoja.getByRole("button", { name: "Asignar pack" }));
    marcado(hoja.getByLabelText("Servicio"), "Elegí un servicio.");
    await u.selectOptions(hoja.getByLabelText("Servicio"), "s-1");
    await u.click(hoja.getByRole("button", { name: "Asignar pack" }));
    marcado(hoja.getByLabelText("Cantidad de sesiones"), "Poné cuántas sesiones.");
  });

  it("la contraseña incorrecta al anonimizar", async () => {
    const { u } = montar({
      "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings", "delete_customers"] })],
      "POST /clientes/c-1/anonimizar": [
        { status: 400, cuerpo: { detail: { codigo: "contrasena_actual_incorrecta", mensaje: "x" } } },
      ],
    });
    await abrirFicha(u);
    await u.click(await boton("Anonimizar ficha"));
    const hoja = within(screen.getByRole("dialog"));
    await u.type(hoja.getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.type(hoja.getByLabelText(/Tu contraseña actual/), "mala");
    await u.click(hoja.getByRole("button", { name: "Anonimizar ficha" }));
    await waitFor(() => marcado(hoja.getByLabelText(/Tu contraseña actual/), "La contraseña actual no es correcta."));
  });
});

describe("el foco después de guardar", () => {
  async function guardarAlta(u: Usuario) {
    const hoja = within(screen.getByRole("dialog"));
    await u.type(hoja.getByLabelText("Teléfono"), "1122223333");
    await u.type(hoja.getByLabelText("Nombre"), "Zoe");
    await u.click(hoja.getByRole("button", { name: "Guardar" }));
  }

  it.each([
    ["Nuevo cliente", [LISTA(), LISTA(ANA)], ""],
    ["Crear cliente", [LISTA(ANA), LISTA(), LISTA(ANA)], "Zoe"],
  ])("alta desde «%s», un botón que después desaparece: va al buscador", async (abrir, listas, busqueda) => {
    const { u } = montar({ "GET /clientes": listas, "POST /clientes": [{ status: 201, cuerpo: ANA }] });
    if (busqueda) await u.type(await screen.findByRole("searchbox"), busqueda);
    await u.click(await boton(abrir));
    await guardarAlta(u);
    await boton("Ver Ana Pérez");
    expect(screen.getByRole("searchbox")).toHaveFocus();
  });

  async function guardarEdicion(u: Usuario) {
    await u.click(await boton("Editar"));
    const hoja = within(screen.getByRole("dialog"));
    await u.clear(hoja.getByLabelText("Nombre"));
    await u.type(hoja.getByLabelText("Nombre"), "Zoe");
    await u.click(hoja.getByRole("button", { name: "Guardar" }));
  }

  it("edición: queda en el nombre de la ficha", async () => {
    const { u } = montar({ "PATCH /clientes/c-1": [{ cuerpo: FICHA_ANA }] });
    await abrirFicha(u);
    await guardarEdicion(u);
    await waitFor(() => expect(screen.getByRole("heading", { name: "Ana Pérez" })).toHaveFocus());
  });

  it("edición con la ficha que después no carga: va a «‹ Clientes»", async () => {
    const { u } = montar({ "GET /clientes/c-1": [{ cuerpo: FICHA_ANA }, FALLO], "PATCH /clientes/c-1": [{ cuerpo: FICHA_ANA }] });
    await abrirFicha(u);
    await guardarEdicion(u);
    await screen.findByText("Algo se trabó.");
    expect(screen.getByRole("button", { name: "‹ Clientes" })).toHaveFocus();
  });

  it.each([
    ["siguen cargando", [PACKS(), PACKS(PACK)]],
    ["no vuelven a cargar y el botón desaparece", [PACKS(), FALLO]],
  ])("pack asignado y los packs %s: va a la confirmación", async (_caso, packs) => {
    const { u } = montar({ "GET /packs": packs, "POST /packs": [{ status: 201, cuerpo: PACK }] });
    await abrirFicha(u);
    await u.click(await boton("Asignar pack"));
    const hoja = within(screen.getByRole("dialog"));
    await u.selectOptions(hoja.getByLabelText("Servicio"), "s-1");
    await u.type(hoja.getByLabelText("Cantidad de sesiones"), "5");
    await u.click(hoja.getByRole("button", { name: "Asignar pack" }));
    await screen.findByText(packs[1] === FALLO ? "Algo se trabó." : "3 de 10 usadas");
    expect(screen.getByText("Pack asignado.")).toHaveFocus();
  });

  it("unión que deja la ficha abierta: va a la confirmación", async () => {
    const { u } = montar({
      "POST /clientes/c-1/unir": [{ cuerpo: { cliente: FICHA_ANA, absorbida_id: "c-2", turnos: 0, packs: 0 } }],
    });
    await abrirFicha(u);
    await u.click(await boton("Unir con otra ficha"));
    const hoja = screen.getByRole("dialog");
    await u.click(within(hoja).getByRole("button", { name: "Buscar ficha" }));
    await u.click(await within(hoja).findByRole("button", { name: "Elegir a Beto Gómez" }));
    await elegirFicha(u, hoja, /Ana/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(await screen.findByText(/Las fichas se unieron/)).toHaveFocus();
  });
});

describe("guardar no deja cambios falsos", () => {
  const SETTINGS = {
    cuerpo: { settings: { end_customer_extra_fields: [{ key: "a", label: "Dato A" }, { key: "b", label: "Dato B" }] } },
  };

  it("sin tocar nada no manda nada, aunque las claves vengan en otro orden o sobren", async () => {
    const { backend, u } = montar({
      "GET /local/settings": [SETTINGS],
      "GET /clientes/c-1": [{ cuerpo: { ...FICHA_ANA, extra_data: { b: "2", vieja: "x", a: "1" } } }],
    });
    await abrirFicha(u);
    await u.click(await boton("Editar"));
    await u.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(backend.cuantas("PATCH /clientes/c-1")).toBe(0);
  });

  it("reabierto muestra el valor normalizado por el servidor y guardarlo no manda nada", async () => {
    const guardada = { ...FICHA_ANA, phone: "+5491122223333" };
    // La ficha nueva nunca llega: lo que se ve sale de la respuesta del guardado.
    const despues = retenida({ cuerpo: guardada });
    let pedidos = 0;
    const { backend, u } = montar({
      "GET /clientes/c-1": () => (pedidos++ === 0 ? { cuerpo: FICHA_ANA } : despues.manejador()),
      "PATCH /clientes/c-1": [{ cuerpo: guardada }],
    });
    await abrirFicha(u);
    await u.click(await boton("Editar"));
    let hoja = within(screen.getByRole("dialog"));
    await u.clear(hoja.getByLabelText("Teléfono"));
    await u.type(hoja.getByLabelText("Teléfono"), "11 2222-3333");
    await u.click(hoja.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await u.click(await boton("Editar"));
    hoja = within(screen.getByRole("dialog"));
    expect(hoja.getByLabelText("Teléfono")).toHaveValue("+5491122223333");
    await u.click(hoja.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(backend.cuantas("PATCH /clientes/c-1")).toBe(1);
  });
});

describe("esperas, vacíos y avisos que faltaban", () => {
  const rechazo = (status: number, codigo: string): RespuestaFalsa => ({
    status,
    cuerpo: { detail: { codigo, mensaje: "respuesta del servidor" } },
  });

  it.each([
    ["sin búsqueda", ""],
    ["con una búsqueda activa", "Cli"],
  ])("una página después de la última, %s, dice que no hay más y deja volver", async (_caso, texto) => {
    const llena = Array.from({ length: 50 }, (_, i) => ({ ...ANA, id: `x-${i}`, name: `Cliente ${i}` }));
    const { u } = montar({ "GET /clientes": (_c, url) => (url.includes("offset=50") ? LISTA() : LISTA(...llena)) });
    if (texto) {
      await u.type(await screen.findByRole("searchbox"), texto);
      await waitFor(() => expect(screen.getByRole("searchbox")).toHaveValue(texto));
      await new Promise((r) => setTimeout(r, 400));
    }
    await u.click(await boton("Siguientes"));
    expect(await screen.findByText("No hay más clientes.")).toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay clientes|No encontramos/)).not.toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Anteriores" }));
    expect(await boton("Ver Cliente 0")).toBeInTheDocument();
  });

  it("anonimizando: la hoja queda bloqueada hasta que responde", async () => {
    const envio = retenida(FALLO);
    const { u } = montar({ "POST /clientes/c-1/anonimizar": envio.manejador });
    await abrirFicha(u);
    await u.click(await boton("Anonimizar ficha"));
    const hoja = screen.getByRole("dialog");
    expect(within(hoja).getByText("Se borran sus datos para siempre. No se puede deshacer.")).toBeInTheDocument();
    await u.type(within(hoja).getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.click(within(hoja).getByRole("button", { name: "Anonimizar ficha" }));
    expect(within(hoja).getByRole("button", { name: "Anonimizando…" })).toBeDisabled();
    expect(within(hoja).getByRole("button", { name: "Volver" })).toBeDisabled();
    await u.keyboard("{Escape}");
    expect(hoja).toBeInTheDocument();
    await u.click(hoja.parentElement as HTMLElement);
    expect(hoja).toBeInTheDocument();
    envio.soltar();
    expect(await screen.findByRole("alertdialog", { name: "No sabemos si se guardó." })).toBeInTheDocument();
  });

  async function abrirBusqueda(u: Usuario) {
    await abrirFicha(u);
    await u.click(await boton("Unir con otra ficha"));
    return screen.getByRole("dialog");
  }
  const buscar = (u: Usuario, hoja: HTMLElement) =>
    u.click(within(hoja).getByRole("button", { name: "Buscar ficha" }));

  it("unir: avisa que está buscando", async () => {
    const envio = retenida(LISTA(BETO));
    let pedidos = 0;
    const { u } = montar({ "GET /clientes": () => (pedidos++ === 0 ? LISTA(ANA) : envio.manejador()) });
    const hoja = await abrirBusqueda(u);
    await buscar(u, hoja);
    expect(within(hoja).getByRole("button", { name: "Buscando…" })).toBeDisabled();
    envio.soltar();
    expect(await within(hoja).findByRole("button", { name: "Elegir a Beto Gómez" })).toBeInTheDocument();
  });

  it("unir: avisa que está cargando las visitas y los packs", async () => {
    const envio = retenida({ cuerpo: FICHA_BETO });
    const { u } = montar({ "GET /clientes/c-2": envio.manejador });
    const hoja = await abrirBusqueda(u);
    await buscar(u, hoja);
    await u.click(await within(hoja).findByRole("button", { name: "Elegir a Beto Gómez" }));
    expect(within(hoja).getByText("Cargando las visitas y los packs…")).toHaveAttribute("role", "status");
    envio.soltar();
    await waitFor(() => expect(within(hoja).queryByText("Cargando las visitas y los packs…")).not.toBeInTheDocument());
  });

  it("unir: sin otras fichas lo dice", async () => {
    const { u } = montar({ "GET /clientes": [LISTA(ANA)] });
    const hoja = await abrirBusqueda(u);
    await buscar(u, hoja);
    expect(await within(hoja).findByText("No se encontraron otras fichas con esa búsqueda.")).toBeInTheDocument();
  });

  it("unir: con la búsqueda al tope pide afinarla", async () => {
    const muchos = Array.from({ length: 50 }, (_, i) => ({ ...BETO, id: `x-${i}`, name: `Persona ${i}` }));
    const { u } = montar({ "GET /clientes": [LISTA(ANA), LISTA(...muchos)] });
    const hoja = await abrirBusqueda(u);
    await buscar(u, hoja);
    expect(
      await within(hoja).findByText(
        "Hay muchos resultados y solo se muestran los primeros: afiná la búsqueda para encontrar la ficha.",
      ),
    ).toHaveAttribute("role", "status");
  });

  it("unir: sin permiso para buscar y un rechazo sin mensaje propio", async () => {
    const sinDatos = { ...BETO, phone: null, name: null };
    const { u } = montar({
      "GET /clientes": [LISTA(ANA), rechazo(403, "sin_permiso"), LISTA(sinDatos)],
      "POST /clientes/c-1/unir": [rechazo(409, "otro")],
    });
    const hoja = await abrirBusqueda(u);
    await buscar(u, hoja);
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No tenés permiso para ver los clientes.");
    await buscar(u, hoja);
    const fila = await within(hoja).findByRole("button", { name: "Elegir a Sin nombre" });
    expect(fila).toHaveAccessibleDescription("sin teléfono ni email");
    await u.click(fila);
    await elegirFicha(u, hoja, /Ana/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No se pudo unir las fichas. Probá de nuevo.");
  });

  it("unir sin permiso en el servidor lo dice", async () => {
    const { u } = montar({ "POST /clientes/c-1/unir": [rechazo(403, "sin_permiso")] });
    const hoja = await abrirBusqueda(u);
    await buscar(u, hoja);
    await u.click(await within(hoja).findByRole("button", { name: "Elegir a Beto Gómez" }));
    await elegirFicha(u, hoja, /Ana/);
    await u.click(within(hoja).getByRole("button", { name: "Unir fichas" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No tenés permiso para unir fichas.");
  });

  it("anonimizar sin permiso en el servidor lo dice", async () => {
    const { u } = montar({ "POST /clientes/c-1/anonimizar": [rechazo(403, "sin_permiso")] });
    await abrirFicha(u);
    await u.click(await boton("Anonimizar ficha"));
    const hoja = screen.getByRole("dialog");
    await u.type(within(hoja).getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.click(within(hoja).getByRole("button", { name: "Anonimizar ficha" }));
    expect(await within(hoja).findByRole("alert")).toHaveTextContent("No tenés permiso para hacer este cambio");
  });

  it("si Google Calendar no respondió, avisa que el cliente igual quedó anonimizado", async () => {
    const { u } = montar({
      "POST /clientes/c-1/anonimizar": [
        { cuerpo: { id: "c-1", sin_cliente_identificable: true, calendario: { estado: "error" } } },
      ],
    });
    await abrirFicha(u);
    await u.click(await boton("Anonimizar ficha"));
    const hoja = screen.getByRole("dialog");
    await u.type(within(hoja).getByLabelText("Escribí ANONIMIZAR para confirmar"), "ANONIMIZAR");
    await u.click(within(hoja).getByRole("button", { name: "Anonimizar ficha" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no pudimos terminar de limpiar sus turnos");
  });

  it.each([
    ["el alta", "Nuevo cliente", "POST /clientes"],
    ["el pack", "Asignar pack", "POST /packs"],
  ])("%s rechazado por permisos lo dice", async (_caso, abrir, ruta) => {
    const { u } = montar({ [ruta]: [rechazo(403, "sin_permiso")] });
    if (abrir === "Asignar pack") await abrirFicha(u);
    await u.click(await boton(abrir));
    const hoja = within(screen.getByRole("dialog"));
    if (abrir === "Asignar pack") {
      await u.selectOptions(hoja.getByLabelText("Servicio"), "s-1");
      await u.type(hoja.getByLabelText("Cantidad de sesiones"), "1");
      await u.click(hoja.getByRole("button", { name: "Asignar pack" }));
    } else {
      await u.type(hoja.getByLabelText("Teléfono"), "1122223333");
      await u.type(hoja.getByLabelText("Nombre"), "Zoe");
      await u.click(hoja.getByRole("button", { name: "Guardar" }));
    }
    expect(await hoja.findByRole("alert")).toHaveTextContent("No tenés permiso para hacer este cambio");
  });

  it("sin permiso de edición lo explica", async () => {
    montar({ "GET /auth/sesion": [sesionDe({ is_owner: false, aal: "aal1", permisos: ["view_bookings"] })] });
    expect(
      await screen.findByText("Solo podés ver los clientes: modificarlos requiere un permiso que tu usuario no tiene."),
    ).toBeInTheDocument();
  });

  it("una ficha sin nombre, teléfono ni email lo dice", async () => {
    const { u } = montar({
      "GET /clientes": [LISTA({ ...ANA, name: null })],
      "GET /clientes/c-1": [{ cuerpo: { ...FICHA_ANA, name: null, phone: null, email: null } }],
    });
    const ficha = await abrirFicha(u, "Sin nombre");
    expect(await within(ficha).findByText("Sin teléfono")).toBeInTheDocument();
    expect(within(ficha).getByText("Sin email")).toBeInTheDocument();
    expect(within(ficha).getByRole("heading", { name: "Sin nombre" })).toBeInTheDocument();
  });

  it.each([
    [403, "Esta parte la maneja quien administra el negocio."],
    [404, "Acá no hay nada."],
    [429, "respuesta del servidor"],
  ])("un %i al cargar la lista o los packs tiene su texto", async (status, texto) => {
    const { u } = montar({ "GET /packs": [rechazo(status, "x")] });
    const ficha = await abrirFicha(u);
    expect(await within(ficha).findByRole("alert")).toHaveTextContent(texto);
  });
});

describe("áreas táctiles (con el CSS cargado sobre la base)", () => {
  const hoja = document.createElement("style");
  beforeAll(() => {
    escribirHoja(hoja, ["../../compartido/ui/tokens.css", "../../compartido/ui/base.css", "../../compartido/ui/componentes.css", "clientes.css"]
      .map((ruta) => readFileSync(join(import.meta.dirname, ruta), "utf8").replace(/\/\*[\s\S]*?\*\//g, ""))
      .join("\n"));
    document.head.append(hoja);
  });
  afterAll(() => hoja.remove());

  const chicos = () =>
    [...document.body.querySelectorAll<HTMLElement>("button, a[href], select, input:not([type=radio]), label.opcion")]
      .filter((e) => !(pixeles(e, "min-height") >= 44))
      .map((e) => `${e.tagName} ${e.className} «${e.textContent}» ${calculado(e, "min-height")}`);

  it("lista, ficha y cada hoja", async () => {
    const muchos = Array.from({ length: 50 }, (_, i) => ({ ...ANA, id: i === 0 ? "c-1" : `x-${i}`, name: i === 0 ? "Ana Pérez" : i === 1 ? "Beto Gómez" : `P ${i}` }));
    const { u } = montar({ "GET /clientes": [LISTA(...muchos)], "POST /clientes": [{ status: 409, cuerpo: { detail: { codigo: "cliente_duplicado", mensaje: "x", cliente_id: "c-1" } } }] });
    await abrirFicha(u);
    await boton("Asignar pack");
    expect(chicos()).toEqual([]);
    for (const nombre of ["Editar", "Asignar pack", "Anonimizar ficha", "Unir con otra ficha"]) {
      await u.click(await boton(nombre));
      expect(chicos()).toEqual([]);
      if (nombre !== "Unir con otra ficha") await u.keyboard("{Escape}");
    }
    const union = screen.getByRole("dialog");
    await u.click(within(union).getByRole("button", { name: "Buscar ficha" }));
    await u.click(await within(union).findByRole("button", { name: "Elegir a Beto Gómez" }));
    expect(chicos()).toEqual([]);
    await u.keyboard("{Escape}");
    // Con la ficha abierta, en angosto la lista no se ve.
    await u.click(screen.getByRole("button", { name: "‹ Clientes" }));
    await u.click(await boton("Nuevo cliente"));
    const alta = within(screen.getByRole("dialog"));
    await u.type(alta.getByLabelText("Teléfono"), "1");
    await u.type(alta.getByLabelText("Nombre"), "Z");
    await u.click(alta.getByRole("button", { name: "Guardar" }));
    await alta.findByRole("link", { name: "Ver el cliente existente" });
    expect(chicos()).toEqual([]);
    // Y la pregunta por los cambios sin guardar, encima de la hoja.
    await u.keyboard("{Escape}");
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(chicos()).toEqual([]);
  });

  it("vacío y error", async () => {
    montar({ "GET /clientes": [FALLO] });
    await boton("Reintentar");
    expect(chicos()).toEqual([]);
  });
});
