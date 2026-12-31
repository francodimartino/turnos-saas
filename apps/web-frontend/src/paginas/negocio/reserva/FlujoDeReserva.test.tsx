import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../../App";
import { simularTitulos } from "../../../compartido/ui/medidasSimuladas";
import type { Esquemas } from "../../../api/tipos";
import {
  acortarTiempoMaximo,
  errorDePrueba,
  huecosDePrueba,
  IDS,
  instalarBackend,
  negocioConEquipo,
  retenida,
  SIN_RESPUESTA,
  type RespuestaFalsa,
} from "../../../test/falsoBackend";

const SLUG = "barberia-del-centro";
const NEGOCIO = `GET /negocios/${SLUG}`;
const HUECOS = `GET /negocios/${SLUG}/huecos`;
const SESION = `GET /negocios/${SLUG}/sesion`;
const CODIGOS = `POST /negocios/${SLUG}/codigos`;
const INICIAR = `POST /negocios/${SLUG}/sesion`;
const RESERVAS = `POST /negocios/${SLUG}/reservas`;
const MIS_TURNOS = `GET /negocios/${SLUG}/mis-turnos`;
const CERRAR = `POST /negocios/${SLUG}/sesion/cerrar`;
const MIS_DATOS = `GET /negocios/${SLUG}/mis-datos`;

const AHORA = new Date("2026-12-17T15:00:00-03:00");
const INICIO = "2026-12-18T10:00:00-03:00";

const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const CON_SESION: RespuestaFalsa = { cuerpo: { autenticada: true, expira_en_seg: 2_000_000 } };
const CODIGO_ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };
const SESION_INICIADA: RespuestaFalsa = { cuerpo: { estado: "sesion_iniciada", expira_en_seg: 2_592_000 } };

/** El 409 con lo que el servidor ofrece en su lugar. */
function ocupadoConAlternativas(alternativas: [inicio: string, profesionalId: string, profesional: string][], deOtros = false): RespuestaFalsa {
  return {
    status: 409,
    cuerpo: {
      detail: {
        codigo: "horario_ocupado",
        mensaje: "Mensaje del servidor.",
        alternativas: alternativas.map(([inicio, profesional_id, profesional]) => ({ inicio, fin: inicio, profesional_id, profesional })),
        de_otros_profesionales: deOtros,
      },
    },
  };
}

function reservaOut(cambios: Partial<Esquemas["ReservaOut"]> = {}): RespuestaFalsa {
  return {
    status: 201,
    cuerpo: {
      id: "c4d5e6f7-0a1b-4c2d-8e3f-a1b2c3d4e5f6",
      estado: "confirmed",
      servicio: "Color",
      profesional: "Lucía Fernández",
      inicio: INICIO,
      fin: "2026-12-18T11:30:00-03:00",
      vence_en: null,
      ...cambios,
    } satisfies Esquemas["ReservaOut"],
  };
}

type Rutas = Parameters<typeof instalarBackend>[0];

/** El negocio, un horario libre del servicio "Color" (con un solo profesional) y las rutas del recorrido. */
function backend(rutas: Rutas) {
  return instalarBackend({
    [NEGOCIO]: [{ cuerpo: negocioConEquipo() }],
    [HUECOS]: () => ({ cuerpo: huecosDePrueba([INICIO, "2026-12-18T11:00:00-03:00"]) }),
    [MIS_TURNOS]: () => ({ cuerpo: { turnos: [], cancelados: [] } }),
    ...rutas,
  });
}

const abrirPagina = () =>
  render(
    <MemoryRouter initialEntries={[`/${SLUG}`]}>
      <App />
    </MemoryRouter>,
  );

/** Toca una palabra de la frase y elige una opción en su hoja. */
async function elegirEnLaFrase(palabra: RegExp, opcion: RegExp | string) {
  await userEvent.click(await screen.findByRole("button", { name: palabra }));
  await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: opcion }));
}

const elegirHora = (hora: string) => elegirEnLaFrase(/^Hora:/, hora);

async function reservarLaFrase() {
  const boton = await screen.findByRole("button", { name: "Dale, reservar" });
  await waitFor(() => expect(boton).toBeEnabled());
  await userEvent.click(boton);
}

async function llegarAlFormulario(servicio: RegExp = /^Color/) {
  abrirPagina();
  await elegirEnLaFrase(/^Servicio:/, servicio);
  await screen.findByRole("button", { name: "Hora: 10:00" });
  await reservarLaFrase();
}

async function escribirDatos(email = "Ana@Ejemplo.com") {
  await userEvent.type(await screen.findByLabelText("Nombre"), "Ana Pérez");
  await userEvent.type(screen.getByLabelText("WhatsApp"), "11 5550-0101");
  const campoEmail = screen.queryByLabelText("Email");
  if (campoEmail !== null) await userEvent.type(campoEmail, email);
  await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
}

const enviarDatos = () => userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
const CAMPO_CODIGO = "Código de 6 números";
/** Al sexto número se envía solo. */
const escribirCodigo = async (codigo: string) => userEvent.type(await screen.findByLabelText(CAMPO_CODIGO), codigo);
const confirmarTurno = async () => userEvent.click(await screen.findByRole("button", { name: "Confirmar turno" }));
const SIN_SABER = "No sabemos si tu turno quedó guardado.";
const noSabemos = () => screen.findByRole("heading", { name: SIN_SABER });
/** El camino de quien no sabe si quedó: "Ver cómo quedó", "Sacar otro turno" y otra vez la frase. */
async function verYVolverALaFrase() {
  await userEvent.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
  await userEvent.click(await screen.findByRole("link", { name: "Sacar otro turno" }));
  await elegirEnLaFrase(/^Servicio:/, /^Color/);
  await screen.findByRole("button", { name: "Hora: 10:00" });
}
const VENCIO = "Tu sesión venció. Ingresá tu email para seguir.";
/** Nada de quien tenía la sesión: ni nombre, ni teléfono, ni email, ni la política aceptada. */
function soloPideElEmail() {
  expect(screen.getByLabelText("Email")).toHaveValue("");
  expect(screen.queryByLabelText("Nombre")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("WhatsApp")).not.toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/Ana Pérez|5550-?0101|ana@ejemplo|Ana@Ejemplo/);
}
const reservaHecha = () => screen.findByRole("heading", { name: /^(Listo|Falta el OK del local)/ });

function cuerpos(b: ReturnType<typeof instalarBackend>, clave: string) {
  return b.llamadas.filter((l) => l.clave === clave).map((l) => l.cuerpo);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: AHORA });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  vi.unstubAllEnvs();
  delete window.turnstile;
  document.title = "";
});

describe("reservar con sesión en el negocio", () => {
  const MIS_DATOS_OK: RespuestaFalsa = {
    cuerpo: { nombre: "Lucía Pérez", telefono: "+5491155500101", email: "lucia@mail.com", canales: [], politica: null },
  };

  it("muestra sus datos y confirma sin código, con la sesión por cookie", async () => {
    const b = backend({ [SESION]: [CON_SESION], [MIS_DATOS]: [MIS_DATOS_OK], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    expect(await screen.findByRole("heading", { name: "¿Lo confirmamos?" })).toHaveFocus();
    expect(screen.getByText("Lucía Pérez")).toBeInTheDocument();
    expect(screen.getByText("+5491155500101")).toBeInTheDocument();
    expect(screen.getByText("lucia@mail.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No soy Lucía" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await confirmarTurno();
    expect(await screen.findByRole("heading", { name: "Listo, Lucía." })).toHaveFocus();
    expect(b.cuantas(CODIGOS)).toBe(0);
    expect(cuerpos(b, RESERVAS)).toEqual([
      {
        servicio_id: IDS.color,
        profesional_id: IDS.lucia,
        inicio: INICIO,
        nombre: null,
        telefono: null,
        acepta_politica: false,
        version_politica: null,
      },
    ]);
    for (const l of b.llamadas) expect(l.credentials, l.clave).toBe("include");
    for (const l of b.llamadas) expect(l.headers.has("Authorization"), l.clave).toBe(false);
  });

  it("si el servidor no entrega sus datos (verificación vieja) muestra lo que hay y ofrece \"No soy yo\"", async () => {
    backend({ [SESION]: [CON_SESION], [MIS_DATOS]: [errorDePrueba(403, "requiere_codigo_reciente")], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    expect(await screen.findByText("Ya ingresaste en este dispositivo.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No soy yo" })).toBeInTheDocument();
    await confirmarTurno();
    expect(await screen.findByRole("heading", { name: "Listo." })).toBeInTheDocument();
  });

  it("una sesión vencida sigue el camino normal, sin mensaje de error", async () => {
    backend({ [SESION]: [CON_SESION], [MIS_DATOS]: [SIN_SESION], [RESERVAS]: [SIN_SESION] });
    await llegarAlFormulario();
    await confirmarTurno();
    expect(await screen.findByRole("button", { name: "Mandame el código" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("la casilla vuelve solo si el servidor pide aceptar la política, sin pedir los datos de nuevo", async () => {
    const b = backend({ [SESION]: [CON_SESION], [MIS_DATOS]: [MIS_DATOS_OK], [RESERVAS]: [errorDePrueba(422, "consentimiento_requerido"), reservaOut()] });
    await llegarAlFormulario();
    await confirmarTurno();
    const casilla = await screen.findByRole("checkbox", { name: /política de privacidad/ });
    expect(casilla).toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent("Para seguir, aceptá la política de privacidad.");
    expect(screen.queryByLabelText("Nombre")).not.toBeInTheDocument();
    await userEvent.click(casilla);
    await confirmarTurno();
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ nombre: null, telefono: null, acepta_politica: true, version_politica: "2026-12-28" });
  });

  it("si a la ficha le faltan datos (datos_requeridos) muestra el formulario sin email y reserva con ellos", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(422, "datos_requeridos"), reservaOut()] });
    await llegarAlFormulario();
    await confirmarTurno();
    expect(await screen.findByRole("alert")).toHaveTextContent("Para reservar necesitamos tu nombre y tu teléfono.");
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mandame el código" })).not.toBeInTheDocument();
    await escribirDatos();
    await confirmarTurno();
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ nombre: "Ana Pérez", telefono: "+5491155500101", acepta_politica: true, version_politica: "2026-12-28" });
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("si no se puede revisar la sesión avisa y reintentar vuelve a preguntar", async () => {
    const b = backend({ [SESION]: [errorDePrueba(500, "error_interno"), CON_SESION] });
    await llegarAlFormulario();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos revisar tu sesión");
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("button", { name: "Confirmar turno" })).toBeInTheDocument();
    expect(b.cuantas(SESION)).toBe(2);
  });

  it("un doble toque en confirmar manda una sola reserva", async () => {
    // El servidor no responde hasta que el test lo suelta: el pedido sigue en vuelo durante los dos toques.
    const reserva = retenida();
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: reserva.manejar });
    await llegarAlFormulario();
    await userEvent.dblClick(await screen.findByRole("button", { name: "Confirmar turno" }));
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(screen.queryByText("AGENDADO")).not.toBeInTheDocument();
    await reserva.soltar(reservaOut());
    await reservaHecha();
    expect(b.cuantas(RESERVAS)).toBe(1);
  });
});

describe("reservar sin sesión: datos y consentimiento", () => {
  it("pide nombre, WhatsApp, email y la aceptación (casilla sin marcar, con el enlace a la política)", async () => {
    backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    expect(await screen.findByRole("heading", { name: "¿A nombre de quién?" })).toBeInTheDocument();
    expect(screen.getByLabelText("Nombre")).toHaveAttribute("autocomplete", "name");
    expect(screen.getByLabelText("WhatsApp")).toHaveAttribute("type", "tel");
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.getByLabelText("Email")).toHaveAttribute("autocomplete", "email");
    expect(screen.getByText("Ahí te llega el código para confirmar.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Acepto la política de privacidad." })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Mandame el código" })).toBeEnabled();
    const enlace = screen.getByRole("link", { name: "política de privacidad" });
    expect(enlace).toHaveAttribute("href", "/privacidad");
    expect(enlace).toHaveAttribute("target", "_blank");
    expect(enlace).toHaveAttribute("rel", expect.stringContaining("noopener"));
  });

  it("sin la casilla marcada no se envía nada y se dice por qué", async () => {
    const b = backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await escribirDatos();
    await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent("Para seguir, aceptá la política de privacidad.");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toHaveFocus();
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toHaveAttribute("aria-invalid", "true");
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("con todo vacío marca cada campo, lleva el foco al primero y no envía", async () => {
    const b = backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await screen.findByLabelText("Nombre");
    await enviarDatos();
    expect(await screen.findByText("Decinos tu nombre.")).toHaveAttribute("role", "alert");
    expect(screen.getByText("Revisá el número de WhatsApp.")).toHaveAttribute("role", "alert");
    expect(screen.getByText("Revisá el email.")).toHaveAttribute("role", "alert");
    expect(screen.getByLabelText("Nombre")).toHaveFocus();
    expect(screen.getByLabelText("Nombre")).toHaveAccessibleDescription("Decinos tu nombre.");
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("un WhatsApp o un email inválidos se explican antes de enviar", async () => {
    const b = backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await userEvent.type(await screen.findByLabelText("Nombre"), "Ana");
    await userEvent.type(screen.getByLabelText("WhatsApp"), "12345");
    await userEvent.type(screen.getByLabelText("Email"), "ana@");
    await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
    await enviarDatos();
    expect(await screen.findByText("Revisá el número de WhatsApp.")).toBeInTheDocument();
    expect(screen.getByText("Revisá el email.")).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
  });
});

describe("reservar sin sesión: el código por email", () => {
  it("recorrido completo: datos, código, sesión y reserva, con el teléfono en E.164 y el email normalizado", async () => {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();

    const campo = await screen.findByLabelText(CAMPO_CODIGO);
    expect(screen.getByRole("heading", { name: "Revisá tu email" })).toHaveFocus();
    expect(campo).toHaveAttribute("inputmode", "numeric");
    expect(campo).toHaveAttribute("autocomplete", "one-time-code");
    expect(screen.getByText("ana@ejemplo.com")).toBeInTheDocument();
    expect(screen.getByText(/El código vale 10 minutos\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar turno" })).toBeDisabled();
    expect(screen.getByText(/Reenviar en (30|29) s/)).toBeInTheDocument();

    // Pegado con espacios: quedan los seis números y se envía solo.
    campo.focus();
    await userEvent.paste("123 456");
    expect(await screen.findByRole("heading", { name: "Listo, Ana." })).toBeInTheDocument();
    expect(screen.getByText("AGENDADO")).toBeInTheDocument();

    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: null }]);
    expect(cuerpos(b, INICIAR)).toEqual([{ email: "ana@ejemplo.com", codigo: "123456" }]);
    expect(cuerpos(b, RESERVAS)).toEqual([
      {
        servicio_id: IDS.color,
        profesional_id: IDS.lucia,
        inicio: INICIO,
        nombre: "Ana Pérez",
        telefono: "+5491155500101",
        acepta_politica: true,
        version_politica: "2026-12-28",
      },
    ]);
    expect(b.llamadas.map((l) => l.clave).filter((c) => c.startsWith("POST") || c === SESION)).toEqual([SESION, CODIGOS, INICIAR, RESERVAS, SESION]);
    expect(b.cuantas(MIS_DATOS)).toBe(0);
  });

  it("nada de lo escrito queda en el navegador ni en la dirección", async () => {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await reservaHecha();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(document.cookie).toBe("");
    expect(document.location.search + document.location.hash).toBe("");
  });

  it("el resultado pendiente de aprobación lleva el sello EN ESPERA y dice hasta cuándo", async () => {
    backend({
      [SESION]: [SIN_SESION],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [RESERVAS]: [reservaOut({ estado: "pending", vence_en: "2026-12-18T01:30:00Z" })],
    });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    expect(await screen.findByRole("heading", { name: "Falta el OK del local." })).toBeInTheDocument();
    expect(screen.getByText("EN ESPERA")).toBeInTheDocument();
    expect(screen.queryByText("AGENDADO")).not.toBeInTheDocument();
    // 01:30 UTC del 18 es el jueves 17 a las 22:30 en el negocio.
    expect(screen.getByText(/Barbería del Centro tiene hasta el jueves 17 de diciembre a las 22:30\. Te avisamos por email\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
  });

  describe("aviso por email en el resultado", () => {
    const CON_EMAIL: RespuestaFalsa = { cuerpo: { autenticada: true, expira_en_seg: 2_000_000, email_enmascarado: "a***@ejemplo.com" } };

    it("confirmado: dice que se envió la confirmación y ofrece cambiar algo", async () => {
      backend({ [SESION]: [CON_EMAIL], [RESERVAS]: [reservaOut()] });
      await llegarAlFormulario();
      await confirmarTurno();
      await reservaHecha();
      expect(screen.getByText("Te enviamos la confirmación a a***@ejemplo.com.")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Cambiar algo" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    });

    it.each([
      ["sin email_enmascarado", { cuerpo: { autenticada: true, expira_en_seg: 2_000_000 } } as RespuestaFalsa],
      ["email vacío", { cuerpo: { autenticada: true, expira_en_seg: 2_000_000, email_enmascarado: "" } } as RespuestaFalsa],
      ["falla al consultar la sesión", errorDePrueba(500, "error_interno")],
    ])("%s: el resultado sale igual, sin la frase del email", async (_nombre, segunda) => {
      backend({ [SESION]: [CON_SESION, segunda], [RESERVAS]: [reservaOut()] });
      await llegarAlFormulario();
      await confirmarTurno();
      await reservaHecha();
      expect(screen.getByText("Tu turno está confirmado.")).toBeInTheDocument();
      expect(screen.queryByText(/Te enviamos la confirmación/)).not.toBeInTheDocument();
    });

    it("si la reserva falla no aparece ni el aviso ni el sello", async () => {
      backend({ [SESION]: [CON_EMAIL], [RESERVAS]: [errorDePrueba(429, "demasiadas_reservas")] });
      await llegarAlFormulario();
      await confirmarTurno();
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(screen.queryByText(/Te enviamos la confirmación|AGENDADO/)).not.toBeInTheDocument();
    });
  });

  it("al terminar se puede hacer otra reserva desde cero", async () => {
    backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await confirmarTurno();
    await reservaHecha();
    await userEvent.click(screen.getByRole("button", { name: "Hacer otra reserva" }));
    expect(await screen.findByRole("button", { name: "Dale, reservar" })).toBeInTheDocument();
    expect(screen.queryByText("AGENDADO")).not.toBeInTheDocument();
  });

  it("los pedidos se mandan de a uno aunque se toque dos veces", async () => {
    // Cada pedido queda en vuelo durante los dos toques y se responde recién cuando el test lo suelta.
    const codigos = retenida();
    const iniciar = retenida();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: codigos.manejar, [INICIAR]: iniciar.manejar, [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await userEvent.dblClick(screen.getByRole("button", { name: "Mandame el código" }));
    await codigos.soltar(CODIGO_ENVIADO);
    await escribirCodigo("123456");
    await userEvent.dblClick(screen.getByRole("button", { name: "Confirmando…" }));
    await iniciar.soltar(SESION_INICIADA);
    await reservaHecha();
    expect(b.cuantas(CODIGOS)).toBe(1);
    expect(b.cuantas(INICIAR)).toBe(1);
    expect(b.cuantas(RESERVAS)).toBe(1);
  });

  it.each([
    ["400 turnstile_invalido", errorDePrueba(400, "turnstile_invalido"), /No pudimos verificar que sos una persona/],
    ["429 demasiados_pedidos con espera", errorDePrueba(429, "demasiados_pedidos", { "Retry-After": "90" }), /Pediste demasiados códigos. Probá de nuevo en 2 minutos/],
    ["429 demasiados_pedidos sin espera", errorDePrueba(429, "demasiados_pedidos"), /Pediste demasiados códigos. Probá de nuevo en unos instantes/],
    ["503 turnstile_no_disponible", errorDePrueba(503, "turnstile_no_disponible", { "Retry-After": "5" }), /verificación anti-bots no está disponible.*5 segundos/],
    ["503 envio_no_disponible", errorDePrueba(503, "envio_no_disponible"), /No pudimos enviar el código por email/],
    ["404 no_disponible", errorDePrueba(404, "no_disponible"), /dejó de estar disponible/],
    ["403 origen_no_permitido", errorDePrueba(403, "origen_no_permitido"), /desde esta dirección/],
    ["422 parametros_invalidos", errorDePrueba(422, "parametros_invalidos"), /No pudimos mandar el código. Probá de nuevo./],
    ["500 error_interno", errorDePrueba(500, "error_interno"), /No pudimos mandar el código. Probá de nuevo./],
  ] satisfies [string, RespuestaFalsa, RegExp][])("al pedir el código, %s: avisa, conserva lo escrito y permite reintentar", async (_n, error, mensaje) => {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [error, CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    expect(screen.getByLabelText("WhatsApp")).toHaveValue("11 5550-0101");
    expect(screen.getByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toBeChecked();
    await enviarDatos();
    expect(await screen.findByLabelText(CAMPO_CODIGO)).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(2);
  });

  it("un email que el servidor rechaza (email_invalido) se marca en el campo", async () => {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [errorDePrueba(422, "email_invalido")] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    expect(await screen.findByText("El email no es válido. Revisalo.")).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveFocus();
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
  });

  it("sin conexión al pedir el código lo dice y conserva lo escrito", async () => {
    let cortada = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: string, init?: RequestInit) => {
        const url = new URL(String(entrada));
        if (url.pathname.endsWith("/negocios/" + SLUG)) return new Response(JSON.stringify(negocioConEquipo()), { status: 200 });
        if (url.pathname.endsWith("/huecos")) return new Response(JSON.stringify(huecosDePrueba([INICIO])), { status: 200 });
        if (url.pathname.endsWith("/sesion") && init?.method !== "POST") return new Response(JSON.stringify(SIN_SESION.cuerpo), { status: 401 });
        if (cortada) throw new TypeError("Failed to fetch");
        return new Response(JSON.stringify(CODIGO_ENVIADO.cuerpo), { status: 202 });
      }),
    );
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    cortada = false;
    await enviarDatos();
    expect(await screen.findByLabelText(CAMPO_CODIGO)).toBeInTheDocument();
  });
});

describe("reservar sin sesión: rechazos del código", () => {
  async function hastaElCodigo(rutas: Rutas) {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], ...rutas });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    return b;
  }
  const campo = () => screen.getByLabelText<HTMLInputElement>(CAMPO_CODIGO);
  const RECHAZO = errorDePrueba(401, "codigo_invalido");

  it("código incorrecto: quedan los números, seleccionados, y se puede corregir", async () => {
    const b = await hastaElCodigo({ [INICIAR]: [RECHAZO, SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await escribirCodigo("123456");
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese código no es. Revisalo y probá de nuevo.");
    expect(campo()).toHaveValue("123456");
    await waitFor(() => expect(campo()).toHaveFocus());
    expect([campo().selectionStart, campo().selectionEnd]).toEqual([0, 6]);
    // Se escribe encima de lo seleccionado.
    await userEvent.keyboard("654321");
    await reservaHecha();
    expect(cuerpos(b, INICIAR)).toEqual([
      { email: "ana@ejemplo.com", codigo: "123456" },
      { email: "ana@ejemplo.com", codigo: "654321" },
    ]);
  });

  it("pasada la vigencia que dio el servidor: código vencido, casilleros vacíos y 'Mandame otro código'", async () => {
    const b = await hastaElCodigo({ [INICIAR]: [RECHAZO] });
    vi.setSystemTime(new Date(AHORA.getTime() + 11 * 60_000));
    await escribirCodigo("123456");
    expect(await screen.findByRole("alert")).toHaveTextContent("El código venció. Pedí uno nuevo.");
    expect(campo()).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: "Mandame otro código" }));
    expect(await screen.findByText("Listo, va otro.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(2);
  });

  it.each([
    ["con Retry-After", { "Retry-After": "600" }, "Probaste muchas veces. Pedí un código nuevo dentro de 10 minutos."],
    ["sin Retry-After", undefined, "Probaste muchas veces. Pedí un código nuevo."],
  ])("tres rechazos y el 429 del servidor (%s): casilleros vacíos y 'Mandame otro código'", async (_n, cabeceras, texto) => {
    const b = await hastaElCodigo({ [INICIAR]: [RECHAZO, RECHAZO, RECHAZO, errorDePrueba(429, "demasiados_intentos", cabeceras)] });
    for (let i = 0; i < 3; i++) {
      await userEvent.clear(campo());
      await userEvent.type(campo(), `12345${i}`);
      expect(await screen.findByRole("alert")).toHaveTextContent("Ese código no es");
      await waitFor(() => expect(campo()).not.toHaveAttribute("readonly"));
    }
    await userEvent.clear(campo());
    await userEvent.type(campo(), "999999");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(texto));
    expect(campo()).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: "Mandame otro código" }));
    expect(await screen.findByText("Listo, va otro.")).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(2);
  });

  it.each([
    ["503 servicio_ocupado", errorDePrueba(503, "servicio_ocupado", { "Retry-After": "3" }), /3 segundos/],
    ["404 no_disponible", errorDePrueba(404, "no_disponible"), /dejó de estar disponible/],
    ["403 origen_no_permitido", errorDePrueba(403, "origen_no_permitido"), /desde esta dirección/],
    ["422 parametros_invalidos", errorDePrueba(422, "parametros_invalidos"), /6 números/],
    ["500 error_interno", errorDePrueba(500, "error_interno"), /Algo salió mal/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s al canjear el código: avisa y no pierde el código", async (_n, error, mensaje) => {
    await hastaElCodigo({ [INICIAR]: [error] });
    await escribirCodigo("123456");
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(campo()).toHaveValue("123456");
  });

  it("'Reenviar código' aparece a los 30 segundos y manda otro al mismo email", async () => {
    const b = await hastaElCodigo({});
    expect(screen.queryByRole("button", { name: "Reenviar código" })).not.toBeInTheDocument();
    vi.setSystemTime(new Date(AHORA.getTime() + 31_000));
    await userEvent.click(await screen.findByRole("button", { name: "Reenviar código" }));
    expect(await screen.findByText("Listo, va otro.")).toBeInTheDocument();
    expect(screen.getByText(/Reenviar en (30|29) s/)).toBeInTheDocument();
    expect(cuerpos(b, CODIGOS)).toHaveLength(2);
  });

  it("si el reenvío choca con un tope, muestra lo que dice el servidor", async () => {
    await hastaElCodigo({ [CODIGOS]: [CODIGO_ENVIADO, errorDePrueba(429, "demasiados_pedidos", { "Retry-After": "90" })] });
    vi.setSystemTime(new Date(AHORA.getTime() + 31_000));
    await userEvent.click(await screen.findByRole("button", { name: "Reenviar código" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pediste demasiados códigos. Probá de nuevo en 2 minutos");
  });

  it("'Cambiar email' vuelve a los datos con todo cargado", async () => {
    const b = await hastaElCodigo({ [CODIGOS]: [CODIGO_ENVIADO, CODIGO_ENVIADO] });
    await userEvent.click(screen.getByRole("button", { name: "Cambiar email" }));
    expect(await screen.findByRole("heading", { name: "¿A nombre de quién?" })).toHaveFocus();
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    expect(screen.getByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toBeChecked();
    await enviarDatos();
    expect(await screen.findByLabelText(CAMPO_CODIGO)).toHaveValue("");
    expect(b.cuantas(CODIGOS)).toBe(2);
  });
});

describe("reservar: errores del pedido de reserva", () => {
  async function hastaLaReserva(rutas: Rutas) {
    const b = backend({ [SESION]: [CON_SESION], ...rutas });
    await llegarAlFormulario();
    await confirmarTurno();
    return b;
  }

  it("409 horario_ocupado: muestra las alternativas del servidor y elegir una confirma sin pedir otro código", async () => {
    const b = backend({
      [SESION]: [SIN_SESION, CON_SESION],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [RESERVAS]: [
        ocupadoConAlternativas([
          ["2026-12-18T11:00:00-03:00", IDS.lucia, "Lucía Fernández"],
          ["2026-12-19T10:00:00-03:00", IDS.lucia, "Lucía Fernández"],
        ]),
        reservaOut({ inicio: "2026-12-18T11:00:00-03:00" }),
      ],
    });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    const hoja = await screen.findByRole("dialog", { name: "Uy, ese horario se acaba de ocupar." });
    expect(within(hoja).getAllByRole("button").map((x) => x.textContent)).toEqual(["11:00", "sáb 19 · 10:00", "Ver todos los horarios", "Cerrar"]);
    await userEvent.click(within(hoja).getByRole("button", { name: "11:00" }));
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ inicio: "2026-12-18T11:00:00-03:00", profesional_id: IDS.lucia, nombre: "Ana Pérez", acepta_politica: true });
    expect(b.cuantas(CODIGOS)).toBe(1);
    expect(b.cuantas(INICIAR)).toBe(1);
  });

  it("cerrando la hoja queda el aviso, y 'Elegir otro horario' vuelve a la frase sin horario y con el motivo", async () => {
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
    const hoja = await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    expect(hoja).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Ese horario se acaba de ocupar. Elegí otro.");
    await userEvent.click(screen.getByRole("button", { name: "Elegir otro horario" }));
    expect(await screen.findByRole("button", { name: "Hora: elegí" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Ese horario se acaba de ocupar. Elegí otro.");
    expect(screen.getByRole("button", { name: "Dale, reservar" })).toBeDisabled();
  });

  async function reservarDespuesDelCodigo(respuesta: RespuestaFalsa) {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [respuesta] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
  }

  it("409 después del código: el foco queda en la hoja, Escape la cierra y el foco va al título", async () => {
    await reservarDespuesDelCodigo(errorDePrueba(409, "horario_ocupado"));
    const hoja = await screen.findByRole("dialog", { name: "Uy, ese horario se acaba de ocupar." });
    await screen.findByRole("heading", { name: "¿Lo confirmamos?" });
    expect(hoja).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(hoja).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "¿Lo confirmamos?" })).toHaveFocus();
  });

  it.each([
    ["nombre_invalido", "Nombre"],
    ["telefono_invalido", /WhatsApp|Teléfono/],
  ])("422 %s después del código: el foco queda en el campo con error", async (codigo, campo) => {
    await reservarDespuesDelCodigo(errorDePrueba(422, codigo));
    await screen.findByRole("heading", { name: "¿A nombre de quién?" });
    await waitFor(() => expect(screen.getByLabelText(campo)).toHaveFocus());
  });

  it("'Ver todos los horarios' desde la hoja abre la lista completa en la frase", async () => {
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Ver todos los horarios" }));
    const hoja = await screen.findByRole("dialog", { name: "Ver todos los horarios" });
    expect(await within(hoja).findByRole("radio", { name: "11:00" })).toBeInTheDocument();
  });

  it.each([
    ["422 anticipacion_insuficiente", errorDePrueba(422, "anticipacion_insuficiente")],
    ["422 fecha_fuera_de_rango", errorDePrueba(422, "fecha_fuera_de_rango")],
    ["422 inicio_invalido", errorDePrueba(422, "inicio_invalido")],
  ])("%s: dice que el horario ya no se puede reservar y vuelve a elegir", async (_n, error) => {
    await hastaLaReserva({ [RESERVAS]: [error] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario ya no se puede reservar. Elegí otro.");
    await userEvent.click(screen.getByRole("button", { name: "Elegir otro horario" }));
    expect(await screen.findByRole("button", { name: "Hora: elegí" })).toBeInTheDocument();
  });

  it("si el horario venció mientras la persona tardaba, lo avisa sin pedirle nada al servidor y vuelve a elegir", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    const confirmar = await screen.findByRole("button", { name: "Confirmar turno" });
    vi.setSystemTime(new Date("2026-12-18T10:05:00-03:00"));
    await userEvent.click(confirmar);
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario ya pasó. Elegí otro.");
    expect(b.cuantas(RESERVAS)).toBe(0);
    await userEvent.click(screen.getByRole("button", { name: "Elegir otro horario" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario ya pasó. Elegí otro.");
  });

  it("401 sesion_invalida tras el código: pide solo el email, sin mostrar lo escrito ni dar error", async () => {
    backend({
      [SESION]: [SIN_SESION],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [RESERVAS]: [errorDePrueba(401, "sesion_invalida")],
    });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    expect(await screen.findByText(VENCIO)).toHaveAttribute("role", "status");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    soloPideElEmail();
  });

  it("409 politica_desactualizada: pide recargar la página", async () => {
    const recargar = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, reload: recargar } as Location);
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "politica_desactualizada")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("La política de privacidad cambió mientras reservabas");
    await userEvent.click(screen.getByRole("button", { name: "Recargar la página" }));
    expect(recargar).toHaveBeenCalledTimes(1);
  });

  it("409 tope_de_turnos_activos: lo explica y deja volver", async () => {
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "tope_de_turnos_activos")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Ya tenés el máximo de turnos activos en este negocio");
    expect(screen.queryByRole("button", { name: "Confirmar turno" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Volver" })).toBeEnabled();
  });

  it("429 demasiadas_reservas: dice cuánto esperar", async () => {
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(429, "demasiadas_reservas", { "Retry-After": "1800" })] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Hiciste demasiadas reservas en poco tiempo. Probá de nuevo en 30 minutos.");
  });

  it.each([
    ["404 no_encontrado", errorDePrueba(404, "no_encontrado"), /servicio o profesional ya no está disponible/],
    ["403 origen_no_permitido", errorDePrueba(403, "origen_no_permitido"), /desde esta dirección/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s: informa", async (_n, error, mensaje) => {
    await hastaLaReserva({ [RESERVAS]: [error] });
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
  });

  it.each([
    ["503 operacion_para_reintentar", errorDePrueba(503, "operacion_para_reintentar", { "Retry-After": "1" }), /1 segundo/],
    ["503 base_no_disponible", errorDePrueba(503, "base_no_disponible"), /unos segundos|unos instantes/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s: ofrece reintentar el mismo pedido", async (_n, error, mensaje) => {
    const b = await hastaLaReserva({ [RESERVAS]: [error, reservaOut()] });
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
  });

  it.each([
    ["nombre_invalido", "nombre", "El nombre no es válido. Revisalo."],
    ["telefono_invalido", "telefono", "El teléfono no es válido. Revisalo."],
  ])("422 %s: muestra el formulario con el mensaje y conserva lo escrito", async (codigo, _campo, mensaje) => {
    backend({
      [SESION]: [SIN_SESION],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [RESERVAS]: [errorDePrueba(422, codigo)],
    });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    expect((await screen.findAllByText(mensaje)).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
  });

  it.each([
    ["500 error_interno", errorDePrueba(500, "error_interno")],
    ["sin conexión", "red"],
  ] as const)("%s: no se sabe si se guardó, solo se ofrece ver cómo quedó", async (_n, falla) => {
    let cortada = true;
    const b = await hastaLaReserva({
      [RESERVAS]: () => (falla === "red" ? Promise.reject(new TypeError("Failed to fetch")) : falla),
      [MIS_TURNOS]: () => (cortada ? Promise.reject(new TypeError("Failed to fetch")) : { cuerpo: { turnos: [], cancelados: [] } }),
    });
    expect(await noSabemos()).toHaveFocus();
    expect(screen.getByText("Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirmar|Reintentar|Reservar|Volver|No soy/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    expect(screen.getByRole("heading", { name: SIN_SABER })).toHaveFocus();
    cortada = false;
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Mis turnos" })).toHaveFocus());
    expect(b.cuantas(RESERVAS)).toBe(1);
  });
});

const profesionalesPedidos = (b: ReturnType<typeof instalarBackend>) => cuerpos(b, RESERVAS).map((c) => (c as { profesional_id: string | null }).profesional_id);
/** Los botones de la hoja que son horarios. */
const horariosDe = (hoja: HTMLElement) =>
  within(hoja)
    .getAllByRole("button")
    .map((b) => b.textContent)
    .filter((t) => /\d/.test(t ?? ""));

describe("horario tomado con un profesional elegido", () => {
  async function reservarConMateo(rutas: Rutas) {
    const b = backend({ [SESION]: [CON_SESION], ...rutas });
    abrirPagina();
    await elegirEnLaFrase(/^Profesional:/, "Mateo Ruiz");
    await screen.findByRole("button", { name: "Hora: 10:00" });
    await reservarLaFrase();
    await confirmarTurno();
    return { b, hoja: await screen.findByRole("dialog", { name: "Uy, ese horario se acaba de ocupar." }) };
  }

  it("muestra sus horarios sin nombre, sin volver a buscar, y reserva con esa persona", async () => {
    const { b, hoja } = await reservarConMateo({
      [RESERVAS]: [ocupadoConAlternativas([["2026-12-18T12:30:00-03:00", IDS.mateo, "Mateo Ruiz"]]), reservaOut()],
    });
    const consultas = b.cuantas(HUECOS);
    expect(within(hoja).getByText("Probá con estos:")).toBeInTheDocument();
    expect(horariosDe(hoja)).toEqual(["12:30"]);
    await userEvent.click(within(hoja).getByRole("button", { name: "12:30" }));
    await reservaHecha();
    expect(b.cuantas(HUECOS)).toBe(consultas);
    expect(profesionalesPedidos(b)).toEqual([IDS.mateo, IDS.mateo]);
  });

  it("si no tiene nada libre lo dice, nombra a cada quien y solo reserva con otra persona al tocarla", async () => {
    const { b, hoja } = await reservarConMateo({
      [RESERVAS]: [ocupadoConAlternativas([["2026-12-18T10:00:00-03:00", IDS.lucia, "Lucía Fernández"]], true), reservaOut()],
    });
    expect(within(hoja).getByText("Mateo Ruiz no tiene horarios libres. ¿Querés con otra persona?")).toBeInTheDocument();
    expect(horariosDe(hoja)).toEqual(["10:00 con Lucía Fernández"]);
    expect(b.cuantas(RESERVAS)).toBe(1);
    await userEvent.click(within(hoja).getByRole("button", { name: "10:00 con Lucía Fernández" }));
    await reservaHecha();
    expect(profesionalesPedidos(b)).toEqual([IDS.mateo, IDS.lucia]);
  });

  it("si con la otra persona falla, al volver la frase dice esa persona con ese horario", async () => {
    await reservarConMateo({
      [RESERVAS]: [
        ocupadoConAlternativas([["2026-12-18T11:00:00-03:00", IDS.lucia, "Lucía Fernández"]], true),
        errorDePrueba(429, "demasiadas_reservas"),
      ],
    });
    await userEvent.click(screen.getByRole("button", { name: "11:00 con Lucía Fernández" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("demasiadas reservas");
    await userEvent.click(screen.getByRole("button", { name: "Volver" }));
    expect(await screen.findByRole("button", { name: "Profesional: Lucía Fernández" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Hora: 11:00" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Tu turno" })).toHaveTextContent("con Lucía Fernández");
  });

  it("si el servidor no ofrece ninguno lo dice", async () => {
    const { hoja } = await reservarConMateo({ [RESERVAS]: [ocupadoConAlternativas([])] });
    expect(within(hoja).getByText("No encontramos otro horario libre cercano.")).toBeInTheDocument();
    expect(horariosDe(hoja)).toEqual([]);
  });
});

/** El servicio por defecto (corte, con dos profesionales) queda en "cualquiera". */
async function confirmarConCualquiera(rutas: Rutas) {
  const b = backend({ [SESION]: [CON_SESION], [HUECOS]: () => ({ cuerpo: huecosDePrueba([INICIO]) }), ...rutas });
  abrirPagina();
  await screen.findByRole("button", { name: "Profesional: cualquiera" });
  await reservarLaFrase();
  await confirmarTurno();
  return b;
}

describe("reservar con 'Cualquiera'", () => {
  it("manda el profesional nulo y el talón muestra a quien asignó el servidor", async () => {
    const b = await confirmarConCualquiera({ [RESERVAS]: [reservaOut({ profesional: "Mateo Ruiz" })] });
    await reservaHecha();
    expect(profesionalesPedidos(b)).toEqual([null]);
    expect(screen.getByRole("article", { name: "Tu turno" })).toHaveTextContent("con Mateo Ruiz");
  });

  it("horario tomado: un solo pedido y las alternativas del servidor con nombre; tocar una reserva con esa persona", async () => {
    const b = await confirmarConCualquiera({
      [RESERVAS]: [
        ocupadoConAlternativas([
          ["2026-12-18T11:00:00-03:00", IDS.lucia, "Lucía Fernández"],
          ["2026-12-18T12:00:00-03:00", IDS.mateo, "Mateo Ruiz"],
        ]),
        reservaOut({ profesional: "Mateo Ruiz" }),
      ],
    });
    const hoja = await screen.findByRole("dialog", { name: "Uy, ese horario se acaba de ocupar." });
    expect(within(hoja).getByText("Probá con estos:")).toBeInTheDocument();
    expect(horariosDe(hoja)).toEqual(["11:00 con Lucía Fernández", "12:00 con Mateo Ruiz"]);
    expect(b.cuantas(RESERVAS)).toBe(1);
    await userEvent.click(within(hoja).getByRole("button", { name: "12:00 con Mateo Ruiz" }));
    await reservaHecha();
    expect(profesionalesPedidos(b)).toEqual([null, IDS.mateo]);
  });
});

describe("Volver y Atrás después del código", () => {
  let atras = () => {};
  function Atras() {
    const navegar = useNavigate();
    atras = () => void navegar(-1);
    return null;
  }

  async function hastaDespuesDelCodigo(rutas: Rutas) {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], ...rutas });
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
        <Atras />
      </MemoryRouter>,
    );
    await reservarLaFrase();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
  }

  const esLaFrase = () => screen.findByRole("button", { name: "Dale, reservar" });
  const esDatos = () => screen.findByRole("button", { name: "Mandame el código" });

  it("sesión vencida: del código nuevo se vuelve a pedir el email y después a la frase", async () => {
    await hastaDespuesDelCodigo({ [RESERVAS]: [errorDePrueba(401, "sesion_invalida")] });
    await esDatos();
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    act(() => atras());
    await esDatos();
    expect(screen.queryByLabelText(CAMPO_CODIGO)).not.toBeInTheDocument();
    act(() => atras());
    expect(await esLaFrase()).toBeInTheDocument();
  });

  it("'No soy {nombre}' después del código: un solo Atrás vuelve a la frase", async () => {
    await hastaDespuesDelCodigo({ [RESERVAS]: [errorDePrueba(429, "demasiadas_reservas")], [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }] });
    await userEvent.click(await screen.findByRole("button", { name: /^No soy/ }));
    await esDatos();
    act(() => atras());
    expect(await esLaFrase()).toBeInTheDocument();
  });

  it.each(["Volver", "Atrás"])("si la reserva falla, el primer %s cambia de pantalla", async (como) => {
    await hastaDespuesDelCodigo({ [RESERVAS]: [errorDePrueba(429, "demasiadas_reservas")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("demasiadas reservas");
    if (como === "Volver") await userEvent.click(screen.getByRole("button", { name: "Volver" }));
    else act(() => atras());
    expect(await esLaFrase()).toBeInTheDocument();
  });
});

describe("volver a la frase", () => {
  it("'Volver' conserva el horario elegido y lo escrito", async () => {
    backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await userEvent.type(await screen.findByLabelText("Nombre"), "Ana Pérez");
    await userEvent.click(screen.getByRole("button", { name: "Volver" }));
    expect(await screen.findByRole("button", { name: "Hora: 10:00" })).toBeInTheDocument();
    await elegirHora("11:00");
    await reservarLaFrase();
    expect(await screen.findByLabelText("Nombre")).toHaveValue("Ana Pérez");
    expect(screen.getByRole("article", { name: "Tu turno" })).toHaveTextContent("11:00");
  });

  it("Atrás del navegador vuelve un paso por vez sin perder lo escrito", async () => {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    let volver = () => {};
    function Atras() {
      const navegar = useNavigate();
      volver = () => void navegar(-1);
      return null;
    }
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
        <Atras />
      </MemoryRouter>,
    );
    await reservarLaFrase();
    await escribirDatos();
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    act(() => volver());
    expect(await screen.findByRole("heading", { name: "¿A nombre de quién?" })).toBeInTheDocument();
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    act(() => volver());
    expect(await screen.findByRole("button", { name: "Dale, reservar" })).toBeInTheDocument();
    await reservarLaFrase();
    expect(await screen.findByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
  });
});

describe("verificación anti-bots (Turnstile)", () => {
  interface OpcionesFalsas {
    callback: (token: string) => void;
    "refresh-expired"?: string;
    theme?: string;
    size?: string;
    action: string;
    "expired-callback": () => void;
    "error-callback": () => void;
  }
  let opciones: OpcionesFalsas | null = null;
  const reset = vi.fn();
  const remove = vi.fn();

  function activar() {
    opciones = null;
    reset.mockClear();
    remove.mockClear();
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    window.turnstile = {
      render: vi.fn((_c: HTMLElement, o: OpcionesFalsas) => {
        opciones = o;
        return "widget-1";
      }),
      reset,
      remove,
    };
  }

  const resolver = async (token: string) => {
    await waitFor(() => expect(opciones).not.toBeNull());
    act(() => opciones!.callback(token));
  };

  const boton = () => screen.getByRole("button", { name: "Mandame el código" });
  const FALLA = "No pudimos verificar que sos una persona. Probá de nuevo.";

  it("sin site key no hay widget ni token", async () => {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    expect(screen.queryByTestId("turnstile")).not.toBeInTheDocument();
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: null }]);
  });

  it("va entre la casilla y el botón, flexible y claro; tocar sin verificar lo pide; verificado, manda el token", async () => {
    activar();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    const widget = await screen.findByTestId("turnstile");
    const casilla = screen.getByRole("checkbox", { name: /política de privacidad/ });
    expect(casilla.compareDocumentPosition(widget) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(widget.compareDocumentPosition(boton()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(boton()).toBeEnabled();
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent("Falta la verificación. Completá el recuadro.");
    expect(b.cuantas(CODIGOS)).toBe(0);
    await resolver("token-1");
    expect(opciones).toMatchObject({ action: "pedir_codigo", theme: "light", size: "flexible" });
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-1" }]);
  });

  it("si el pedido falla reinicia el desafío (el token es de un solo uso) y hay que resolverlo de nuevo", async () => {
    activar();
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [errorDePrueba(400, "turnstile_invalido"), CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent(FALLA);
    expect(reset).toHaveBeenCalledWith("widget-1");
    expect(screen.getByLabelText("Nombre")).toHaveValue("Ana Pérez");
    await enviarDatos();
    expect(await screen.findByText("Falta la verificación. Completá el recuadro.")).toBeInTheDocument();
  });

  it("una validación local fallida no gasta el token", async () => {
    activar();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos("ana@");
    await resolver("token-1");
    await enviarDatos();
    expect(await screen.findByText("Revisá el email.")).toBeInTheDocument();
    expect(reset).not.toHaveBeenCalled();
    await userEvent.clear(screen.getByLabelText("Email"));
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-1" }]);
  });

  it.each(["expired-callback", "error-callback"] as const)("%s: avisa, reinicia el widget y un token nuevo limpia el aviso", async (evento) => {
    activar();
    backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await resolver("token-1");
    act(() => opciones![evento]());
    expect(await screen.findByRole("alert")).toHaveTextContent(FALLA);
    expect(reset).toHaveBeenCalledWith("widget-1");
    act(() => opciones!.callback("token-2"));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("reenviar muestra una verificación nueva, sobre el enlace, y manda su token", async () => {
    activar();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    await enviarDatos();
    await screen.findByLabelText(CAMPO_CODIGO);
    expect(screen.queryByTestId("turnstile")).not.toBeInTheDocument();
    vi.setSystemTime(new Date(AHORA.getTime() + 31_000));
    opciones = null;
    await userEvent.click(await screen.findByRole("button", { name: "Reenviar código" }));
    expect(await screen.findByTestId("turnstile")).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(1);
    await resolver("token-2");
    expect(await screen.findByText("Listo, va otro.")).toBeInTheDocument();
    expect(screen.queryByTestId("turnstile")).not.toBeInTheDocument();
    expect(cuerpos(b, CODIGOS)[1]).toEqual({ email: "ana@ejemplo.com", turnstile_token: "token-2" });
  });

  it("con sesión no se pide la verificación", async () => {
    activar();
    backend({ [SESION]: [CON_SESION] });
    await llegarAlFormulario();
    await screen.findByRole("button", { name: "Confirmar turno" });
    expect(screen.queryByTestId("turnstile")).not.toBeInTheDocument();
  });
});

describe("accesibilidad del recorrido", () => {
  it("cada paso lleva el foco a su título", async () => {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await waitFor(() => expect(screen.getByRole("heading", { name: "¿A nombre de quién?" })).toHaveFocus());
    await escribirDatos();
    await enviarDatos();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Revisá tu email" })).toHaveFocus());
    await userEvent.click(screen.getByRole("button", { name: "Cambiar email" }));
    await userEvent.click(await screen.findByRole("button", { name: "Volver" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Reservá tu turno" })).toHaveFocus());
  });
});

describe("reintento seguro de la reserva (Idempotency-Key)", () => {
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
  const RED = "red";

  /** Responde en orden; `RED` hace caer el pedido como una conexión cortada (el `fetch` se rechaza). */
  function secuencia(pasos: (RespuestaFalsa | typeof RED)[]) {
    let i = 0;
    return (): RespuestaFalsa | Promise<RespuestaFalsa> => {
      const paso = pasos[Math.min(i++, pasos.length - 1)];
      if (paso === RED) return Promise.reject(new TypeError("Failed to fetch"));
      return paso ?? {};
    };
  }

  const pedidos = (b: ReturnType<typeof instalarBackend>) => b.llamadas.filter((l) => l.clave === RESERVAS);
  const claves = (b: ReturnType<typeof instalarBackend>) => pedidos(b).map((l) => l.headers.get("Idempotency-Key"));
  const confirmar = confirmarTurno;
  /** Después de no saber: mirar, volver a la frase y confirmar el mismo horario. */
  const reintentar = async () => {
    await verYVolverALaFrase();
    await reservarLaFrase();
    await confirmar();
  };

  it("cada reserva manda una clave UUID en Idempotency-Key", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await reservaHecha();
    expect(claves(b)).toHaveLength(1);
    expect(claves(b)[0]).toMatch(UUID);
  });

  it("si la conexión se corta y vuelve a intentar después de mirar, va la misma clave y el mismo cuerpo", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await noSabemos();
    await reintentar();
    await waitFor(() => expect(b.cuantas(RESERVAS)).toBe(2));
    await noSabemos();
    await reintentar();
    await reservaHecha();
    const [a, segunda, tercera] = claves(b);
    expect(a).toMatch(UUID);
    expect(segunda).toBe(a);
    expect(tercera).toBe(a);
    const [c1, c2, c3] = cuerpos(b, RESERVAS);
    expect(c2).toEqual(c1);
    expect(c3).toEqual(c1);
  });

  it("quien reservó con el código y vuelve ya con sesión manda el mismo cuerpo, con lo que había escrito", async () => {
    let sesiones = 0;
    const b = backend({
      [SESION]: () => (sesiones++ === 0 ? SIN_SESION : CON_SESION),
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [RESERVAS]: secuencia([RED, reservaOut()]),
    });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await noSabemos();
    await reintentar();
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ nombre: "Ana Pérez" });
    expect(claves(b)[1]).toBe(claves(b)[0]);
  });

  describe("cuando el servidor no contesta a tiempo", () => {
    it("dice que no se sabe, sin afirmar que falló, y al mirar y volver no duplica el turno", async () => {
      acortarTiempoMaximo();
      let n = 0;
      const b = backend({
        [SESION]: [CON_SESION],
        [RESERVAS]: (url, cuerpo) => (n++ === 0 ? SIN_RESPUESTA(url, cuerpo) : { ...reservaOut(), headers: { "Idempotent-Replayed": "true" } }),
      });
      await llegarAlFormulario();
      await confirmar();
      await noSabemos();
      expect(document.body).not.toHaveTextContent(/tardó demasiado|no se pudo reservar/i);
      await reintentar();
      await reservaHecha();
      expect(new Set(claves(b)).size).toBe(1);
      expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
    });
  });

  it("un servidor que contesta con un error que no se entiende conserva la clave", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(500, "error_interno"), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await noSabemos();
    await reintentar();
    await reservaHecha();
    expect(new Set(claves(b)).size).toBe(1);
    expect(b.cuantas(RESERVAS)).toBe(2);
  });

  it("la respuesta repetida (Idempotent-Replayed) muestra el mismo turno ya creado", async () => {
    const b = backend({
      [SESION]: [CON_SESION],
      [RESERVAS]: secuencia([RED, { ...reservaOut({ profesional: "Lucía Fernández" }), headers: { "Idempotent-Replayed": "true" } }]),
    });
    await llegarAlFormulario();
    await confirmar();
    await noSabemos();
    await reintentar();
    await reservaHecha();
    expect(screen.getByRole("article", { name: "Tu turno" })).toHaveTextContent("Lucía Fernández");
    expect(screen.getByText("Tu turno está confirmado.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(new Set(claves(b)).size).toBe(1);
  });

  it("un doble toque en Reintentar manda un solo pedido más, con la misma clave", async () => {
    const reserva = retenida();
    let n = 0;
    const b = backend({
      [SESION]: [CON_SESION],
      [RESERVAS]: () => (n++ === 0 ? errorDePrueba(409, "reserva_no_completada") : reserva.manejar()),
    });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    await userEvent.dblClick(screen.getByRole("button", { name: "Reintentar" }));
    await reserva.soltar(reservaOut());
    await reservaHecha();
    expect(b.cuantas(RESERVAS)).toBe(2);
    expect(new Set(claves(b)).size).toBe(1);
  });

  it("un doble toque en confirmar manda un solo pedido, con una sola clave", async () => {
    const reserva = retenida();
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: reserva.manejar });
    await llegarAlFormulario();
    await userEvent.dblClick(await screen.findByRole("button", { name: "Confirmar turno" }));
    await reserva.soltar(reservaOut());
    await reservaHecha();
    expect(claves(b)).toHaveLength(1);
    expect(claves(b)[0]).toMatch(UUID);
  });

  it("al elegir otro horario después de un corte, la clave es otra", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await verYVolverALaFrase();
    await elegirHora("11:00");
    await reservarLaFrase();
    await confirmar();
    await reservaHecha();
    const [primera, segunda] = claves(b);
    expect(primera).toMatch(UUID);
    expect(segunda).toMatch(UUID);
    expect(segunda).not.toBe(primera);
    expect((cuerpos(b, RESERVAS)[1] as { inicio: string }).inicio).toBe("2026-12-18T11:00:00-03:00");
  });

  it("al volver a confirmar el mismo horario después de un corte, la clave se conserva", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await verYVolverALaFrase();
    await reservarLaFrase();
    await confirmar();
    await reservaHecha();
    const [primera, segunda] = claves(b);
    expect(segunda).toBe(primera);
  });

  it("al hacer otra reserva después de terminar, la clave es otra", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await reservaHecha();
    await userEvent.click(screen.getByRole("button", { name: "Hacer otra reserva" }));
    await reservarLaFrase();
    await confirmar();
    await waitFor(() => expect(b.cuantas(RESERVAS)).toBe(2));
    const [primera, segunda] = claves(b);
    expect(segunda).toMatch(UUID);
    expect(segunda).not.toBe(primera);
  });

  it.each([
    ["reintentar_reserva", "No se va a duplicar"],
    ["reserva_no_completada", "No se va a duplicar"],
  ])("409 %s: se puede reintentar con la misma clave", async (codigo, aviso) => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(409, codigo), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    expect(await screen.findByRole("alert")).toHaveTextContent(new RegExp(aviso, "i"));
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await reservaHecha();
    expect(new Set(claves(b)).size).toBe(1);
    expect(b.cuantas(RESERVAS)).toBe(2);
  });

  it("409 reserva_ya_no_vigente: lo explica y 'Reservar de nuevo' manda una clave nueva", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(409, "reserva_ya_no_vigente"), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese turno ya no está vigente");
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reservar de nuevo" }));
    await reservaHecha();
    const [primera, segunda] = claves(b);
    expect(segunda).toMatch(UUID);
    expect(segunda).not.toBe(primera);
    expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
  });

  it.each([
    ["clave_reutilizada", 409],
    ["clave_idempotencia_invalida", 422],
  ])("%s: ofrece reservar de nuevo con una clave nueva, sin quedar colgado", async (codigo, estado) => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(estado, codigo), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    expect(await screen.findByRole("alert")).toHaveTextContent("de nuevo");
    await userEvent.click(screen.getByRole("button", { name: "Reservar de nuevo" }));
    await reservaHecha();
    const [primera, segunda] = claves(b);
    expect(segunda).not.toBe(primera);
  });

  it("si la ficha pide datos (422) y se completan, el pedido cambia y la clave también", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(422, "datos_requeridos"), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    await escribirDatos();
    await userEvent.click(screen.getByRole("button", { name: "Confirmar turno" }));
    await reservaHecha();
    const [primera, segunda] = claves(b);
    expect(segunda).not.toBe(primera);
  });

  it("la clave no se guarda en el navegador", async () => {
    backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await noSabemos();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    await reintentar();
    await reservaHecha();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(document.location.search + document.location.hash).toBe("");
  });

  describe("con 'Cualquiera'", () => {
    it("el reintento tras un corte manda el mismo cuerpo sin profesional y la misma clave", async () => {
      const b = await confirmarConCualquiera({ [RESERVAS]: secuencia([RED, reservaOut()]) });
      await noSabemos();
      await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
      await userEvent.click(await screen.findByRole("link", { name: "Sacar otro turno" }));
      await screen.findByRole("button", { name: "Profesional: cualquiera" });
      await reservarLaFrase();
      await confirmarTurno();
      await reservaHecha();
      expect(profesionalesPedidos(b)).toEqual([null, null]);
      expect(new Set(claves(b)).size).toBe(1);
    });

    it("elegir una alternativa es otro pedido, con una clave nueva", async () => {
      const b = await confirmarConCualquiera({
        [RESERVAS]: [ocupadoConAlternativas([["2026-12-18T11:00:00-03:00", IDS.mateo, "Mateo Ruiz"]]), reservaOut()],
      });
      await userEvent.click(await screen.findByRole("button", { name: "11:00 con Mateo Ruiz" }));
      await reservaHecha();
      const [primera, segunda] = claves(b);
      expect(segunda).toMatch(UUID);
      expect(segunda).not.toBe(primera);
    });
  });
});

describe("dispositivo compartido: con quién se reserva y \"No soy yo\"", () => {
  const CON_EMAIL: RespuestaFalsa = { cuerpo: { autenticada: true, email_enmascarado: "f***@gmail.com", expira_en_seg: 2_000_000 } };
  const SIN_EMAIL: RespuestaFalsa = { cuerpo: { autenticada: true, email_enmascarado: null, expira_en_seg: 2_000_000 } };
  const CERRADA: RespuestaFalsa = { cuerpo: { estado: "sesion_cerrada" } };
  const noSoyYo = () => userEvent.click(screen.getByRole("button", { name: "No soy yo" }));
  const claveDe = (b: ReturnType<typeof instalarBackend>) => b.llamadas.filter((l) => l.clave === RESERVAS).map((l) => l.headers.get("Idempotency-Key"));

  it("sin datos de la ficha muestra el email enmascarado tal cual viene", async () => {
    const b = backend({ [SESION]: [CON_EMAIL], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    expect(await screen.findByText("f***@gmail.com")).toBeInTheDocument();
    await confirmarTurno();
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)).toHaveLength(1);
    expect(b.cuantas(CERRAR)).toBe(0);
  });

  it("el email y el botón son legibles por lector de pantalla y alcanzables con teclado", async () => {
    backend({ [SESION]: [CON_EMAIL] });
    await llegarAlFormulario();
    const boton = await screen.findByRole("button", { name: "No soy yo" });
    expect(boton).toBeEnabled();
    expect(boton.tagName).toBe("BUTTON");
    await userEvent.tab();
    await userEvent.tab();
    await userEvent.tab();
    expect(document.body).toContainElement(document.activeElement as HTMLElement);
    boton.focus();
    expect(boton).toHaveFocus();
    await userEvent.keyboard("{Enter}");
  });

  it("sin email enmascarado dice que ya ingresó en este dispositivo y ofrece \"No soy yo\"", async () => {
    backend({ [SESION]: [SIN_EMAIL] });
    await llegarAlFormulario();
    expect(await screen.findByText("Ya ingresaste en este dispositivo.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No soy yo" })).toBeInTheDocument();
  });

  it("\"No soy yo\" cierra la sesión y vuelve al ingreso con los datos vacíos", async () => {
    const b = backend({ [SESION]: [CON_EMAIL], [CERRAR]: [CERRADA] });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    await noSoyYo();
    expect(await screen.findByRole("button", { name: "Mandame el código" })).toBeInTheDocument();
    expect(b.cuantas(CERRAR)).toBe(1);
    expect(screen.queryByText("f***@gmail.com")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Nombre")).toHaveValue("");
    expect(b.cuantas(RESERVAS)).toBe(0);
  });

  it("\"No soy yo\" descarta el intento: la próxima reserva lleva otra clave", async () => {
    const RED = { status: 503, cuerpo: { detail: { codigo: "servicio_no_disponible", mensaje: "x" } } } satisfies RespuestaFalsa;
    const b = backend({
      [SESION]: [CON_EMAIL],
      [RESERVAS]: [RED, RED, reservaOut()],
      [CERRAR]: [CERRADA],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    await llegarAlFormulario();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar turno" }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await screen.findByRole("alert");
    const [primera, segunda] = claveDe(b);
    expect(segunda).toBe(primera);
    await userEvent.click(screen.getByRole("button", { name: "Volver" }));
    await reservarLaFrase();
    await userEvent.click(await screen.findByRole("button", { name: "No soy yo" }));
    await screen.findByRole("button", { name: "Mandame el código" });
    expect(b.cuantas(CERRAR)).toBe(1);
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await reservaHecha();
    const claves = claveDe(b);
    expect(claves).toHaveLength(3);
    expect(claves[2]).not.toBe(primera);
  });

  it("si cerrar la sesión falla, avisa y la pantalla no queda trabada: se puede reintentar o confirmar", async () => {
    const b = backend({
      [SESION]: [CON_EMAIL],
      [CERRAR]: [{ status: 500, cuerpo: { detail: { codigo: "error_interno", mensaje: "x" } } }, CERRADA],
      [RESERVAS]: [reservaOut()],
    });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    await noSoyYo();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos cerrar la sesión");
    expect(screen.getByRole("button", { name: "No soy yo" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Confirmar turno" })).toBeEnabled();
    expect(screen.getByText("f***@gmail.com")).toBeInTheDocument();
    await noSoyYo();
    expect(await screen.findByRole("button", { name: "Mandame el código" })).toBeInTheDocument();
    expect(b.cuantas(CERRAR)).toBe(2);
  });

  it("un doble toque en \"No soy yo\" cierra una sola vez", async () => {
    const b = backend({ [SESION]: [CON_EMAIL], [CERRAR]: [CERRADA] });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    const boton = screen.getByRole("button", { name: "No soy yo" });
    await userEvent.dblClick(boton);
    await screen.findByRole("button", { name: "Mandame el código" });
    expect(b.cuantas(CERRAR)).toBe(1);
  });

  it("si la sesión ya había vencido (401 al cerrar), vuelve igual al ingreso", async () => {
    backend({ [SESION]: [CON_EMAIL], [CERRAR]: [SIN_SESION] });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    await noSoyYo();
    expect(await screen.findByRole("button", { name: "Mandame el código" })).toBeInTheDocument();
  });
});

describe("el foco y las hojas de la reserva", () => {
  let atras = () => {};
  function Atras() {
    const navegar = useNavigate();
    atras = () => void navegar(-1);
    return null;
  }
  const montar = (rutas: Rutas) => {
    backend(rutas);
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
        <Atras />
      </MemoryRouter>,
    );
  };
  const tocar = async (nombre: RegExp | string) => userEvent.click(await screen.findByRole("button", { name: nombre }));
  const enLaHoja = async (nombre: RegExp | string) => userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: nombre }));

  const desdeLaFrase = (boton: RegExp) => async () => {
    montar({ [SESION]: [SIN_SESION] });
    await screen.findByRole("button", { name: "Hora: 10:00" });
    await tocar(boton);
  };
  const reservarHasta = async (rutas: Rutas) => {
    montar(rutas);
    await elegirEnLaFrase(/^Servicio:/, /^Color/);
    await screen.findByRole("button", { name: "Hora: 10:00" });
    await reservarLaFrase();
  };
  const ocupadoConSesion = async () => {
    await reservarHasta({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
    await confirmarTurno();
  };
  const ocupadoTrasElCodigo = async () => {
    await reservarHasta({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
  };
  const todosDesdeOcupado = (abrir: () => Promise<void>) => async () => {
    await abrir();
    await screen.findByRole("dialog");
    await enLaHoja("Ver todos los horarios");
    await screen.findByRole("dialog", { name: "Ver todos los horarios" });
  };

  const HOJAS: [string, () => Promise<void>][] = [
    ["servicio", desdeLaFrase(/^Servicio:/)],
    ["profesional", desdeLaFrase(/^Profesional:/)],
    ["día", desdeLaFrase(/^Día:/)],
    ["hora", desdeLaFrase(/^Hora:/)],
    ["todos los horarios", desdeLaFrase(/^Ver todos los horarios$/)],
    ["horario ocupado con sesión", ocupadoConSesion],
    ["horario ocupado tras el código", ocupadoTrasElCodigo],
    ["todos, desde ocupado con sesión", todosDesdeOcupado(ocupadoConSesion)],
    ["todos, desde ocupado tras el código", todosDesdeOcupado(ocupadoTrasElCodigo)],
  ];
  const CIERRES: [string, (hoja: HTMLElement) => Promise<void>][] = [
    ["Escape", async () => { await userEvent.keyboard("{Escape}"); }],
    ["Cerrar", () => enLaHoja("Cerrar")],
    ["el velo", (hoja) => userEvent.click(hoja.parentElement!)],
  ];

  it.each(HOJAS.flatMap(([hoja, abrir]) => CIERRES.map(([cierre, cerrar]) => [hoja, cierre, abrir, cerrar] as const)))(
    "hoja %s, cerrada con %s: el foco está adentro y después no queda en el body",
    async (_hoja, _cierre, abrir, cerrar) => {
      await abrir();
      const hoja = await screen.findByRole("dialog");
      await waitFor(() => expect(hoja).toContainElement(document.activeElement as HTMLElement));
      await cerrar(hoja);
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(document.activeElement).not.toBe(document.body);
    },
  );

  it.each([
    ["servicio", /^Servicio:/, /^Color/],
    ["profesional", /^Profesional:/, /Lucía/],
    ["hora", /^Hora:/, "11:00"],
  ])("elegir en la hoja de %s la cierra y el foco no queda en el body", async (_n, boton, opcion) => {
    await desdeLaFrase(boton)();
    await enLaHoja(opcion);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(document.activeElement).not.toBe(document.body);
  });

  it("Atrás con la hoja de horario ocupado abierta: se cierra y el foco va al título de la frase", async () => {
    await ocupadoConSesion();
    await screen.findByRole("dialog");
    act(() => atras());
    await waitFor(() => expect(screen.getByRole("heading", { name: "Reservá tu turno" })).toHaveFocus());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["Volver", () => tocar("Volver")],
    ["Atrás", async () => act(() => atras())],
  ])("%s desde la confirmación: el foco va al título de la frase", async (_n, salir) => {
    await reservarHasta({ [SESION]: [CON_SESION] });
    await screen.findByRole("button", { name: "Confirmar turno" });
    await salir();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Reservá tu turno" })).toHaveFocus());
  });

  it.each([
    ["la sesión vencida", async () => confirmarTurno()],
    ["No soy", async () => tocar(/^No soy/)],
  ])("%s: el foco va al título del paso de datos", async (_n, accion) => {
    await reservarHasta({
      [SESION]: [CON_SESION],
      [MIS_DATOS]: [{ cuerpo: { nombre: "Ana Pérez", telefono: "+5491155500101", email: "ana@ejemplo.com", canales: [], politica: null, lista_espera: [] } }],
      [RESERVAS]: [errorDePrueba(401, "sesion_invalida")],
      [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }],
    });
    await screen.findByRole("button", { name: "Confirmar turno" });
    await accion();
    await waitFor(() => expect(screen.getByRole("heading", { name: "¿A nombre de quién?" })).toHaveFocus());
  });
});

describe("vence la sesión: lo escrito es de quien la tenía", () => {
  const SESION_VENCIDA = errorDePrueba(401, "sesion_invalida");
  const claves = (b: ReturnType<typeof instalarBackend>) =>
    b.llamadas.filter((l) => l.clave === RESERVAS).map((l) => l.headers.get("Idempotency-Key"));

  /** Ana reserva con su código; el alta no responde bien (según `reservas`) hasta que la sesión vence. */
  async function anaYVence(reservas: Rutas[string], extra: Rutas = {}) {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: reservas, ...extra });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    return b;
  }

  async function ingresarCon(email: string) {
    await userEvent.type(screen.getByLabelText("Email"), email);
    await enviarDatos();
  }

  it("entra otra persona: se borra todo, y su reserva sale con sus datos y otra clave", async () => {
    const alta = retenida();
    let n = 0;
    const b = await anaYVence(() => (n++ === 0 ? SESION_VENCIDA : alta.manejar()));
    await screen.findByText(VENCIO);
    soloPideElEmail();
    await ingresarCon("beto@ejemplo.com");
    expect(await screen.findByText("Para seguir, completá tus datos.")).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(1);
    expect(screen.getByLabelText("Email")).toHaveValue("beto@ejemplo.com");
    expect(screen.getByLabelText("Nombre")).toHaveValue("");
    expect(screen.getByLabelText("WhatsApp")).toHaveValue("");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).not.toBeChecked();

    await userEvent.type(screen.getByLabelText("Nombre"), "Beto Gómez");
    await userEvent.type(screen.getByLabelText("WhatsApp"), "11 5550-0202");
    await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
    await enviarDatos();
    await escribirCodigo("123456");
    await alta.llego;
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ nombre: "Beto Gómez" });
    expect(claves(b)[1]).not.toBe(claves(b)[0]);
    await alta.soltar(errorDePrueba(500, "error_interno"));
    await noSabemos();
    expect(document.body.textContent).not.toMatch(/Ana Pérez|ana@ejemplo/i);
  });

  it("vuelve la misma persona: tras el código reserva con lo suyo y la misma clave", async () => {
    const alta = retenida();
    let n = 0;
    // El primer intento se corta (pudo haberse creado) y el reintento encuentra la sesión vencida.
    const b = await anaYVence(() => (n++ === 0 ? errorDePrueba(409, "reserva_no_completada") : n === 2 ? SESION_VENCIDA : alta.manejar()));
    await userEvent.click(await screen.findByRole("button", { name: "Reintentar" }));
    await screen.findByText(VENCIO);
    soloPideElEmail();
    await ingresarCon("Ana@Ejemplo.com");
    await screen.findByLabelText(CAMPO_CODIGO);
    // Hasta confirmar el código no vuelve a verse nada.
    expect(document.body.textContent).not.toMatch(/Ana Pérez|5550-?0101/);
    await escribirCodigo("123456");
    await alta.llego;
    expect(cuerpos(b, RESERVAS)[2]).toEqual(cuerpos(b, RESERVAS)[0]);
    expect(claves(b)[2]).toBe(claves(b)[0]);
    await alta.soltar(errorDePrueba(409, "reserva_no_completada"));
    await userEvent.click(await screen.findByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(b.cuantas(RESERVAS)).toBe(4));
    expect(claves(b)[3]).toBe(claves(b)[0]);
  });

  it("si al volver no se pueden leer sus datos, la reserva sigue saliendo con lo que escribió", async () => {
    let sesiones = 0;
    const b = await anaYVence([reservaOut(), reservaOut()], {
      // Antes del código no hay sesión; de ahí en más hay, pero la ficha no se puede leer.
      [SESION]: () => (sesiones++ === 0 ? SIN_SESION : CON_SESION),
      [MIS_DATOS]: [errorDePrueba(500, "error_interno")],
    });
    await reservaHecha();
    await userEvent.click(screen.getByRole("button", { name: "Hacer otra reserva" }));
    await reservarLaFrase();
    await confirmarTurno();
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
  });

  it("tras un corte, volver a la frase sin poder leer sus datos conserva la clave del intento", async () => {
    let sesiones = 0;
    const b = await anaYVence([errorDePrueba(409, "reserva_no_completada"), reservaOut()], {
      [SESION]: () => (sesiones++ === 0 ? SIN_SESION : CON_SESION),
      [MIS_DATOS]: [errorDePrueba(500, "error_interno")],
    });
    await screen.findByRole("button", { name: "Reintentar" });
    await userEvent.click(screen.getByRole("button", { name: "Volver" }));
    await reservarLaFrase();
    await confirmarTurno();
    await reservaHecha();
    expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
    expect(claves(b)[1]).toBe(claves(b)[0]);
  });

  it("después de «Hacer otra reserva», con la sesión vencida no se ve lo de la anterior", async () => {
    let sesiones = 0;
    await anaYVence([reservaOut()], {
      // Antes del código no hay sesión; después de reservar se consulta por el email; al volver ya venció.
      [SESION]: () => (sesiones++ === 1 ? CON_SESION : SIN_SESION),
    });
    await reservaHecha();
    await userEvent.click(screen.getByRole("button", { name: "Hacer otra reserva" }));
    await reservarLaFrase();
    await screen.findByText(VENCIO);
    soloPideElEmail();
  });

  it("la lista de espera abierta con la sesión vencida tampoco muestra lo de la anterior", async () => {
    let sesiones = 0;
    await anaYVence([reservaOut()], { [SESION]: () => (sesiones++ === 1 ? CON_SESION : SIN_SESION) });
    await reservaHecha();
    await userEvent.click(screen.getByRole("button", { name: "Hacer otra reserva" }));
    await userEvent.click(await screen.findByRole("button", { name: /Anotate en la lista de espera/ }));
    const hoja = screen.getByRole("dialog");
    expect(await within(hoja).findByLabelText("Nombre")).toHaveValue("");
    expect(within(hoja).getByLabelText("WhatsApp")).toHaveValue("");
    expect(within(hoja).getByLabelText("Email")).toHaveValue("");
    expect(within(hoja).getByRole("checkbox")).not.toBeChecked();
  });
});

describe("títulos con nombres largos: la letra se achica en la pantalla", () => {
  it("el nombre del negocio y las palabras de la frase", async () => {
    simularTitulos();
    backend({});
    abrirPagina();
    const palabra = await screen.findByRole("button", { name: /^Servicio:/ });
    expect(palabra.style.fontSize).toBe("30px");
    expect(screen.getByRole("heading", { level: 1 }).style.fontSize).toBe("30px");
  });

  it("el 'Listo, {nombre}.' de la reserva", async () => {
    simularTitulos();
    backend({ [SESION]: [CON_SESION], [MIS_DATOS]: [{ cuerpo: { nombre: "Lucía Pérez", telefono: "+5491155500101", email: "lucia@mail.com", canales: [], politica: null } }], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await confirmarTurno();
    expect((await screen.findByRole("heading", { name: "Listo, Lucía." })).style.fontSize).toBe("30px");
  });
});
