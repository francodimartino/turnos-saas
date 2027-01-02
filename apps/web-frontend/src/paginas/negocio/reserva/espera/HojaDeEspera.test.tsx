import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../../../App";
import type { Esquemas } from "../../../../api/tipos";
import {
  acortarTiempoMaximo,
  asentar,
  errorDePrueba,
  huecosNegocioDePrueba,
  IDS,
  instalarBackend,
  negocioConEquipo,
  retenida,
  SIN_RESPUESTA,
  type RespuestaFalsa,
} from "../../../../test/falsoBackend";

const SLUG = "barberia-del-centro";
const NEGOCIO = `GET /negocios/${SLUG}`;
const HUECOS = `GET /negocios/${SLUG}/huecos`;
const SESION = `GET /negocios/${SLUG}/sesion`;
const CODIGOS = `POST /negocios/${SLUG}/codigos`;
const INICIAR = `POST /negocios/${SLUG}/sesion`;
const CERRAR = `POST /negocios/${SLUG}/sesion/cerrar`;
const MIS_DATOS = `GET /negocios/${SLUG}/mis-datos`;
const ANOTAR = `POST /negocios/${SLUG}/lista-espera`;
const LISTA = `GET /negocios/${SLUG}/lista-espera`;
const ID_PEDIDO = "d1e2f3a4-5b6c-4d7e-8f90-a1b2c3d4e5f6";
const BORRAR = `DELETE /negocios/${SLUG}/lista-espera/${ID_PEDIDO}`;

const AHORA = new Date("2026-12-17T15:00:00-03:00");
const HOY = "2026-12-17";
const INICIO = "2026-12-18T10:00:00-03:00";

const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const CON_SESION: RespuestaFalsa = { cuerpo: { autenticada: true, expira_en_seg: 2_000_000, email_enmascarado: "a***@ejemplo.com" } };
const CODIGO_ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };
const SESION_INICIADA: RespuestaFalsa = { cuerpo: { estado: "sesion_iniciada", expira_en_seg: 2_592_000 } };
const FICHA: RespuestaFalsa = {
  cuerpo: { nombre: "Ana Pérez", telefono: "+5491155500101", email: "ana@ejemplo.com", canales: [], politica: null, lista_espera: [] },
};

function pedido(cambios: Partial<Esquemas["PedidoEsperaOut"]> = {}): Esquemas["PedidoEsperaOut"] {
  return {
    id: ID_PEDIDO,
    servicio_id: IDS.color,
    servicio: "Color",
    profesional_id: IDS.lucia,
    profesional: "Lucía Fernández",
    dia: "2026-12-23",
    franja: "tarde",
    estado: "activo",
    ...cambios,
  };
}
const ANOTADO: RespuestaFalsa = { status: 201, cuerpo: pedido() };
const lista = (...pedidos: Esquemas["PedidoEsperaOut"][]): RespuestaFalsa => ({ cuerpo: { pedidos } });

type Rutas = Parameters<typeof instalarBackend>[0];

/** El negocio con horarios solo el 18 de diciembre; el resto de los días están sin lugar. */
function backend(rutas: Rutas = {}) {
  return instalarBackend({
    [NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
    [HUECOS]: () => ({ cuerpo: huecosNegocioDePrueba([INICIO]) }),
    [SESION]: [SIN_SESION],
    [LISTA]: [lista()],
    ...rutas,
  });
}

/** Con sesión en el negocio y la ficha con sus datos. */
const conSesion = (rutas: Rutas = {}) => backend({ [SESION]: [CON_SESION], [MIS_DATOS]: [FICHA], ...rutas });

const ENTRADA = "¿No te sirve ninguno? Anotate en la lista de espera";
const BOTON = "Anotarme en la lista de espera";

async function abrirHoja() {
  render(
    <MemoryRouter initialEntries={[`/${SLUG}`]}>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(await screen.findByRole("button", { name: /^Servicio:/ }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: /^Color/ }));
  await screen.findByRole("button", { name: "Hora: 10:00" });
  await userEvent.click(screen.getByRole("button", { name: ENTRADA }));
  return screen.getByRole("dialog");
}

const hoja = () => screen.getByRole("dialog");
const campoDia = () => screen.getByLabelText<HTMLInputElement>("Día");
const elegirDia = (dia: string) => fireEvent.change(campoDia(), { target: { value: dia } });
const tocar = async (nombre: string | RegExp) => userEvent.click(await screen.findByRole("button", { name: nombre }));

async function escribirDatos(email = "Ana@Ejemplo.com") {
  await userEvent.type(await screen.findByLabelText("Nombre"), "Ana Pérez");
  await userEvent.type(screen.getByLabelText("WhatsApp"), "11 5550-0101");
  await userEvent.type(screen.getByLabelText("Email"), email);
  await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
}

/** Con una respuesta retenida: la hoja no se cierra de ningún modo y el foco sigue adentro. */
async function sigueAbierta() {
  const cerrar = within(hoja()).getByRole("button", { name: "Cerrar" });
  expect(cerrar).toBeDisabled();
  expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  await userEvent.keyboard("{Escape}");
  await userEvent.click(cerrar);
  await userEvent.click(hoja().parentElement!);
  expect(hoja()).toBeInTheDocument();
  expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  await userEvent.tab();
  expect(hoja()).toContainElement(document.activeElement as HTMLElement);
}

/** El estado de carga: avisa que está ocupado y dibuja los bloques, ocultos para el lector de pantalla. */
function expectCargando(texto: string, bloques: number) {
  const estado = screen.getByText(texto).parentElement!;
  expect(estado).toHaveAttribute("role", "status");
  expect(estado).toHaveAttribute("aria-busy", "true");
  expect(estado.querySelectorAll('.esqueleto[aria-hidden="true"]')).toHaveLength(bloques);
}

const cuerpos = (b: ReturnType<typeof instalarBackend>, clave: string) => b.llamadas.filter((l) => l.clave === clave).map((l) => l.cuerpo);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: AHORA });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  document.title = "";
});

describe("abrir la lista de espera", () => {
  it("la entrada aparece recién con los horarios consultados", async () => {
    const huecos = retenida();
    backend({ [HUECOS]: huecos.manejar });
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
      </MemoryRouter>,
    );
    await screen.findByText("Buscando horarios…");
    expect(screen.queryByRole("button", { name: ENTRADA })).not.toBeInTheDocument();
    await huecos.soltar({ cuerpo: huecosNegocioDePrueba([]) });
    const entrada = await screen.findByRole("button", { name: ENTRADA });
    expect(entrada).toHaveAttribute("aria-haspopup", "dialog");
    expect(screen.getByText("No queda lugar por ahora.")).toBeInTheDocument();
  });

  it("es un diálogo con franja, día y datos, con sus nombres; el día empieza en el del horario elegido", async () => {
    backend();
    await abrirHoja();
    expect(hoja()).toHaveAccessibleName("Lista de espera");
    expect(hoja()).toHaveTextContent("Color con Lucía Fernández");
    const franjas = screen.getByRole("group", { name: "Momento del día" });
    expect(within(franjas).getAllByRole("radio").map((r) => r.closest("label")!.textContent)).toEqual(["Mañana", "Tarde", "Cualquiera"]);
    expect(within(franjas).getByRole("radio", { name: "Mañana" })).toBeChecked();
    expect(campoDia()).toHaveValue("2026-12-18");
    expect(campoDia()).toHaveAttribute("min", HOY);
    await screen.findByLabelText("Nombre");
    expect(screen.getByRole("button", { name: BOTON })).toBeEnabled();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("el título dice que no queda nada solo mientras el día sea el que se quedó sin lugar", async () => {
    // Sin ningún horario consultado, la hoja se abre en hoy, que no tiene lugar.
    backend({ [HUECOS]: () => ({ cuerpo: huecosNegocioDePrueba([]) }) });
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole("button", { name: /^Servicio:/ }));
    await userEvent.click(within(hoja()).getByRole("button", { name: /^Color/ }));
    await tocar(ENTRADA);
    expect(campoDia()).toHaveValue(HOY);
    expect(hoja()).toHaveAccessibleName("No queda nada ese día.");
    elegirDia("2026-12-23");
    expect(hoja()).toHaveAccessibleName("Lista de espera");
    elegirDia(HOY);
    expect(hoja()).toHaveAccessibleName("No queda nada ese día.");
  });

  it("no promete un aviso que la app no manda", async () => {
    conSesion({ [ANOTAR]: [ANOTADO] });
    await abrirHoja();
    const promesas = /te avisamos|te escribimos|avisame/i;
    await screen.findByRole("button", { name: BOTON });
    expect(hoja().textContent).not.toMatch(promesas);
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    expect(hoja().textContent).not.toMatch(promesas);
  });

  it.each(["Escape", "el botón", "el velo"])("se cierra con %s y el foco vuelve a la entrada", async (modo) => {
    backend();
    await abrirHoja();
    await screen.findByLabelText("Nombre");
    if (modo === "Escape") await userEvent.keyboard("{Escape}");
    else if (modo === "el botón") await tocar("Cerrar");
    else await userEvent.click(hoja().parentElement!);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: ENTRADA })).toHaveFocus();
  });

  it("revisando la sesión lo dice, y si falla ofrece reintentar", async () => {
    const sesion = retenida();
    let intentos = 0;
    backend({ [SESION]: () => (intentos++ === 0 ? sesion.manejar() : SIN_SESION) });
    await abrirHoja();
    expectCargando("Revisando si ya ingresaste…", 4);
    await sesion.soltar(errorDePrueba(500, "error_interno"));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos revisar tu sesión.");
    await tocar("Reintentar");
    expect(await screen.findByLabelText("Nombre")).toBeInTheDocument();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });
});

describe("validaciones", () => {
  it("marca los datos que faltan y lleva el foco al primero, sin pedir nada", async () => {
    const b = backend();
    await abrirHoja();
    await screen.findByLabelText("Nombre");
    await tocar(BOTON);
    const alertas = screen.getAllByRole("alert").map((a) => a.textContent);
    expect(alertas).toEqual(["Decinos tu nombre.", "Revisá el número de WhatsApp.", "Revisá el email.", "Para seguir, aceptá la política de privacidad."]);
    expect(screen.getByLabelText("Nombre")).toHaveFocus();
    expect(screen.getByLabelText("Nombre")).toHaveAccessibleDescription("Decinos tu nombre.");
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it.each([
    ["", "Elegí el día."],
    ["2026-12-16", "Elegí un día de hoy en adelante."],
  ])("un día «%s» no sirve: lo marca, le lleva el foco y no pide nada", async (dia, error) => {
    const b = backend();
    await abrirHoja();
    await escribirDatos();
    elegirDia(dia);
    await tocar(BOTON);
    expect(screen.getByRole("alert")).toHaveTextContent(error);
    expect(campoDia()).toHaveAccessibleDescription(error);
    expect(campoDia()).toHaveFocus();
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("no deja pasar del último día reservable cuando ya se conoce", async () => {
    const b = conSesion({ [HUECOS]: () => ({ cuerpo: huecosNegocioDePrueba([INICIO], { limiteAlcanzado: true, ultimaFecha: "2027-01-16" }) }) });
    await abrirHoja();
    await screen.findByRole("button", { name: BOTON });
    expect(campoDia()).toHaveAttribute("max", "2027-01-16");
    elegirDia("2027-01-17");
    await tocar(BOTON);
    expect(screen.getByRole("alert")).toHaveTextContent("Elegí un día hasta el sábado 16 de enero.");
    expect(b.cuantas(ANOTAR)).toBe(0);
  });
});

describe("sin sesión: código por email", () => {
  it("con los pedidos retenidos no se cierra ni se repite, y al confirmar queda anotado y en la lista", async () => {
    const codigos = retenida();
    const anotar = retenida();
    let anotado = false;
    const b = backend({
      [CODIGOS]: codigos.manejar,
      [INICIAR]: [SESION_INICIADA],
      [ANOTAR]: anotar.manejar,
      [LISTA]: () => (anotado ? lista(pedido()) : lista()),
    });
    await abrirHoja();
    await escribirDatos();
    await userEvent.click(screen.getByRole("radio", { name: "Tarde" }));
    elegirDia("2026-12-23");

    await tocar(BOTON);
    const mandando = await screen.findByRole("button", { name: "Mandando…" });
    expect(mandando).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Tarde" })).toBeDisabled();
    expect(campoDia()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Ver o dar de baja mis pedidos" })).toBeDisabled();
    await userEvent.click(mandando);
    fireEvent.submit(mandando.closest("form")!);
    await sigueAbierta();
    expect(b.cuantas(CODIGOS)).toBe(1);
    await codigos.soltar(CODIGO_ENVIADO);

    const codigo = await screen.findByLabelText("Código de 6 números");
    await waitFor(() => expect(codigo).toHaveFocus());
    expect(hoja()).toHaveTextContent("Quedás en la lista cuando confirmás.");
    expect(screen.getByRole("button", { name: BOTON })).toBeDisabled();
    await userEvent.type(codigo, "123456");
    const anotando = await screen.findByRole("button", { name: "Anotando…" });
    await anotar.llego;
    expect(anotando).toBeDisabled();
    expect(codigo).toHaveAttribute("readonly");
    fireEvent.submit(anotando.closest("form")!);
    await sigueAbierta();
    expect(b.cuantas(ANOTAR)).toBe(1);
    anotado = true;
    await anotar.soltar(ANOTADO);

    const listo = await screen.findByText("Listo. Quedaste en la lista de espera.");
    expect(listo.closest("[role=status]")).toHaveFocus();
    expect(listo.closest("[role=status]")).toHaveTextContent("Si se libera un lugar, el local puede escribirte. El turno no se reserva solo.");
    expect(await screen.findByText("miércoles 23 de diciembre · Tarde")).toBeInTheDocument();
    expect(cuerpos(b, ANOTAR)).toEqual([
      {
        servicio_id: IDS.color,
        profesional_id: IDS.lucia,
        dia: "2026-12-23",
        franja: "tarde",
        nombre: "Ana Pérez",
        telefono: expect.stringMatching(/^\+54/),
        acepta_politica: true,
        version_politica: expect.any(String),
      },
    ]);
    expect(within(hoja()).getByRole("button", { name: "Cerrar" })).toBeEnabled();
  });

  it("si el código no sale se queda en los datos con el aviso", async () => {
    backend({ [CODIGOS]: [errorDePrueba(500, "error_interno")] });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos mandar el código. Probá de nuevo.");
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("un código mal escrito se marca, y «Cambiar email» vuelve a los datos con el foco en el email", async () => {
    const b = backend({ [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [errorDePrueba(401, "codigo_invalido")] });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "000000");
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese código no es.");
    await tocar("Cambiar email");
    expect(screen.getByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
    expect(screen.getByLabelText("Email")).toHaveFocus();
    expect(b.cuantas(ANOTAR)).toBe(0);
  });

  it("si el pedido falla después del código, queda con la sesión abierta para reintentar", async () => {
    const b = backend({
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [ANOTAR]: [errorDePrueba(503, "no_disponible_temporal"), { cuerpo: pedido() }],
    });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos confirmar si quedaste en la lista.");
    expect(hoja()).toHaveTextContent("ana@ejemplo.com");
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
    await tocar("Reintentar");
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    const [primero, segundo] = cuerpos(b, ANOTAR);
    expect(segundo).toEqual(primero);
  });

  it("al volver del código, la hoja conserva el día y la franja elegidos", async () => {
    backend({ [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [ANOTAR]: [errorDePrueba(503, "no_disponible_temporal")] });
    await abrirHoja();
    elegirDia("2026-12-23");
    await userEvent.click(screen.getByRole("radio", { name: "Tarde" }));
    await escribirDatos();
    await tocar(BOTON);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    await screen.findByRole("alert");
    expect(campoDia()).toHaveValue("2026-12-23");
    expect(screen.getByRole("radio", { name: "Tarde" })).toBeChecked();
  });

  it("al reabrirla sin poder leer sus datos, el pedido sale con lo que había escrito", async () => {
    let sesiones = 0;
    const b = backend({
      [SESION]: () => (sesiones++ === 0 ? SIN_SESION : CON_SESION),
      [MIS_DATOS]: [errorDePrueba(500, "error_interno")],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [ANOTAR]: [errorDePrueba(503, "no_disponible_temporal"), { cuerpo: pedido() }],
    });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    await screen.findByRole("button", { name: "Reintentar" });
    await tocar("Cerrar");
    await tocar(ENTRADA);
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    const [primero, segundo] = cuerpos(b, ANOTAR);
    expect(segundo).toEqual(primero);
  });
});

describe("con sesión", () => {
  it("anota con un toque: segundo toque sin efecto y hoja bloqueada mientras espera", async () => {
    const anotar = retenida();
    const b = conSesion({ [ANOTAR]: anotar.manejar });
    await abrirHoja();
    expect(await screen.findByText("Ana Pérez")).toBeInTheDocument();
    const boton = screen.getByRole("button", { name: BOTON });
    fireEvent.click(boton);
    fireEvent.click(boton);
    await anotar.llego;
    expect(boton).toBeDisabled();
    expect(boton).toHaveTextContent("Anotando…");
    expect(screen.getByRole("button", { name: "No soy Ana" })).toBeDisabled();
    await sigueAbierta();
    expect(b.cuantas(ANOTAR)).toBe(1);
    await anotar.soltar(ANOTADO);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    expect(cuerpos(b, ANOTAR)[0]).toMatchObject({ dia: "2026-12-18", franja: "manana", nombre: null, telefono: null, acepta_politica: false, version_politica: null });
  });

  it("con «cualquiera» no manda profesional", async () => {
    const b = conSesion({ [ANOTAR]: [ANOTADO] });
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
      </MemoryRouter>,
    );
    await screen.findByRole("button", { name: "Hora: 10:00" });
    await tocar(ENTRADA);
    expect(hoja()).toHaveTextContent("Corte de pelo con cualquiera");
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    expect(cuerpos(b, ANOTAR)[0]).toMatchObject({ servicio_id: IDS.corte, profesional_id: null });
  });

  it.each([
    ["sin conexión", null],
    ["un 500", errorDePrueba(500, "error_interno")],
  ])("ante %s no afirma que no se hizo y el reintento repite el mismo pedido", async (_, respuesta) => {
    const primera = retenida();
    let n = 0;
    const b = conSesion({ [ANOTAR]: () => (n++ === 0 ? primera.manejar() : { cuerpo: pedido() }) });
    await abrirHoja();
    await tocar(BOTON);
    if (respuesta === null) await primera.fallar();
    else await primera.soltar(respuesta);
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos confirmar si quedaste en la lista. Reintentá: no se va a anotar dos veces.");
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
    await tocar("Reintentar");
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    const [a, z] = cuerpos(b, ANOTAR);
    expect(z).toEqual(a);
  });

  it("si el servidor no contesta a tiempo, tampoco", async () => {
    acortarTiempoMaximo();
    conSesion({ [ANOTAR]: SIN_RESPUESTA });
    await abrirHoja();
    await tocar(BOTON);
    expect(await screen.findByText(/No pudimos confirmar si quedaste en la lista/)).toHaveAttribute("role", "alert");
  });

  it.each([
    [errorDePrueba(409, "tope_de_pedidos_activos"), "Mensaje del servidor."],
    [errorDePrueba(429, "demasiados_pedidos", { "Retry-After": "120" }), "Hiciste demasiados pedidos. Probá de nuevo en 2 minutos."],
    [errorDePrueba(404, "no_encontrado"), "Ese servicio o profesional ya no está disponible."],
    [errorDePrueba(403, "origen_no_permitido"), "No pudimos enviar el pedido desde esta dirección."],
    [errorDePrueba(422, "parametros_invalidos"), "No pudimos anotarte. Probá de nuevo en unos instantes."],
  ])("muestra el rechazo %#", async (respuesta, texto) => {
    conSesion({ [ANOTAR]: [respuesta] });
    await abrirHoja();
    await tocar(BOTON);
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    expect(screen.getByRole("button", { name: BOTON })).toBeEnabled();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("la fecha fuera de rango se marca en el día con el mensaje del servidor", async () => {
    conSesion({ [ANOTAR]: [errorDePrueba(422, "fecha_fuera_de_rango")] });
    await abrirHoja();
    await tocar(BOTON);
    expect(await screen.findByRole("alert")).toHaveTextContent("Mensaje del servidor.");
    expect(campoDia()).toHaveAccessibleDescription("Mensaje del servidor.");
    await waitFor(() => expect(campoDia()).toHaveFocus());
  });

  it("la política que cambió pide recargar", async () => {
    conSesion({ [ANOTAR]: [errorDePrueba(409, "politica_desactualizada")] });
    await abrirHoja();
    await tocar(BOTON);
    expect(await screen.findByRole("alert")).toHaveTextContent("La política de privacidad cambió mientras te anotabas.");
    expect(screen.getByRole("button", { name: "Recargar la página" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: BOTON })).not.toBeInTheDocument();
  });

  it("si faltan datos de la ficha los pide, con el foco en el que no sirve", async () => {
    const b = conSesion({ [ANOTAR]: [errorDePrueba(422, "telefono_invalido"), ANOTADO] });
    await abrirHoja();
    await tocar(BOTON);
    await waitFor(() => expect(screen.getByLabelText("WhatsApp")).toHaveFocus());
    expect(screen.getAllByRole("alert").map((a) => a.textContent)).toContain("El teléfono no es válido. Revisalo.");
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Nombre"), "Ana");
    await userEvent.type(screen.getByLabelText("WhatsApp"), "11 5550-0101");
    await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    expect(cuerpos(b, ANOTAR)[1]).toMatchObject({ nombre: "Ana", acepta_politica: true });
  });

  it("si falta aceptar la política pide solo la casilla", async () => {
    conSesion({ [ANOTAR]: [errorDePrueba(422, "consentimiento_requerido"), ANOTADO] });
    await abrirHoja();
    await tocar(BOTON);
    const casilla = await screen.findByRole("checkbox", { name: /política de privacidad/ });
    await waitFor(() => expect(casilla).toHaveFocus());
    expect(screen.queryByLabelText("Nombre")).not.toBeInTheDocument();
    await userEvent.click(casilla);
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
  });

  it("si la sesión venció vuelve a los datos y lo dice", async () => {
    conSesion({ [ANOTAR]: [SIN_SESION] });
    await abrirHoja();
    await tocar(BOTON);
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Pedí un código nuevo para anotarte.");
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
  });

  it("«No soy» cierra la sesión sin duplicar el pedido y saca la lista; si falla, lo dice", async () => {
    const cerrar = retenida();
    let n = 0;
    const b = conSesion({
      [CERRAR]: () => (n++ === 0 ? cerrar.manejar() : { cuerpo: { estado: "sesion_cerrada" } }),
      [LISTA]: [lista(pedido())],
    });
    await abrirHoja();
    const boton = await screen.findByRole("button", { name: "No soy Ana" });
    fireEvent.click(boton);
    fireEvent.click(boton);
    await cerrar.llego;
    await sigueAbierta();
    expect(b.cuantas(CERRAR)).toBe(1);
    await cerrar.soltar(errorDePrueba(500, "error_interno"));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cerrar la sesión.");
    await tocar("No soy Ana");
    expect(await screen.findByLabelText("Email")).toHaveValue("");
    expect(screen.queryByRole("region", { name: "Tus pedidos en la lista" })).not.toBeInTheDocument();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });
});

describe("pedidos activos y su baja", () => {
  const region = () => screen.getByRole("region", { name: "Tus pedidos en la lista" });
  const NOMBRE_BAJA = "Dar de baja el pedido del miércoles 23 de diciembre · Tarde, Color";

  it("cargando, y vacío", async () => {
    const primera = retenida();
    conSesion({ [LISTA]: primera.manejar });
    await abrirHoja();
    await screen.findByText("Cargando tus pedidos…");
    expectCargando("Cargando tus pedidos…", 2);
    await primera.soltar(lista());
    expect(await screen.findByText("No te quedan pedidos.")).toBeInTheDocument();
  });

  it("si no carga lo dice y deja reintentar, sin perder el foco", async () => {
    conSesion({ [LISTA]: [errorDePrueba(500, "error_interno"), lista(pedido({ profesional: null, profesional_id: null }))] });
    await abrirHoja();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cargar tus pedidos.");
    await tocar("Reintentar");
    expect(await screen.findByText("Color con cualquiera")).toBeInTheDocument();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("si la sesión venció al cargar, vuelve a los datos", async () => {
    conSesion({ [LISTA]: [SIN_SESION] });
    await abrirHoja();
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Pedí un código nuevo.");
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
  });

  it("da de baja con la hoja bloqueada, sin repetir, y deja el foco en el título de la lista", async () => {
    const borrar = retenida();
    let borrado = false;
    const b = conSesion({ [BORRAR]: borrar.manejar, [LISTA]: () => (borrado ? lista() : lista(pedido())) });
    await abrirHoja();
    const boton = await screen.findByRole("button", { name: NOMBRE_BAJA });
    expect(boton).toHaveTextContent("Dar de baja");
    fireEvent.click(boton);
    fireEvent.click(boton);
    await borrar.llego;
    expect(boton).toHaveTextContent("Dando de baja…");
    expect(boton).toBeDisabled();
    expect(screen.getByRole("button", { name: BOTON })).toBeDisabled();
    expect(screen.getByRole("button", { name: BOTON })).toHaveTextContent(BOTON);
    await sigueAbierta();
    expect(b.cuantas(BORRAR)).toBe(1);
    borrado = true;
    await borrar.soltar({ status: 204 });
    expect(await screen.findByText("Listo, lo diste de baja.")).toHaveAttribute("role", "status");
    // El título recibió el foco por código: las reglas que lo alcanzan lo dejan sin recuadro.
    const enfocado = screen.getByRole("heading", { name: "Tus pedidos en la lista" });
    await waitFor(() => expect(enfocado).toHaveFocus());
    const contornos = [...readFileSync(join(import.meta.dirname, "espera.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}@]+)\{([^{}]*)\}/g)]
      .filter(([, selector]) => enfocado.matches(selector!.trim()))
      .flatMap(([, , cuerpo]) => [...cuerpo!.matchAll(/(?<![-\w])outline:\s*([^;}]+)/g)].map((m) => m[1]!.trim()));
    expect(contornos).toEqual(["none"]);
    expect(screen.getByText("No te quedan pedidos.")).toBeInTheDocument();
    expect(within(region()).getByRole("heading", { name: "Tus pedidos en la lista" })).toHaveFocus();
  });

  it("al dar de baja el recién anotado, vuelve a ofrecer anotarse", async () => {
    let borrado = false;
    conSesion({
      [ANOTAR]: [ANOTADO],
      [BORRAR]: () => {
        borrado = true;
        return { status: 204 };
      },
      [LISTA]: () => (borrado ? lista() : lista(pedido())),
    });
    await abrirHoja();
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    await tocar(NOMBRE_BAJA);
    expect(await screen.findByRole("button", { name: BOTON })).toBeEnabled();
    expect(screen.queryByText("Listo. Quedaste en la lista de espera.")).not.toBeInTheDocument();
  });

  it("uno que ya estaba cerrado (404) sale de la lista", async () => {
    let n = 0;
    conSesion({ [BORRAR]: [errorDePrueba(404, "no_encontrado")], [LISTA]: () => (n++ === 0 ? lista(pedido()) : lista()) });
    await abrirHoja();
    await tocar(NOMBRE_BAJA);
    expect(await screen.findByText("Ese pedido ya no estaba activo.")).toBeInTheDocument();
    expect(screen.getByText("No te quedan pedidos.")).toBeInTheDocument();
  });

  it.each([
    [errorDePrueba(429, "demasiados_pedidos"), "Hiciste demasiados pedidos."],
    [errorDePrueba(403, "origen_no_permitido"), "No pudimos dar de baja el pedido."],
  ])("si la baja falla (%#) lo dice y vuelve a consultar la lista", async (respuesta, texto) => {
    const b = conSesion({ [BORRAR]: [respuesta], [LISTA]: [lista(pedido())] });
    await abrirHoja();
    await tocar(NOMBRE_BAJA);
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    await waitFor(() => expect(b.cuantas(LISTA)).toBe(2));
    expect(screen.getByRole("button", { name: NOMBRE_BAJA })).toBeEnabled();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("si no se sabe si la baja se hizo, solo ofrece ver cómo quedó y después muestra la lista", async () => {
    let lecturas = 0;
    const b = conSesion({ [BORRAR]: [errorDePrueba(500, "error_interno")], [LISTA]: () => (++lecturas === 2 ? errorDePrueba(500, "error_interno") : lista(pedido())) });
    await abrirHoja();
    await tocar(NOMBRE_BAJA);
    expect(await screen.findByRole("heading", { name: "No sabemos si tu baja quedó guardada." })).toHaveFocus();
    expect(screen.queryByRole("button", { name: NOMBRE_BAJA })).not.toBeInTheDocument();
    await tocar("Ver cómo quedó");
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    await tocar("Ver cómo quedó");
    expect(await screen.findByRole("button", { name: NOMBRE_BAJA })).toBeEnabled();
    await waitFor(() => expect(hoja()).toContainElement(document.activeElement as HTMLElement));
    expect(b.cuantas(BORRAR)).toBe(1);
  });

  it("si la sesión venció al dar de baja, vuelve a los datos", async () => {
    conSesion({ [BORRAR]: [SIN_SESION], [LISTA]: [lista(pedido())] });
    await abrirHoja();
    await tocar(NOMBRE_BAJA);
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció.");
    expect(screen.queryByRole("button", { name: NOMBRE_BAJA })).not.toBeInTheDocument();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("si la sesión vence después de anotarse con el código, vuelve a los datos", async () => {
    backend({ [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [ANOTAR]: [ANOTADO], [BORRAR]: [SIN_SESION], [LISTA]: [lista(pedido())] });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    await tocar(NOMBRE_BAJA);
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció.");
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.queryByLabelText("Código de 6 números")).not.toBeInTheDocument();
    expect(screen.queryByText("Listo. Quedaste en la lista de espera.")).not.toBeInTheDocument();
  });

  it("una lista pedida antes de anotarse y que llega tarde no pisa lo nuevo", async () => {
    const vieja = retenida();
    let n = 0;
    conSesion({ [ANOTAR]: [ANOTADO], [LISTA]: () => (n++ === 0 ? vieja.manejar() : lista(pedido())) });
    await abrirHoja();
    await screen.findByText("Cargando tus pedidos…");
    await tocar(BOTON);
    expect(await screen.findByText("miércoles 23 de diciembre · Tarde")).toBeInTheDocument();
    await vieja.soltar(lista());
    await asentar();
    expect(screen.getByText("miércoles 23 de diciembre · Tarde")).toBeInTheDocument();
    expect(screen.queryByText("No te quedan pedidos.")).not.toBeInTheDocument();
  });

  it("sin sesión se ingresa desde la misma hoja para verlos, sin cerrarse con el pedido en vuelo", async () => {
    const codigos = retenida();
    backend({ [CODIGOS]: codigos.manejar, [INICIAR]: [SESION_INICIADA], [SESION]: [SIN_SESION, CON_SESION], [MIS_DATOS]: [FICHA], [LISTA]: [lista(pedido())] });
    await abrirHoja();
    await tocar("Ver o dar de baja mis pedidos");
    expect(screen.getByLabelText("Email")).toHaveFocus();
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await tocar("Mandame el código");
    await codigos.llego;
    expect(await screen.findByRole("button", { name: "Mandando…" })).toBeDisabled();
    await sigueAbierta();
    await codigos.soltar(CODIGO_ENVIADO);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    expect(await screen.findByRole("button", { name: NOMBRE_BAJA })).toBeEnabled();
    expect(within(hoja()).getByRole("button", { name: "Cerrar" })).toBeEnabled();
    expect(hoja()).toContainElement(document.activeElement as HTMLElement);
  });

  it("desde el ingreso se puede volver a anotarse", async () => {
    backend();
    await abrirHoja();
    await tocar("Ver o dar de baja mis pedidos");
    await tocar("Volver");
    expect(screen.getByRole("button", { name: BOTON })).toBeInTheDocument();
  });
});

describe("vence la sesión y entra otra persona", () => {
  const DE_ANA = "miércoles 23 de diciembre · Tarde";
  const NOMBRE_BAJA = `Dar de baja el pedido del ${DE_ANA}, Color`;
  const DE_BETO = pedido({ id: "e2f3a4b5-6c7d-4e8f-9012-b2c3d4e5f6a7", dia: "2027-01-08", franja: "manana" });
  const FICHA_DE_BETO: RespuestaFalsa = {
    cuerpo: { nombre: "Beto Gómez", telefono: "+5491155500202", email: "beto@ejemplo.com", canales: [], politica: null, lista_espera: [] },
  };

  /** Nada de Ana: ni sus pedidos, ni sus datos, ni su resultado. */
  function sinRastrosDeAna() {
    expect(screen.queryByText(DE_ANA)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: NOMBRE_BAJA })).not.toBeInTheDocument();
    expect(hoja().textContent).not.toMatch(/Ana Pérez|ana@ejemplo|Ana@Ejemplo|5500101|No soy Ana|Listo/);
    for (const campo of hoja().querySelectorAll<HTMLInputElement>('input[type="text"], input[type="tel"], input[type="email"]')) {
      expect(campo.value).not.toMatch(/Ana|5550-0101/i);
    }
  }

  it.each(["el alta", "la baja"])("por el 401 de %s: con la lista nueva retenida y fallando no aparece nada de antes", async (origen) => {
    const nueva = retenida();
    let listas = 0;
    backend({
      [SESION]: [CON_SESION],
      [MIS_DATOS]: [FICHA, FICHA_DE_BETO],
      [ANOTAR]: origen === "el alta" ? [SIN_SESION, { status: 201, cuerpo: DE_BETO }] : [{ status: 201, cuerpo: DE_BETO }],
      [BORRAR]: [SIN_SESION],
      [LISTA]: () => (listas++ === 0 ? lista(pedido()) : listas === 2 ? nueva.manejar() : { status: 500, cuerpo: {} }),
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    await abrirHoja();
    await screen.findByRole("button", { name: NOMBRE_BAJA });
    await tocar(origen === "el alta" ? BOTON : NOMBRE_BAJA);
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció.");
    sinRastrosDeAna();
    expect(screen.getByLabelText("Email")).toHaveValue("");

    await tocar("Ver o dar de baja mis pedidos");
    await userEvent.type(screen.getByLabelText("Email"), "beto@ejemplo.com");
    await tocar("Mandame el código");
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    await screen.findByText("Beto Gómez");
    await nueva.llego;
    expectCargando("Cargando tus pedidos…", 2);
    sinRastrosDeAna();

    await nueva.soltar({ status: 500, cuerpo: {} });
    expect(await screen.findByText("No pudimos cargar tus pedidos.")).toBeInTheDocument();
    sinRastrosDeAna();

    // Anotarse no suma su pedido a una lista ajena.
    await tocar(BOTON);
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    await asentar();
    expect(screen.queryByText(DE_ANA)).not.toBeInTheDocument();
  });

  it("entrando desde el formulario con otro email, con la lista nueva fallando no se ve la anterior", async () => {
    let listas = 0;
    let altas = 0;
    backend({
      [SESION]: [CON_SESION],
      [MIS_DATOS]: [FICHA],
      [ANOTAR]: () => (altas++ === 0 ? SIN_SESION : { status: 201, cuerpo: DE_BETO }),
      [LISTA]: () => (listas++ === 0 ? lista(pedido()) : { status: 500, cuerpo: {} }),
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    await abrirHoja();
    await screen.findByRole("button", { name: NOMBRE_BAJA });
    await tocar(BOTON);
    await screen.findByLabelText("Email");
    await userEvent.type(screen.getByLabelText("Nombre"), "Beto Gómez");
    await userEvent.type(screen.getByLabelText("WhatsApp"), "11 5550-0202");
    await userEvent.type(screen.getByLabelText("Email"), "beto@ejemplo.com");
    await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
    await tocar(BOTON);
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    await screen.findByText("Listo. Quedaste en la lista de espera.");
    expect(await screen.findByText("No pudimos cargar tus pedidos.")).toBeInTheDocument();
    expect(screen.queryByText(DE_ANA)).not.toBeInTheDocument();
  });

  it.each([
    ["el alta", BOTON],
    ["la baja", NOMBRE_BAJA],
  ])("la respuesta de %s que llega después de vencida la sesión no la revive", async (origen, boton) => {
    const lenta = retenida();
    const vence = retenida();
    conSesion({
      [LISTA]: origen === "el alta" ? vence.manejar : [lista(pedido())],
      [ANOTAR]: lenta.manejar,
      [BORRAR]: lenta.manejar,
    });
    await abrirHoja();
    if (origen === "el alta") {
      await tocar(boton);
      await lenta.llego;
      await vence.soltar(SIN_SESION);
    } else {
      await tocar(boton);
      await lenta.llego;
      // Con la baja en vuelo, la sesión vence en otra consulta: el alta está deshabilitada y solo queda la respuesta.
      await lenta.soltar(SIN_SESION);
    }
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció.");
    if (origen === "el alta") await lenta.soltar(ANOTADO);
    await asentar();
    sinRastrosDeAna();
    expect(screen.getByLabelText("Email")).toHaveValue("");
    expect(screen.getByRole("button", { name: BOTON })).toBeEnabled();
  });

  it("«No soy» tampoco deja datos ni resultado", async () => {
    conSesion({ [ANOTAR]: [ANOTADO], [LISTA]: [lista(pedido())], [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }] });
    await abrirHoja();
    await tocar("No soy Ana");
    await screen.findByLabelText("Email");
    sinRastrosDeAna();
  });
});

describe("reenvío del código y confirmación del ingreso", () => {
  it("«Reenviar en {s} s», el reenvío retenido con la hoja bloqueada y «Listo, va otro.»", async () => {
    const segundo = retenida();
    let n = 0;
    const b = backend({ [CODIGOS]: () => (n++ === 0 ? CODIGO_ENVIADO : segundo.manejar()) });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    await screen.findByLabelText("Código de 6 números");
    expect(screen.getByText("Reenviar en 30 s")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reenviar código" })).not.toBeInTheDocument();
    vi.setSystemTime(new Date(AHORA.getTime() + 31_000));
    const reenviar = await screen.findByRole("button", { name: "Reenviar código" });
    fireEvent.click(reenviar);
    fireEvent.click(reenviar);
    await segundo.llego;
    expect(reenviar).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Anotando…" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cambiar email" })).toBeDisabled();
    await sigueAbierta();
    expect(b.cuantas(CODIGOS)).toBe(2);
    await segundo.soltar(CODIGO_ENVIADO);
    expect(await screen.findByText("Listo, va otro.")).toHaveAttribute("role", "status");
    expect(screen.getByText("Reenviar en 30 s")).toBeInTheDocument();
    expect(screen.getByLabelText("Código de 6 números")).toHaveFocus();
  });

  it("si el reenvío falla lo dice y la hoja se puede cerrar", async () => {
    backend({ [CODIGOS]: [CODIGO_ENVIADO, errorDePrueba(500, "error_interno")] });
    await abrirHoja();
    await escribirDatos();
    await tocar(BOTON);
    await screen.findByLabelText("Código de 6 números");
    vi.setSystemTime(new Date(AHORA.getTime() + 31_000));
    await tocar("Reenviar código");
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos mandar el código.");
    expect(within(hoja()).getByRole("button", { name: "Cerrar" })).toBeEnabled();
  });

  it("«Confirmando…» del ingreso, retenido: botones deshabilitados, hoja bloqueada y sin reenviar", async () => {
    const canje = retenida();
    const b = backend({ [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: canje.manejar });
    await abrirHoja();
    await tocar("Ver o dar de baja mis pedidos");
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await tocar("Mandame el código");
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    await canje.llego;
    const confirmando = screen.getByRole("button", { name: "Confirmando…" });
    expect(confirmando).toBeDisabled();
    expect(screen.getByRole("button", { name: "Pedir un código nuevo" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Volver" })).toBeDisabled();
    fireEvent.submit(confirmando.closest("form")!);
    await sigueAbierta();
    expect(b.cuantas(INICIAR)).toBe(1);
    await canje.soltar(errorDePrueba(401, "codigo_invalido"));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    // La hoja se entera del fin del envío un render después que el formulario.
    await waitFor(() => expect(within(hoja()).getByRole("button", { name: "Cerrar" })).toBeEnabled());
  });
});
