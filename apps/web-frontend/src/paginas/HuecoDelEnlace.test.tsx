import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, useLocation } from "react-router-dom";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { simularTitulos } from "../compartido/ui/medidasSimuladas";
import type { Esquemas } from "../api/tipos";
import { VERSION_POLITICA } from "../politica";
import { acortarTiempoMaximo, asentar, errorDePrueba, instalarBackend, negocioDePrueba, retenida, SIN_RESPUESTA, type RespuestaFalsa } from "../test/falsoBackend";
import { calculado, escribirHoja } from "../test/estilos";

const SLUG = "barberia-del-centro";
const TOKEN = "hueco_Abc-123";
const NEGOCIO = `GET /negocios/${SLUG}`;
const VER = `POST /negocios/${SLUG}/aviso-hueco`;
const TOMAR = `${VER}/confirmar`;
const SESION = `GET /negocios/${SLUG}/sesion`;
const INGRESAR = `POST /negocios/${SLUG}/sesion`;
const CERRAR = `POST /negocios/${SLUG}/sesion/cerrar`;
const CODIGOS = `POST /negocios/${SLUG}/codigos`;
const DATOS = `GET /negocios/${SLUG}/mis-datos`;
const TURNOS = `GET /negocios/${SLUG}/mis-turnos`;

const HUECO: Esquemas["HuecoOfrecidoOut"] = {
  negocio: "Barbería del Centro",
  servicio: "Corte de pelo",
  profesional: "Ana",
  inicio: "2026-12-31T15:00:00-03:00",
  fin: "2026-12-31T15:30:00-03:00",
};
const RESERVA: Esquemas["ReservaOut"] = {
  id: "c4d5e6f7-0a1b-4c2d-8e3f-a1b2c3d4e5f6",
  estado: "confirmed",
  servicio: "Corte de pelo",
  profesional: "Ana",
  inicio: HUECO.inicio,
  fin: HUECO.fin,
  vence_en: null,
};
const PROPIO = { ...RESERVA, codigo: "K7M4", inicio_propuesto: null, fin_propuesto: null, cambio_vence_en: null, resultado_cambio: null };

const CON_SESION: RespuestaFalsa = { cuerpo: { autenticada: true, email_enmascarado: "m***@correo.com" } };
const FICHA: RespuestaFalsa = { cuerpo: { nombre: "Marta Pérez", telefono: "+5493415551234", email: "marta@correo.com", canales: [], politica: null, lista_espera: [] } };
const TOMADO: RespuestaFalsa = { status: 201, cuerpo: RESERVA };
const CAIDA = () => Promise.reject(new TypeError("Failed to fetch"));
const error = errorDePrueba;

type Rutas = Parameters<typeof instalarBackend>[0];
const backend = (rutas: Rutas = {}) =>
  instalarBackend({
    [NEGOCIO]: [{ cuerpo: negocioDePrueba() }],
    [VER]: [{ cuerpo: HUECO }],
    [SESION]: [CON_SESION],
    [DATOS]: [FICHA],
    [TURNOS]: [{ cuerpo: { turnos: [], cancelados: [] } }],
    [TOMAR]: [TOMADO],
    ...rutas,
  });
const sinSesion = (rutas: Rutas = {}) =>
  backend({
    [SESION]: [error(401, "sesion_invalida"), CON_SESION],
    [CODIGOS]: [{ cuerpo: { vigencia_minutos: 10 } }],
    [INGRESAR]: [{ cuerpo: { autenticada: true } }],
    ...rutas,
  });

function Ubicacion() {
  const u = useLocation();
  return (
    <p data-testid="ubicacion">
      {u.pathname}|{u.search}|{u.hash}|{JSON.stringify(u.state)}
    </p>
  );
}

function abrir(entrada: string = `/${SLUG}/hueco#${TOKEN}`) {
  return render(
    <MemoryRouter initialEntries={[entrada]}>
      <App />
      <Ubicacion />
      <Link to={`/${SLUG}/hueco#otro-token`}>otro enlace</Link>
    </MemoryRouter>,
  );
}

const titulo = (nombre: string) => screen.findByRole("heading", { level: 2, name: nombre });
const boton = (nombre: string) => screen.findByRole("button", { name: nombre });
const tocar = async (nombre: string) => userEvent.click(await boton(nombre));
const enlaceA = (nombre: string) => screen.getByRole("link", { name: nombre });
const sinConfirmar = () => expect(screen.queryByRole("button", { name: /Confirmar turno|Reintentar/ })).not.toBeInTheDocument();

const ingresar = () => ingresarCon("marta@correo.com");

async function ingresarCon(email: string) {
  await userEvent.type(await screen.findByLabelText("Email"), email);
  await tocar("Mandame el código");
  await userEvent.type(await screen.findByRole("textbox"), "123456");
}

afterEach(() => {
  vi.restoreAllMocks();
  delete window.turnstile;
  document.title = "";
});

describe("/<slug>/hueco: el token", () => {
  it("viaja solo en el cuerpo: sale de la dirección, queda en el historial y no en el título ni en el navegador", async () => {
    const b = backend();
    abrir();
    await tocar("Confirmar turno");
    await titulo("Listo, Marta.");
    expect(b.llamadas.find((l) => l.clave === VER)!.cuerpo).toEqual({ token: TOKEN });
    expect(b.llamadas.find((l) => l.clave === TOMAR)!.cuerpo).toMatchObject({ token: TOKEN });
    for (const l of b.llamadas) expect(l.url).not.toContain(TOKEN);
    await waitFor(() => expect(screen.getByTestId("ubicacion")).toHaveTextContent(`/${SLUG}/hueco|||{"enlace":"${TOKEN}"}`));
    expect(document.title).toBe("Se liberó un turno — Barbería del Centro");
    expect(window.localStorage.length + window.sessionStorage.length).toBe(0);
    expect(document.querySelector(".pagina-enlace")!.innerHTML).not.toContain(TOKEN);
  });

  it("sin token no pide nada y ofrece salidas", async () => {
    const b = backend();
    abrir(`/${SLUG}/hueco`);
    await titulo("Este enlace no funciona.");
    expect(b.cuantas(VER) + b.cuantas(SESION)).toBe(0);
    expect(enlaceA("Elegir otro horario")).toHaveAttribute("href", `/${SLUG}`);
    expect(enlaceA("Ver mis turnos")).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
  });

  it("la respuesta tardía de un enlace no pisa la del que se abrió después", async () => {
    const primera = retenida();
    let pedidos = 0;
    backend({ [VER]: () => (++pedidos === 1 ? primera.manejar() : { cuerpo: { ...HUECO, profesional: "Nueva" } }) });
    abrir();
    await primera.llego;
    await userEvent.click(screen.getByRole("link", { name: "otro enlace" }));
    await titulo("¿Lo querés?");
    await primera.soltar({ cuerpo: { ...HUECO, profesional: "Vieja" } });
    await asentar();
    const talon = screen.getByRole("article", { name: "El horario que se liberó" });
    expect(talon).toHaveTextContent("con Nueva");
    expect(talon).not.toHaveTextContent("Vieja");
  });
  it("el enlace seguido del punto de la frase abre igual, y se manda el token sin el punto", async () => {
    const b = backend({});
    abrir(`/${SLUG}/hueco#${TOKEN}.`);
    await titulo("¿Lo querés?");
    expect(b.llamadas.find((l) => l.clave === VER)!.cuerpo).toEqual({ token: TOKEN });
  });
});

describe("/<slug>/hueco: ver", () => {
  it("cargando lo anuncia; vigente muestra solo lo que da el enlace y la ficha", async () => {
    const carga = retenida();
    backend({ [VER]: carga.manejar });
    abrir();
    const estado = (await screen.findByText("Cargando el horario…")).parentElement!;
    expect(estado).toHaveAttribute("role", "status");
    expect(estado).toHaveAttribute("aria-busy", "true");
    await carga.soltar({ cuerpo: HUECO });
    await titulo("¿Lo querés?");
    const talon = screen.getByRole("article", { name: "El horario que se liberó" });
    for (const texto of ["Hueco libre", "15:00", "jueves", "Corte de pelo con Ana · 30 min"]) expect(talon).toHaveTextContent(texto);
    expect(talon).not.toHaveTextContent("AGENDADO");
    expect(screen.getByText("Es para el primero que lo pida.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Barbería del Centro");
    expect(screen.getByRole("link", { name: "Mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    expect(screen.getByText("marta@correo.com")).toBeInTheDocument();
    expect(await boton("Confirmar turno")).toBeEnabled();
    expect(screen.getByRole("button", { name: "Reportar este negocio" })).toBeInTheDocument();
  });

  // El servidor responde lo mismo para vencido, ya usado, revocado e inválido.
  it.each(["vencido", "ya usado", "inválido"])("%s: el enlace no funciona, se explica y tiene salida", async () => {
    backend({ [VER]: [error(404, "hueco_no_disponible")] });
    abrir();
    await titulo("Este enlace no funciona.");
    expect(screen.getByText("Puede que haya vencido o que ya se haya usado.")).toBeInTheDocument();
    expect(enlaceA("Elegir otro horario")).toBeInTheDocument();
    expect(enlaceA("Ver mis turnos")).toBeInTheDocument();
    sinConfirmar();
  });

  it.each([
    ["sin red", CAIDA, "Sin conexión. Revisá internet y probá de nuevo."],
    ["tope de intentos", () => error(429, "demasiados_intentos", { "Retry-After": "120" }), "Probaste muchas veces. Probá de nuevo en 2 minutos."],
    ["500", () => error(500, "error_interno"), "No pudimos cargar este horario. Probá de nuevo en unos instantes."],
  ] as const)("%s: lo dice y Reintentar vuelve a pedirlo", async (_n, falla, mensaje) => {
    let pedidos = 0;
    backend({ [VER]: () => (++pedidos === 1 ? falla() : { cuerpo: HUECO }) });
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    await tocar("Reintentar");
    await titulo("¿Lo querés?");
  });

  it("si no se puede revisar la sesión, se reintenta", async () => {
    backend({ [SESION]: [error(500, "error_interno"), CON_SESION] });
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos revisar tu sesión.");
    await tocar("Reintentar");
    expect(await boton("Confirmar turno")).toBeEnabled();
  });
});

describe("/<slug>/hueco: tomar", () => {
  it("sin sesión pide el código por email y con el código lo toma", async () => {
    const b = sinSesion();
    abrir();
    await titulo("¿Lo querés?");
    expect(screen.getByText("Ingresá con el mismo email con el que te anotaste en la lista de espera.")).toBeInTheDocument();
    expect(b.cuantas(TOMAR)).toBe(0);
    await ingresar();
    await titulo("Listo.");
    expect(b.llamadas.find((l) => l.clave === TOMAR)!.cuerpo).toEqual({ token: TOKEN, nombre: null, telefono: null, acepta_politica: false, version_politica: null });
    expect(screen.getByRole("status")).toHaveTextContent("Te enviamos la confirmación a m***@correo.com.");
  });

  it("con la respuesta retenida no se repite y el foco no queda en la página; tomado, no ofrece confirmar", async () => {
    const espera = retenida();
    const b = backend({ [TOMAR]: espera.manejar });
    abrir();
    await tocar("Confirmar turno");
    const enVuelo = await boton("Confirmando…");
    expect(enVuelo).toBeDisabled();
    expect(await boton("No soy Marta")).toBeDisabled();
    await userEvent.click(enVuelo);
    await userEvent.keyboard("{Enter}{Escape}");
    expect(b.cuantas(TOMAR)).toBe(1);
    expect(document.activeElement).not.toBe(document.body);
    await espera.soltar(TOMADO);
    const final = await titulo("Listo, Marta.");
    await waitFor(() => expect(final).toHaveFocus());
    expect(screen.getByText("AGENDADO")).toBeInTheDocument();
    expect(enlaceA("Cambiar algo")).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    sinConfirmar();
  });

  it("si el negocio aprueba a mano, queda en espera", async () => {
    backend({ [TOMAR]: [{ status: 201, cuerpo: { ...RESERVA, estado: "pending" } }] });
    abrir();
    await tocar("Confirmar turno");
    await titulo("Falta el OK del local.");
    expect(screen.getByText("EN ESPERA")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Barbería del Centro tiene que confirmarlo. Te avisamos por email.");
  });

  it("ocupado por otro: lo dice, ofrece otro horario y no confirmar", async () => {
    backend({ [TOMAR]: [error(409, "horario_ocupado")] });
    abrir();
    await tocar("Confirmar turno");
    await titulo("Ese horario ya no está libre.");
    expect(screen.getByText("Si ya lo habías confirmado, lo ves en Mis turnos.")).toBeInTheDocument();
    // Sin recuadro de error: el enlace puede abrirse días después.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    expect(enlaceA("Ver mis turnos")).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    expect(enlaceA("Elegir otro horario")).toHaveAttribute("href", `/${SLUG}`);
    sinConfirmar();
  });

  it.each([
    ["vencido mientras miraba", "hueco_no_disponible", 404, "Este enlace no funciona."],
    ["con el horario ya pasado", "horario_pasado", 422, "Ese horario ya no se puede reservar."],
  ])("%s: se explica con salida", async (_n, codigo, estado, nombre) => {
    backend({ [TOMAR]: [error(estado, codigo)] });
    abrir();
    await tocar("Confirmar turno");
    await titulo(nombre);
    expect(enlaceA("Elegir otro horario")).toBeInTheDocument();
    sinConfirmar();
  });

  it("sesión de otro email: lo dice y deja ingresar con otro", async () => {
    const b = backend({ [TOMAR]: [error(403, "hueco_de_otro_email")], [CERRAR]: [{ cuerpo: { cerrada: true } }] });
    abrir();
    await tocar("Confirmar turno");
    expect(await screen.findByRole("alert")).toHaveTextContent("Ingresá con el mismo email con el que te anotaste en la lista de espera.");
    sinConfirmar();
    await tocar("Ingresar con otro email");
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(b.cuantas(CERRAR)).toBe(1);
  });

  it("si no se puede cerrar la sesión, lo dice y sigue pudiendo confirmar", async () => {
    backend({ [CERRAR]: [error(500, "error_interno")] });
    abrir();
    await tocar("No soy Marta");
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cerrar la sesión.");
    expect(await boton("Confirmar turno")).toBeEnabled();
  });

  it("sesión vencida a mitad de camino: pide un código nuevo y después lo toma", async () => {
    sinSesion({ [SESION]: [CON_SESION], [TOMAR]: [error(401, "sesion_invalida"), TOMADO] });
    abrir();
    await tocar("Confirmar turno");
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Pedí un código nuevo para confirmar la reserva.");
    await waitFor(() => expect(document.activeElement).not.toBe(document.body));
    await ingresar();
    await titulo("Listo.");
  });

  it("tope de intentos al confirmar: dice cuánto esperar", async () => {
    backend({ [TOMAR]: [error(429, "demasiados_intentos", { "Retry-After": "120" })] });
    abrir();
    await tocar("Confirmar turno");
    expect(await screen.findByRole("alert")).toHaveTextContent("Probaste muchas veces. Probá de nuevo en 2 minutos.");
    expect(await boton("Reintentar")).toBeEnabled();
  });

  it("tope de turnos activos: lo informa sin ofrecer confirmar", async () => {
    backend({ [TOMAR]: [error(409, "tope_de_turnos_activos")] });
    abrir();
    await tocar("Confirmar turno");
    expect(await screen.findByRole("alert")).toHaveTextContent("Ya tenés el máximo de turnos activos en este negocio.");
    expect(enlaceA("Ver mis turnos")).toBeInTheDocument();
    sinConfirmar();
  });

  const SIN_SABER = "No sabemos si tu turno quedó guardado.";

  it.each([
    ["5xx", () => error(500, "error_interno")],
    ["503", () => error(503, "base_no_disponible")],
    ["sin red", CAIDA],
  ] as const)("%s al confirmar: no ofrece repetir y Ver cómo quedó lleva a Mis turnos", async (_n, falla) => {
    const b = backend({ [TOMAR]: () => falla() });
    abrir();
    await tocar("Confirmar turno");
    expect(await titulo(SIN_SABER)).toHaveFocus();
    sinConfirmar();
    await tocar("Ver cómo quedó");
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Mis turnos" })).toHaveFocus());
    expect(b.cuantas(TOMAR)).toBe(1);
  });

  it.each([
    ["500", 500, "error_interno"],
    ["409", 409, "horario_ocupado"],
  ] as const)("%s y sesión vencida al buscar el turno: dice que no se sabe y no vuelve a confirmar solo", async (_n, estado, codigo) => {
    const b = backend({ [TOMAR]: [error(estado, codigo)], [TURNOS]: [error(401, "sesion_invalida")] });
    abrir();
    await tocar("Confirmar turno");
    await titulo(SIN_SABER);
    await tocar("Ver cómo quedó");
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(b.cuantas(TOMAR)).toBe(1);
  });

  it("sin respuesta a tiempo pero el turno figura: lo muestra tomado, con su código", async () => {
    acortarTiempoMaximo();
    backend({ [TOMAR]: SIN_RESPUESTA, [TURNOS]: [{ cuerpo: { turnos: [PROPIO], cancelados: [] } }] });
    abrir();
    await tocar("Confirmar turno");
    await titulo("Listo, Marta.");
    expect(screen.getByText("Tu turno · K7M4")).toBeInTheDocument();
    sinConfirmar();
  });

  it.each([
    ["datos_requeridos", "Para reservar necesitamos tu nombre y tu teléfono."],
    ["consentimiento_requerido", null],
  ])("%s: completa lo que falta y lo toma", async (codigo, mensaje) => {
    const b = backend({ [TOMAR]: [error(422, codigo), TOMADO] });
    abrir();
    await tocar("Confirmar turno");
    if (mensaje !== null) {
      expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
      await userEvent.type(screen.getByLabelText("Nombre"), "Marta");
      await userEvent.type(screen.getByLabelText("WhatsApp"), "3415551234");
    }
    await userEvent.click(await screen.findByRole("checkbox"));
    await tocar("Confirmar turno");
    await titulo("Listo, Marta.");
    expect(b.llamadas.filter((l) => l.clave === TOMAR).at(-1)!.cuerpo).toMatchObject({ acepta_politica: true, version_politica: VERSION_POLITICA });
  });
});

describe("/<slug>/hueco: nada de la persona anterior", () => {
  const RASTROS = ["Marta", "marta@correo.com", "3415551234", "K7M4"];
  const sinRastros = () => {
    const escrito = [...document.querySelectorAll("input")].map((i) => i.value).join(" ");
    for (const rastro of RASTROS) expect(`${document.body.textContent} ${escrito}`).not.toContain(rastro);
  };

  type Camino = { nombre: string; tomar: RespuestaFalsa; turnos?: RespuestaFalsa; salida?: string };
  it.each<Camino>([
    { nombre: "401 al confirmar", tomar: error(401, "sesion_invalida") },
    { nombre: "Ingresar con otro email", tomar: error(403, "hueco_de_otro_email"), salida: "Ingresar con otro email" },
    { nombre: "No soy Marta", tomar: error(422, "telefono_invalido"), salida: "No soy Marta" },
  ])("$nombre: entra otra persona, con su respuesta retenida y después fallida", async ({ tomar, turnos, salida }) => {
    const deLaOtra = retenida();
    let pedidos = 0;
    const b = sinSesion({
      [SESION]: [CON_SESION, { cuerpo: { autenticada: true, email_enmascarado: "o***@correo.com" } }],
      [TOMAR]: () => {
        pedidos += 1;
        if (pedidos === 1) return error(422, "datos_requeridos");
        return pedidos === 2 ? tomar : deLaOtra.manejar();
      },
      [TURNOS]: [turnos ?? { cuerpo: { turnos: [], cancelados: [] } }],
      [CERRAR]: [{ cuerpo: { cerrada: true } }],
    });
    abrir();
    await tocar("Confirmar turno");
    await userEvent.type(await screen.findByLabelText("Nombre"), "Marta");
    await userEvent.type(screen.getByLabelText("WhatsApp"), "3415551234");
    await userEvent.click(screen.getByRole("checkbox"));
    await tocar("Confirmar turno");
    if (salida !== undefined) await tocar(salida);
    await screen.findByLabelText("Email");
    sinRastros();

    await userEvent.type(screen.getByLabelText("Email"), "otra@correo.com");
    await tocar("Mandame el código");
    await userEvent.type(await screen.findByRole("textbox"), "654321");
    await deLaOtra.llego;
    sinRastros();
    expect(b.llamadas.filter((l) => l.clave === TOMAR).at(-1)!.cuerpo).toEqual({ token: TOKEN, nombre: null, telefono: null, acepta_politica: false, version_politica: null });
    await deLaOtra.soltar(error(422, "datos_requeridos"));
    expect(await screen.findByLabelText("Nombre")).toHaveValue("");
    expect(screen.getByLabelText("WhatsApp")).toHaveValue("");
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    sinRastros();
  });

  it("al vencer la sesión la pantalla se monta de cero, con el mismo horario y el foco en el título", async () => {
    const b = backend({ [TOMAR]: [error(401, "sesion_invalida")] });
    abrir();
    const antes = await titulo("¿Lo querés?");
    await tocar("Confirmar turno");
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció.");
    const despues = await titulo("¿Lo querés?");
    expect(despues).not.toBe(antes);
    await waitFor(() => expect(despues).toHaveFocus());
    expect(screen.getByLabelText("Email")).toHaveValue("");
    expect(screen.getByRole("article", { name: "El horario que se liberó" })).toHaveTextContent("con Ana");
    expect(b.cuantas(VER)).toBe(1);
    expect(b.cuantas(SESION)).toBe(1);
  });

  it("si lo de la otra persona falla con un 500, tampoco aparece nada de la anterior", async () => {
    const deLaOtra = retenida();
    let pedidos = 0;
    sinSesion({ [SESION]: [CON_SESION], [TOMAR]: () => (++pedidos === 1 ? error(401, "sesion_invalida") : deLaOtra.manejar()) });
    abrir();
    await tocar("Confirmar turno");
    await ingresarCon("otra@correo.com");
    await deLaOtra.llego;
    sinRastros();
    await deLaOtra.soltar(error(500, "error_interno"));
    await titulo("No sabemos si tu turno quedó guardado.");
    sinRastros();
  });
});

describe("/<slug>/hueco: carga y textos de espera", () => {
  it("bloques con la forma final, anunciados y a la vista recién a los 300 ms", async () => {
    const negocio = retenida();
    const hueco = retenida();
    backend({ [NEGOCIO]: negocio.manejar, [VER]: hueco.manejar });
    abrir();
    const primera = (await screen.findByText("Cargando…")).parentElement!;
    expect(primera).toHaveAttribute("aria-busy", "true");
    await negocio.soltar({ cuerpo: negocioDePrueba() });
    const segunda = (await screen.findByText("Cargando el horario…")).parentElement!;
    expect(segunda).toHaveAttribute("aria-busy", "true");
    expect([...segunda.querySelectorAll(".esqueleto")].map((e) => e.className)).toEqual([
      "esqueleto enlace-esqueleto",
      "esqueleto enlace-esqueleto-titulo",
      "esqueleto enlace-esqueleto-boton",
    ]);
    const css = (ruta: string) => readFileSync(join(import.meta.dirname, "..", ruta), "utf8").replace(/\r/g, "");
    for (const hoja of [css("compartido/negocio/negocio.css"), css("paginas/negocio/enlace/enlace.css")]) {
      expect(hoja).toMatch(/aparecer 0s linear 0\.3s backwards/);
      expect(hoja).toMatch(/\.esqueleto \{\n {2}background: var\(--linea\);/);
    }
  });

  it("Mandando… al pedir el código y Confirmando… con el código; al reenviarlo no dice que confirma", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-30T09:00:00-03:00") });
    const pedido = retenida();
    const reenvio = retenida();
    const canje = retenida();
    let pedidos = 0;
    sinSesion({ [CODIGOS]: () => (++pedidos === 1 ? pedido.manejar() : reenvio.manejar()), [INGRESAR]: canje.manejar });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "marta@correo.com");
    await tocar("Mandame el código");
    expect(await boton("Mandando…")).toBeDisabled();
    await pedido.soltar({ cuerpo: { vigencia_minutos: 10 } });
    await screen.findByRole("textbox");
    vi.setSystemTime(new Date("2026-12-30T09:00:31-03:00"));
    await userEvent.click(await screen.findByRole("button", { name: "Reenviar código" }, { timeout: 3000 }));
    expect(await boton("Confirmar turno")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Confirmando…" })).not.toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
    await reenvio.soltar({ cuerpo: { vigencia_minutos: 10 } });
    await screen.findByText("Listo, va otro.");
    await userEvent.type(screen.getByRole("textbox"), "123456");
    expect(await boton("Confirmando…")).toBeDisabled();
    await canje.soltar({ cuerpo: { autenticada: true } });
    await titulo("Listo.");
    vi.useRealTimers();
  });

  it("Confirmando… también con el formulario; mientras se cierra la sesión no dice que confirma", async () => {
    const confirmacion = retenida();
    const cierre = retenida();
    let pedidos = 0;
    backend({ [TOMAR]: () => (++pedidos === 1 ? error(422, "consentimiento_requerido") : confirmacion.manejar()), [CERRAR]: cierre.manejar });
    abrir();
    await tocar("Confirmar turno");
    await userEvent.click(await screen.findByRole("checkbox"));
    await tocar("Confirmar turno");
    expect(await boton("Confirmando…")).toBeDisabled();
    await confirmacion.soltar(error(409, "reserva_no_completada"));
    await tocar("No soy Marta");
    expect(await boton("Confirmar turno")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Confirmando…" })).not.toBeInTheDocument();
    await cierre.soltar({ cuerpo: { cerrada: true } });
    expect(await screen.findByLabelText("Email")).toHaveValue("");
  });
});

describe("/<slug>/hueco: medidas con la raíz de 17 px", () => {
  const hojaDeEstilos = document.createElement("style");
  beforeAll(() => {
    escribirHoja(hojaDeEstilos, ["compartido/ui/tokens.css", "compartido/ui/componentes.css", "estilos.css", "paginas/negocio/reserva/reserva.css", "paginas/negocio/enlace/enlace.css"]
      .map((r) => readFileSync(join(import.meta.dirname, "..", r), "utf8"))
      .join("\n"));
    document.head.append(hojaDeEstilos);
  });
  afterAll(() => hojaDeEstilos.remove());

  it("el botón que confirma mide 64 px y lo demás, el alto táctil (2.75 rem: 46,75 px)", async () => {
    backend();
    const vista = abrir();
    expect(getComputedStyle(await boton("Confirmar turno")).minHeight).toBe("64px");
    expect(calculado(await boton("No soy Marta"), "min-height")).toBe("46.75px");
    expect(getComputedStyle(document.documentElement).getPropertyValue("--ui-alto").trim()).toBe("2.75rem");
    vista.unmount();
    abrir(`/${SLUG}/hueco`);
    await titulo("Este enlace no funciona.");
    expect(calculado(enlaceA("Ver mis turnos"), "min-height")).toBe("46.75px");
    expect(getComputedStyle(enlaceA("Elegir otro horario")).minHeight).toBe("64px");
  });
});

it("el 'Listo, {nombre}.' del hueco tomado achica la letra si el nombre es largo", async () => {
  simularTitulos();
  backend({ [TOMAR]: [TOMADO] });
  abrir();
  await tocar("Confirmar turno");
  expect((await titulo("Listo, Marta.")).style.fontSize).toBe("30px");
});
