import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ErrorApi, ErrorRed } from "../api/cliente";
import type { Esquemas } from "../api/tipos";
import { falloAlIngresarCodigo, falloAlPedirCodigo } from "../compartido/acceso/mensajes";
import { mensajeDeErrorDeHorarios } from "../compartido/horarios/errores";
import { mensajeAlCerrarSesion } from "../compartido/mensajesDeError";
import { textoDemasiadosCambios } from "../compartido/turnos";
import { asentar, errorDePrueba, huecosDePrueba, instalarBackend, negocioConEquipo, retenida, type RespuestaFalsa } from "../test/falsoBackend";
import { falloAlGuardar, mensajeAlBorrar, mensajeAlVer } from "./misDatos/mensajes";
import { falloDeTurno, mensajeAlListar } from "./misTurnos/mensajes";
import { MoverTurno } from "./misTurnos/MoverTurno";
import { calculado, escribirHoja, fondo } from "../test/estilos";

/** Turno desde el enlace, Mis turnos y Mis datos: esperas, cierres, logo, área táctil y textos. */

const SLUG = "barberia-del-centro";
const BASE = `/negocios/${SLUG}`;
const NEGOCIO = `GET ${BASE}`;
const MIS_TURNOS = `GET ${BASE}/mis-turnos`;
const VER_DATOS = `GET ${BASE}/mis-datos`;
const BORRAR = `DELETE ${BASE}/mis-datos`;
const CODIGOS = `POST ${BASE}/codigos`;
const ENLACE = `POST ${BASE}/enlace-turno`;
const ID = "c4d5e6f7-0a1b-4c2d-8e3f-a1b2c3d4e5f6";
const HUECOS = `GET ${BASE}/reservas/${ID}/huecos`;
const MOVER = `POST ${BASE}/reservas/${ID}/mover`;
const LOGO = "https://logo.prueba/logo.png";

const NUEVO = "2026-12-18T10:00:00-03:00";
const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const CAIDA = () => Promise.reject(new TypeError("Failed to fetch"));
const HORARIOS_LIBRES: RespuestaFalsa = { cuerpo: { ...huecosDePrueba([NUEVO]), limite_alcanzado: true, ultima_fecha: "2026-12-18" } };

const turnoPropio: Esquemas["TurnoPropioOut"] = {
  id: ID,
  codigo: "K7M4",
  servicio: "Color",
  profesional: "Lucía Fernández",
  inicio: "2026-12-21T11:00:00-03:00",
  fin: "2026-12-21T12:30:00-03:00",
  estado: "confirmed",
  inicio_propuesto: null,
  fin_propuesto: null,
  cambio_vence_en: null, atendia_antes: null, profesional_atiende: true, resultado_cambio: null,
};
const LISTA: RespuestaFalsa = { cuerpo: { turnos: [turnoPropio], cancelados: [] } };

const turnoDelEnlace: Esquemas["EnlaceTurnoOut"] = {
  negocio: "Barbería del Centro",
  codigo: "K7M4",
  servicio: "Corte de pelo",
  profesional: "Ana",
  inicio: "2026-12-21T15:00:00-03:00",
  fin: "2026-12-21T15:30:00-03:00",
  estado: "confirmed",
  confirmado: false,
  inicio_propuesto: null,
  fin_propuesto: null,
  cambio_vence_en: null, atendia_antes: null, profesional_atiende: true,
  en_plazo: true,
  horas_plazo: 2,
  contacto: null,
};

const DATOS: RespuestaFalsa = {
  cuerpo: { nombre: "Ana Gómez", telefono: "+5493415551234", email: "ana@ejemplo.com", canales: [], politica: null, lista_espera: [] } satisfies Esquemas["MisDatosOut"],
};

type Rutas = Parameters<typeof instalarBackend>[0];
type Pantalla = "turno#tok" | "mis-turnos" | "mis-datos";

function abrir(pantalla: Pantalla, rutas: Rutas = {}, logo: string | null = null) {
  const b = instalarBackend({
    [NEGOCIO]: [{ cuerpo: negocioConEquipo({ logo }) }],
    [ENLACE]: [{ cuerpo: turnoDelEnlace }],
    [MIS_TURNOS]: [LISTA],
    [VER_DATOS]: [DATOS],
    ...rutas,
  });
  render(
    <MemoryRouter initialEntries={[`/${SLUG}/${pantalla}`]}>
      <App />
    </MemoryRouter>,
  );
  return b;
}

const boton = (nombre: string | RegExp) => screen.getByRole("button", { name: nombre });
const tocar = (nombre: string | RegExp) => userEvent.click(boton(nombre));
const enLaHoja = (nombre: string) => within(screen.getByRole("dialog")).getByRole("button", { name: nombre });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-17T15:00:00-03:00") });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  delete window.turnstile;
});

describe("la espera al pedir el código del ingreso", () => {
  it.each(["mis-turnos", "mis-datos"] as const)("en %s dice Mandando…, no admite otro pedido y el foco no se cae a la página", async (pantalla) => {
    const pedido = retenida();
    const b = abrir(pantalla, { [MIS_TURNOS]: [SIN_SESION], [VER_DATOS]: [SIN_SESION], [CODIGOS]: pedido.manejar });
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.dblClick(boton("Mandame el código"));
    await pedido.llego;
    expect(boton("Mandando…")).toBeDisabled();
    await userEvent.click(boton("Mandando…"));
    await userEvent.type(screen.getByLabelText("Email"), "{Enter}");
    expect(b.cuantas(CODIGOS)).toBe(1);
    await asentar();
    expect(b.cuantas(CODIGOS)).toBe(1);
  });

  it("con el pedido retenido el foco queda en el formulario", async () => {
    const pedido = retenida();
    abrir("mis-turnos", { [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: pedido.manejar });
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await tocar("Mandame el código");
    await pedido.llego;
    expect(document.activeElement).not.toBe(document.body);
    expect(boton("Mandando…").closest("form")).toContainElement(document.activeElement as HTMLElement);
  });
});

describe("¿Borrar tus datos? sin un pedido en curso", () => {
  it.each([
    ["Escape", () => userEvent.keyboard("{Escape}")],
    ["el velo", () => userEvent.click(document.querySelector(".ui-velo")!)],
  ])("%s la cierra, devuelve el foco y no borra nada", async (_n, cerrar) => {
    const b = abrir("mis-datos");
    await userEvent.click(await screen.findByRole("button", { name: "Borrar mis datos" }));
    expect(screen.getByRole("dialog", { name: "¿Borrar tus datos?" })).toBeInTheDocument();
    await cerrar();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(boton("Borrar mis datos")).toHaveFocus();
    expect(b.cuantas(BORRAR)).toBe(0);
  });
});

describe("el logo del negocio", () => {
  it.each(["turno#tok", "mis-turnos", "mis-datos"] as const)("se muestra en %s", async (pantalla) => {
    abrir(pantalla, {}, LOGO);
    const logo = await screen.findByRole("img", { name: "Logo de Barbería del Centro" });
    expect(logo).toHaveAttribute("src", LOGO);
    expect(logo.closest(".logo")).not.toBeNull();
  });
});

describe("medidas con las hojas de estilo de la app", () => {
  const SRC = join(import.meta.dirname, "..");
  const hojas = readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .map((a) => a.replaceAll("\\", "/"))
    .filter((a) => a.endsWith(".css"));
  const primero = "compartido/ui/componentes.css";
  const css = [primero, ...hojas.filter((h) => h !== primero)].map((h) => readFileSync(join(SRC, h), "utf8")).join("\n");
  const hoja = document.createElement("style");
  beforeAll(() => {
    escribirHoja(hoja, css);
    document.head.append(hoja);
  });
  afterAll(() => hoja.remove());

  /** 2.75rem es 44 px o más: la raíz de la web mide 17 px. */
  const mide44 = (elemento: Element) => expect(calculado(elemento, "min-height")).toBe("46.75px");

  it("el alto táctil es de 2.75rem", () => {
    expect(css).toMatch(/--ui-alto:\s*2\.75rem/);
  });

  it("Cambiar y Cancelar del enlace miden 44 px", async () => {
    abrir("turno#tok");
    mide44(await screen.findByRole("button", { name: "Cambiar" }));
    mide44(boton("Cancelar"));
  });

  it("Ver talón y Salir miden 44 px", async () => {
    abrir("mis-turnos");
    mide44(await screen.findByRole("button", { name: /^Ver talón de Color/ }));
    mide44(boton("Salir"));
  });

  it("los horarios que se ofrecen cuando el elegido se ocupó miden 44 px", async () => {
    const ocupado = { status: 409, cuerpo: { detail: { codigo: "horario_ocupado", mensaje: "x", alternativas: [{ inicio: "2026-12-18T11:00:00-03:00", fin: "2026-12-18T11:30:00-03:00", profesional_id: "p", profesional: "Ana" }] } } };
    abrir("turno#tok", { [`${ENLACE}/horarios`]: [HORARIOS_LIBRES], [`${ENLACE}/mover`]: [ocupado] });
    await guardarDesdeElEnlace();
    const chip = await screen.findByRole("button", { name: /11:00/ });
    expect(chip).toHaveClass("ui-chip");
    mide44(chip);
  });

  it("el logo mide 40 x 40, con radio 12, placa blanca y la imagen entera", async () => {
    abrir("mis-turnos", {}, LOGO);
    const imagen = await screen.findByRole("img", { name: "Logo de Barbería del Centro" });
    const logo = imagen.closest(".logo")!;
    const placa = getComputedStyle(logo);
    expect([placa.width, placa.height, placa.borderRadius, fondo(logo)]).toEqual(["40px", "40px", "12px", "rgb(255, 255, 255)"]);
    expect(css).toMatch(/--blanco:\s*#fff(fff)?\b/i);
    expect(getComputedStyle(imagen).objectFit).toBe("contain");
  });
});

async function guardarDesdeElEnlace() {
  await userEvent.click(await screen.findByRole("button", { name: "Cambiar" }));
  await userEvent.click(await within(screen.getByRole("dialog")).findByRole("radio", { name: "10:00" }));
  await userEvent.click(enLaHoja("Guardar cambio"));
}

async function guardarDesdeMisTurnos() {
  await userEvent.click(await screen.findByRole("button", { name: /^Ver talón de Color/ }));
  await userEvent.click(enLaHoja("Cambiar"));
  await userEvent.click(await within(screen.getByRole("dialog")).findByRole("radio", { name: "10:00" }));
  await userEvent.click(enLaHoja("Guardar cambio"));
}

describe("guardar el horario nuevo", () => {
  const RECHAZO = errorDePrueba(422, "otra_cosa");
  const caminos = [
    ["el enlace", "turno#tok", `${ENLACE}/horarios`, `${ENLACE}/mover`, guardarDesdeElEnlace],
    ["Mis turnos", "mis-turnos", HUECOS, MOVER, guardarDesdeMisTurnos],
  ] as const;

  it.each(caminos)("desde %s, un rechazo no previsto dice que no se guardó", async (_n, pantalla, horarios, mover, guardar) => {
    abrir(pantalla, { [horarios]: [HORARIOS_LIBRES], [mover]: [RECHAZO] });
    await guardar();
    expect(await screen.findByRole("alert")).toHaveTextContent("No se guardó. Probá de nuevo.");
  });

  it.each(caminos)("desde %s, sin respuesta no afirma que no se guardó", async (_n, pantalla, horarios, mover, guardar) => {
    const b = abrir(pantalla, { [horarios]: [HORARIOS_LIBRES], [mover]: CAIDA });
    await guardar();
    expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("No se guardó");
    expect(b.cuantas(mover)).toBe(1);
  });

  it.each(caminos)("desde %s, con un 500 tampoco", async (_n, pantalla, horarios, mover, guardar) => {
    abrir(pantalla, { [horarios]: [HORARIOS_LIBRES], [mover]: [errorDePrueba(500, "error_interno")] });
    await guardar();
    expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("No se guardó");
  });
});

describe("textos que solo se ven en situaciones puntuales", () => {
  it("el negocio que no está disponible", async () => {
    abrir("mis-turnos", { [NEGOCIO]: [errorDePrueba(404, "no_disponible")] });
    expect(await screen.findByRole("heading", { name: "Esta página no está disponible" })).toBeInTheDocument();
    expect(screen.getByText("Revisá que la dirección esté bien escrita o consultá con el negocio por otro medio.")).toBeInTheDocument();
  });

  it.each([
    ["sin conexión", CAIDA, "No hay conexión con el servidor. Revisá tu internet e intentá de nuevo."],
    ["con el servidor fallando", () => Promise.resolve(errorDePrueba(500, "error_interno")), "Algo salió mal de nuestro lado. Probá de nuevo en unos instantes."],
  ])("la página que no carga %s", async (_n, respuesta, mensaje) => {
    abrir("mis-datos", { [NEGOCIO]: respuesta });
    expect(await screen.findByRole("alert", {}, { timeout: 5000 })).toHaveTextContent(mensaje);
    expect(screen.getByRole("heading", { name: "No pudimos cargar la página" })).toBeInTheDocument();
    expect(boton("Reintentar")).toBeEnabled();
  });

  it("la introducción de Mis datos sin sesión, la de Mis turnos y el email mal escrito", async () => {
    abrir("mis-datos", { [VER_DATOS]: [SIN_SESION] });
    expect(await screen.findByText("Para ver, cambiar o borrar tus datos, ingresá con el email con el que reservaste. Te mandamos un código.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Email"), "ana@");
    await tocar("Mandame el código");
    expect(screen.getByText("El email no es válido. Revisá que tenga la forma nombre@ejemplo.com.")).toBeInTheDocument();
  });

  it("la introducción de Mis turnos", async () => {
    abrir("mis-turnos", { [MIS_TURNOS]: [SIN_SESION] });
    expect(await screen.findByText("Poné tu email y te mandamos un código.")).toBeInTheDocument();
  });

  it("la de Mis datos cuando hace falta un código nuevo", async () => {
    abrir("mis-datos", { [VER_DATOS]: [errorDePrueba(403, "requiere_codigo_reciente")] });
    expect(
      await screen.findByText(
        "Por seguridad, para ver, cambiar o borrar tus datos necesitamos que confirmes de nuevo tu email. Escribí el email con el que reservaste y te mandamos un código.",
      ),
    ).toBeInTheDocument();
  });

  it("borrar con el código viejo pide confirmarlo de nuevo", async () => {
    abrir("mis-datos", { [BORRAR]: [errorDePrueba(403, "requiere_codigo_reciente")] });
    await userEvent.click(await screen.findByRole("button", { name: "Borrar mis datos" }));
    await userEvent.click(enLaHoja("Sí, borrar mis datos"));
    expect(await screen.findByText("Pasaron más de 10 minutos desde que confirmaste tu código. Confirmalo de nuevo para borrar tus datos.")).toBeInTheDocument();
  });

  it.each([
    ["el script no carga", "error de carga", "No se pudo cargar la verificación anti-bots. Revisá tu conexión y recargá la página."],
    ["el desafío falla", "error del widget", "No se pudo completar la verificación anti-bots. Recargá la página e intentá de nuevo."],
  ])("si %s, se explica", async (_n, caso, mensaje) => {
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    if (caso === "error del widget") {
      window.turnstile = {
        render: vi.fn((_c: HTMLElement, o: { "error-callback": () => void }) => {
          queueMicrotask(() => {
            for (let i = 0; i < 10; i++) o["error-callback"]();
          });
          return "w1";
        }),
        reset: vi.fn(),
        remove: vi.fn(),
      } as unknown as typeof window.turnstile;
    }
    abrir("mis-turnos", { [MIS_TURNOS]: [SIN_SESION] });
    if (caso === "error de carga") {
      await waitFor(() => expect(document.querySelector("script[src*='turnstile']")).not.toBeNull());
      document.querySelector("script[src*='turnstile']")!.dispatchEvent(new Event("error"));
    }
    expect(await screen.findByText(mensaje)).toBeInTheDocument();
  });

  it("un cambio de horario que queda esperando al negocio se cuenta en los dos caminos y en la tarjeta", async () => {
    const pendiente = { inicio_propuesto: NUEVO, fin_propuesto: "2026-12-18T10:30:00-03:00" };
    const movido = { id: ID, codigo: "K7M4", resultado: "pendiente_de_aprobacion", inicio: turnoPropio.inicio, fin: turnoPropio.fin, cambio_vence_en: null, atendia_antes: null, profesional_atiende: true, ...pendiente };
    abrir("mis-turnos", {
      [HUECOS]: [HORARIOS_LIBRES],
      [MOVER]: [{ cuerpo: movido }],
      [MIS_TURNOS]: [LISTA, { cuerpo: { turnos: [{ ...turnoPropio, ...pendiente }], cancelados: [] } }],
    });
    await guardarDesdeMisTurnos();
    expect(await screen.findByText(/^Pedimos mover tu turno de Color al .*Tu turno sigue en su horario original \(.*\) hasta que el negocio responda\.$/)).toBeInTheDocument();
    expect(await screen.findByText(/Hasta que responda, tu turno sigue en su horario vigente\./)).toBeInTheDocument();
  });

  it("y en el enlace", async () => {
    const pendiente = { inicio_propuesto: NUEVO, fin_propuesto: "2026-12-18T10:30:00-03:00" };
    const movido = { id: ID, codigo: "K7M4", resultado: "pendiente_de_aprobacion", inicio: turnoDelEnlace.inicio, fin: turnoDelEnlace.fin, cambio_vence_en: null, atendia_antes: null, profesional_atiende: true, ...pendiente };
    abrir("turno#tok", {
      [ENLACE]: [{ cuerpo: turnoDelEnlace }, { cuerpo: { ...turnoDelEnlace, ...pendiente } }],
      [`${ENLACE}/horarios`]: [HORARIOS_LIBRES],
      [`${ENLACE}/mover`]: [{ cuerpo: movido }],
    });
    await guardarDesdeElEnlace();
    expect(await screen.findByText(/^Pedimos mover tu turno al .*Tu turno sigue en su horario original \(.*\) hasta que el negocio responda\.$/)).toBeInTheDocument();
  });

  it('si al releer un cambio el enlace ya no sirve, no afirma nada y "Ver cómo quedó" lleva a Mis turnos', async () => {
    abrir("turno#tok", {
      [ENLACE]: [{ cuerpo: turnoDelEnlace }, errorDePrueba(404, "enlace_no_disponible")],
      [`${ENLACE}/horarios`]: [HORARIOS_LIBRES],
      [`${ENLACE}/mover`]: CAIDA,
      [MIS_TURNOS]: [LISTA],
    });
    await guardarDesdeElEnlace();
    expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toHaveFocus();
    expect(screen.queryByRole("heading", { name: "Este enlace no funciona." })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("heading", { name: "Mis turnos" })).toBeInTheDocument();
  });

  it("sin horarios libres ese día, se dice", async () => {
    abrir("turno#tok", {
      [`${ENLACE}/horarios`]: [{ cuerpo: { ...huecosDePrueba(["2026-12-19T10:00:00-03:00"]), limite_alcanzado: true, ultima_fecha: "2026-12-19" } }],
    });
    await userEvent.click(await screen.findByRole("button", { name: "Cambiar" }));
    const hoja = within(screen.getByRole("dialog"));
    expect(await hoja.findByText(/este negocio recibe reservas hasta 2 días adelante y el último día para reservar es el/)).toBeInTheDocument();
    await userEvent.click(hoja.getByRole("radio", { name: /viernes,? 18 de diciembre/i }));
    expect(hoja.getByText("No hay horarios libres ese día.")).toBeInTheDocument();
    expect(hoja.getByRole("button", { name: /^Ver el / })).toBeInTheDocument();
  });

  it("los horarios se agrupan en mañana, tarde y noche", async () => {
    const tres = ["2026-12-18T09:00:00-03:00", "2026-12-18T15:00:00-03:00", "2026-12-18T20:30:00-03:00"];
    abrir("turno#tok", { [`${ENLACE}/horarios`]: [{ cuerpo: { ...huecosDePrueba(tres), limite_alcanzado: true, ultima_fecha: "2026-12-18" } }] });
    await userEvent.click(await screen.findByRole("button", { name: "Cambiar" }));
    const hoja = within(screen.getByRole("dialog"));
    for (const franja of ["Mañana", "Tarde", "Noche"]) expect(await hoja.findByText(franja)).toBeInTheDocument();
  });

  it("los horarios pedidos con la sesión vencida lo dicen mientras se pasa al ingreso", async () => {
    instalarBackend({ [HUECOS]: [SIN_SESION] });
    const vencida = vi.fn();
    render(
      <MoverTurno slug={SLUG} turno={turnoPropio} zona="America/Argentina/Buenos_Aires" elegido={null} onElegir={vi.fn()} ocupado={false} mensaje={null} sinSalida={false} onConfirmar={vi.fn()} onSesionVencida={vencida} onActualizar={vi.fn()} />,
    );
    expect(await screen.findByText("Tu sesión venció…")).toBeInTheDocument();
    // El aviso sale en el render y la llamada en un efecto posterior.
    await waitFor(() => expect(vencida).toHaveBeenCalled());
  });
});

describe("textos de error según la respuesta", () => {
  const api = (status: number, codigo: string, reintentar: number | null = null) =>
    Object.assign(Object.create(ErrorApi.prototype) as ErrorApi, { estado: status, codigo, reintentarEnSeg: reintentar, motivo: null, horasPlazo: null });
  const red = (causa: string) => Object.assign(Object.create(ErrorRed.prototype) as ErrorRed, { causa });
  const SIN_CONEXION = "No hay conexión con el servidor. Revisá tu internet e intentá de nuevo.";
  const TARDO = "El servidor tardó demasiado en responder. Intentá de nuevo.";
  const ALGO = "Algo salió mal. Probá de nuevo en unos instantes.";
  const DIRECCION = "No pudimos enviar el pedido desde esta dirección. Abrí la página de nuevo.";

  it.each<[string, string, string]>([
    ["sin conexión", falloAlPedirCodigo(red("sin_conexion")).mensaje, SIN_CONEXION],
    ["tiempo agotado", falloAlPedirCodigo(red("tiempo_agotado")).mensaje, TARDO],
    ["otra falla de red", falloAlPedirCodigo(red("otra")).mensaje, ALGO],
    ["anti-bots caído", falloAlPedirCodigo(api(503, "turnstile_no_disponible")).mensaje, "La verificación anti-bots no está disponible en este momento. Probá de nuevo en unos instantes."],
    ["envío caído", falloAlPedirCodigo(api(503, "envio_no_disponible")).mensaje, "No pudimos enviar el código por email en este momento. Probá de nuevo en unos instantes."],
    ["origen al pedir", falloAlPedirCodigo(api(403, "origen_no_permitido")).mensaje, DIRECCION],
    ["origen al ingresar", falloAlIngresarCodigo(api(403, "origen_no_permitido")).mensaje, DIRECCION],
    ["código mal formado", falloAlIngresarCodigo(api(422, "parametros_invalidos")).mensaje, "El código tiene que ser de 6 números."],
    [
      "demasiados intentos",
      falloAlIngresarCodigo(api(429, "demasiados_intentos")).mensaje,
      "Hubo demasiados intentos con códigos incorrectos desde esta conexión. Probá de nuevo en un rato o pedí un código nuevo.",
    ],
    ["horarios: sin conexión", mensajeDeErrorDeHorarios(red("sin_conexion")), SIN_CONEXION],
    ["horarios: tiempo agotado", mensajeDeErrorDeHorarios(red("tiempo_agotado")), TARDO],
    ["horarios: negocio", mensajeDeErrorDeHorarios(api(404, "no_disponible")), "Esta página dejó de estar disponible."],
    ["horarios: negocio inexistente", mensajeDeErrorDeHorarios(api(404, "negocio_inexistente")), "Esta página dejó de estar disponible."],
    ["horarios: servicio", mensajeDeErrorDeHorarios(api(404, "no_encontrado")), "Ese servicio o profesional ya no está disponible. Actualizá la página para ver los datos al día."],
    ["horarios: fechas", mensajeDeErrorDeHorarios(api(422, "fecha_fuera_de_rango")), "Esas fechas ya no se pueden consultar. Reintentá para ver los días al día."],
    ["horarios: base", mensajeDeErrorDeHorarios(api(503, "base_no_disponible")), "El servicio está con problemas en este momento. Probá de nuevo en unos segundos."],
    ["horarios: ocupado", mensajeDeErrorDeHorarios(api(503, "servicio_ocupado", 5)), "Hay mucha gente consultando a la vez. Probá de nuevo en 5 segundos."],
    ["horarios: otro", mensajeDeErrorDeHorarios(api(400, "rango_invalido")), "No pudimos cargar los horarios. Probá de nuevo en unos instantes."],
    ["tope del turno", textoDemasiadosCambios("turno"), "Este turno ya se movió el máximo de veces permitido. Para cambiarlo, comunicate con el negocio."],
    [
      "tope de la persona",
      textoDemasiadosCambios("cliente"),
      "Llegaste al máximo de cambios de horario permitidos para tus turnos. Para cambiar este, comunicate con el negocio.",
    ],
    ["turno que no está", falloDeTurno(api(404, "no_encontrado"), "cancelar").mensaje, "No encontramos ese turno. Puede que ya no exista."],
    ["lista que no carga", mensajeAlListar(api(500, "error_interno")), "No pudimos cargar tus turnos. Tus turnos siguen guardados."],
    ["datos que no cargan", mensajeAlVer(api(500, "error_interno")), "No pudimos cargar tus datos. Probá de nuevo en unos instantes."],
    ["datos: rechazo no previsto", falloAlGuardar(api(422, "otra_cosa")), "No se guardó. Probá de nuevo."],
    [
      "borrado sin respuesta",
      mensajeAlBorrar(red("sin_conexion")),
      "No pudimos confirmar si se borraron tus datos: puede que ya se hayan borrado. Verificalo en Mis datos antes de volver a intentar.",
    ],
    ["borrado de datos que no están", mensajeAlBorrar(api(404, "no_encontrado")), "No encontramos tus datos. Puede que ya se hayan borrado."],
    ["cerrar sesión", mensajeAlCerrarSesion(api(500, "error_interno")), "No pudimos cerrar la sesión. Probá de nuevo en unos instantes."],
  ])("%s", (_caso, dicho, esperado) => {
    expect(dicho).toBe(esperado);
  });
});

describe("la hoja para cambiar el horario, sin un pedido en curso", () => {
  const cierres = [
    ["Escape", () => userEvent.keyboard("{Escape}")],
    ["el velo", () => userEvent.click(document.querySelector(".ui-velo")!)],
  ] as const;

  it.each(cierres)("en el enlace, %s la cierra sin mover el turno y devuelve el foco", async (_n, cerrar) => {
    const b = abrir("turno#tok", { [`${ENLACE}/horarios`]: [HORARIOS_LIBRES] });
    await userEvent.click(await screen.findByRole("button", { name: "Cambiar" }));
    await within(screen.getByRole("dialog")).findByRole("radio", { name: "10:00" });
    await cerrar();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(boton("Cambiar")).toHaveFocus();
    expect(b.cuantas(`${ENLACE}/mover`)).toBe(0);
  });

  it.each(cierres)("en Mis turnos, %s la cierra sin mover el turno y devuelve el foco", async (_n, cerrar) => {
    const b = abrir("mis-turnos", { [HUECOS]: [HORARIOS_LIBRES] });
    await userEvent.click(await screen.findByRole("button", { name: /^Ver talón de Color/ }));
    await userEvent.click(enLaHoja("Cambiar"));
    await within(screen.getByRole("dialog")).findByRole("radio", { name: "10:00" });
    await cerrar();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(boton(/^Ver talón de Color/)).toHaveFocus();
    expect(b.cuantas(MOVER)).toBe(0);
  });
});
