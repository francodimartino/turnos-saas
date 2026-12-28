import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../../../App";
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
const CERRAR = `POST /negocios/${SLUG}/sesion/cerrar`;

const AHORA = new Date("2026-12-17T15:00:00-03:00");
const INICIO = "2026-12-18T10:00:00-03:00";

const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const CON_SESION: RespuestaFalsa = { cuerpo: { autenticada: true, expira_en_seg: 2_000_000 } };
const CODIGO_ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };
const SESION_INICIADA: RespuestaFalsa = { cuerpo: { estado: "sesion_iniciada", expira_en_seg: 2_592_000 } };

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
    ...rutas,
  });
}

async function llegarAlFormulario(servicio: RegExp = /Color/) {
  render(
    <MemoryRouter initialEntries={[`/${SLUG}`]}>
      <App />
    </MemoryRouter>,
  );
  await userEvent.click(await screen.findByRole("radio", { name: servicio }));
  await userEvent.click(await screen.findByRole("radio", { name: "10:00" }));
  await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
}

async function escribirDatos(email = "Ana@Ejemplo.com") {
  await userEvent.type(await screen.findByLabelText("Nombre y apellido"), "Ana Pérez");
  await userEvent.type(screen.getByLabelText(/^Teléfono/), "11 5550-0101");
  const campoEmail = screen.queryByLabelText("Email");
  if (campoEmail !== null) await userEvent.type(campoEmail, email);
  await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
}

const enviarDatos = () => userEvent.click(screen.getByRole("button", { name: "Enviarme el código" }));
const escribirCodigo = async (codigo: string) => userEvent.type(await screen.findByLabelText("Código"), codigo);
const confirmarCodigo = () => userEvent.click(screen.getByRole("button", { name: "Confirmar y reservar" }));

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
  it("saltea los datos y el código: solo se confirma, y la sesión viaja por cookie", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    expect(await screen.findByRole("button", { name: "Confirmar la reserva" })).toBeEnabled();
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
    await userEvent.click(screen.getByRole("button", { name: "Confirmar la reserva" }));
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Tu turno está confirmado.");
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

  it.each([
    ["consentimiento_requerido", "Para reservar tenés que aceptar la política de privacidad."],
    ["datos_requeridos", "Para reservar necesitamos tu nombre y tu teléfono."],
  ])("si la ficha necesita datos (%s) muestra el formulario sin email y reserva con ellos", async (codigo, mensaje) => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(422, codigo), reservaOut()] });
    await llegarAlFormulario();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Enviarme el código" })).not.toBeInTheDocument();
    await escribirDatos();
    await userEvent.click(screen.getByRole("button", { name: "Confirmar la reserva" }));
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ nombre: "Ana Pérez", telefono: "+5491155500101", acepta_politica: true, version_politica: "2026-12-28" });
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("si no se puede revisar la sesión avisa y reintentar vuelve a preguntar", async () => {
    const b = backend({ [SESION]: [errorDePrueba(500, "error_interno"), CON_SESION] });
    await llegarAlFormulario();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos revisar tu sesión");
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("button", { name: "Confirmar la reserva" })).toBeInTheDocument();
    expect(b.cuantas(SESION)).toBe(2);
  });

  it("un doble toque en confirmar manda una sola reserva", async () => {
    // El servidor no responde hasta que el test lo suelta: el pedido sigue en vuelo durante los dos toques.
    const reserva = retenida();
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: reserva.manejar });
    await llegarAlFormulario();
    await userEvent.dblClick(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    await reserva.soltar(reservaOut());
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(b.cuantas(RESERVAS)).toBe(1);
  });
});

describe("reservar sin sesión: datos y consentimiento", () => {
  it("pide nombre, teléfono, email y la aceptación (casilla sin marcar, con el enlace a la política)", async () => {
    backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    expect(await screen.findByLabelText("Nombre y apellido")).toHaveAttribute("autocomplete", "name");
    expect(screen.getByLabelText(/^Teléfono/)).toHaveAttribute("autocomplete", "tel");
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).not.toBeChecked();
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
    expect(await screen.findByText("Para reservar tenés que aceptar la política de privacidad.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toHaveFocus();
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toHaveAttribute("aria-invalid", "true");
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("con todo vacío marca cada campo, lleva el foco al primero y no envía", async () => {
    const b = backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await screen.findByLabelText("Nombre y apellido");
    await enviarDatos();
    expect(await screen.findByText("Escribí tu nombre.")).toBeInTheDocument();
    expect(screen.getByText("Escribí tu teléfono.")).toBeInTheDocument();
    expect(screen.getByText("Escribí tu email.")).toBeInTheDocument();
    expect(screen.getByLabelText("Nombre y apellido")).toHaveFocus();
    expect(screen.getByLabelText("Nombre y apellido")).toHaveAccessibleDescription("Escribí tu nombre.");
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("un teléfono o un email inválidos se explican antes de enviar", async () => {
    const b = backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await userEvent.type(await screen.findByLabelText("Nombre y apellido"), "Ana");
    await userEvent.type(screen.getByLabelText(/^Teléfono/), "12345");
    await userEvent.type(screen.getByLabelText("Email"), "ana@");
    await userEvent.click(screen.getByRole("checkbox", { name: /política de privacidad/ }));
    await enviarDatos();
    expect(await screen.findByText(/El teléfono no es válido. Escribilo con el código de área/)).toBeInTheDocument();
    expect(screen.getByText(/El email no es válido/)).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
  });
});

describe("reservar sin sesión: el código por email", () => {
  it("recorrido completo: datos, código, sesión y reserva, con el teléfono en E.164 y el email normalizado", async () => {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();

    const campo = await screen.findByLabelText("Código");
    expect(screen.getByRole("heading", { name: "Ingresá el código" })).toHaveFocus();
    expect(campo).toHaveAttribute("inputmode", "numeric");
    expect(campo).toHaveAttribute("autocomplete", "one-time-code");
    expect(screen.getByText("ana@ejemplo.com")).toBeInTheDocument();
    expect(screen.getByText(/Vale 10 minutos/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirmar y reservar" })).toBeDisabled();

    await userEvent.type(campo, "123 456");
    expect(campo).toHaveValue("123456");
    await confirmarCodigo();
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();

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
  });

  it("nada de lo escrito queda en el navegador ni en la dirección", async () => {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await confirmarCodigo();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(document.cookie).toBe("");
    expect(document.location.search + document.location.hash).toBe("");
  });

  it("el resultado pendiente de aprobación se distingue del confirmado y dice hasta cuándo", async () => {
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
    await confirmarCodigo();
    expect(await screen.findByRole("heading", { name: "Solicitud enviada" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("pendiente de aprobación del negocio: el turno todavía no está confirmado");
    // 01:30 UTC del 18 es el jueves 17 a las 22:30 en el negocio.
    expect(screen.getByText(/antes del jueves 17 de diciembre a las 22:30 hs/)).toBeInTheDocument();
    expect(screen.queryByText("Tu turno está confirmado.")).not.toBeInTheDocument();
  });

  describe("aviso por email en el resultado", () => {
    const CON_EMAIL: RespuestaFalsa = { cuerpo: { autenticada: true, expira_en_seg: 2_000_000, email_enmascarado: "a***@ejemplo.com" } };

    async function reservarPorCodigo() {
      await llegarAlFormulario();
      await escribirDatos();
      await enviarDatos();
      await escribirCodigo("123456");
      await confirmarCodigo();
    }

    it("pendiente: dice que se avisará por email al enmascarado que mandó el servidor", async () => {
      backend({
        [SESION]: [SIN_SESION, CON_EMAIL],
        [CODIGOS]: [CODIGO_ENVIADO],
        [INICIAR]: [SESION_INICIADA],
        [RESERVAS]: [reservaOut({ estado: "pending", vence_en: "2026-12-18T01:30:00Z" })],
      });
      await reservarPorCodigo();
      expect(await screen.findByRole("heading", { name: "Solicitud enviada" })).toBeInTheDocument();
      expect(screen.getByText("Te avisaremos por email a a***@ejemplo.com cuando el negocio confirme.")).toBeInTheDocument();
      expect(screen.queryByText(/Ana@Ejemplo\.com/i)).not.toBeInTheDocument();
    });

    it("confirmado automáticamente: dice que se envió la confirmación", async () => {
      backend({ [SESION]: [CON_EMAIL], [RESERVAS]: [reservaOut()] });
      await llegarAlFormulario();
      await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
      expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
      expect(screen.getByText("Te enviamos la confirmación a a***@ejemplo.com.")).toBeInTheDocument();
    });

    it.each([
      ["sin email_enmascarado", { cuerpo: { autenticada: true, expira_en_seg: 2_000_000 } } as RespuestaFalsa],
      ["email vacío", { cuerpo: { autenticada: true, expira_en_seg: 2_000_000, email_enmascarado: "" } } as RespuestaFalsa],
      ["falla al consultar la sesión", errorDePrueba(500, "error_interno")],
    ])("%s: el resultado sale igual, sin la frase del email", async (_nombre, segunda) => {
      backend({ [SESION]: [CON_SESION, segunda], [RESERVAS]: [reservaOut()] });
      await llegarAlFormulario();
      await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
      expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
      expect(screen.getByRole("status")).toHaveTextContent("Tu turno está confirmado.");
      expect(screen.queryByText(/Te enviamos la confirmación|Te avisaremos por email/)).not.toBeInTheDocument();
    });

    it("si la reserva falla no aparece el aviso", async () => {
      backend({ [SESION]: [CON_EMAIL], [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
      await llegarAlFormulario();
      await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(screen.queryByText(/Te enviamos la confirmación|Te avisaremos por email/)).not.toBeInTheDocument();
    });
  });

  it("al terminar se puede hacer otra reserva desde cero", async () => {
    backend({ [SESION]: [SIN_SESION, CON_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await confirmarCodigo();
    await userEvent.click(await screen.findByRole("button", { name: "Hacer otra reserva" }));
    expect(await screen.findByRole("region", { name: "Tu turno" })).toHaveTextContent("Falta elegir el servicio.");
  });

  it("los pedidos se mandan de a uno aunque se toque dos veces", async () => {
    // Cada pedido queda en vuelo durante los dos toques y se responde recién cuando el test lo suelta.
    const codigos = retenida();
    const iniciar = retenida();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: codigos.manejar, [INICIAR]: iniciar.manejar, [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await escribirDatos();
    await userEvent.dblClick(screen.getByRole("button", { name: "Enviarme el código" }));
    await codigos.soltar(CODIGO_ENVIADO);
    await escribirCodigo("123456");
    await userEvent.dblClick(screen.getByRole("button", { name: "Confirmar y reservar" }));
    await iniciar.soltar(SESION_INICIADA);
    await screen.findByRole("heading", { name: "Reserva confirmada" });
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
    ["422 parametros_invalidos", errorDePrueba(422, "parametros_invalidos"), /Algo salió mal/],
    ["500 error_interno", errorDePrueba(500, "error_interno"), /Algo salió mal/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("al pedir el código, %s: avisa, conserva lo escrito y permite reintentar", async (_n, error, mensaje) => {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [error, CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    expect(screen.getByLabelText(/^Teléfono/)).toHaveValue("11 5550-0101");
    expect(screen.getByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toBeChecked();
    await enviarDatos();
    expect(await screen.findByLabelText("Código")).toBeInTheDocument();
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
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    cortada = false;
    await enviarDatos();
    expect(await screen.findByLabelText("Código")).toBeInTheDocument();
  });
});

describe("reservar sin sesión: rechazos del código", () => {
  async function hastaElCodigo(rutas: Rutas) {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], ...rutas });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await screen.findByLabelText("Código");
    return b;
  }

  it.each([
    ["401 codigo_invalido", errorDePrueba(401, "codigo_invalido")],
    ["401 con cualquier otro motivo", errorDePrueba(401, "codigo_vencido")],
  ])("%s: mensaje genérico, sin intentos restantes ni motivo, y el código escrito se conserva", async (_n, rechazo) => {
    const b = await hastaElCodigo({ [INICIAR]: [rechazo] });
    await escribirCodigo("123456");
    await confirmarCodigo();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("El código no es válido o venció. Revisalo o pedí uno nuevo.");
    expect(alerta).not.toHaveTextContent(/intento|quedan|vencido|equivocado/i);
    expect(screen.getByLabelText("Código")).toHaveValue("123456");
    expect(screen.getByLabelText("Código")).toHaveFocus();
    expect(screen.getByRole("button", { name: "Pedir un código nuevo" })).toBeEnabled();
    expect(b.cuantas(RESERVAS)).toBe(0);
  });

  it("después de un rechazo se puede corregir el código y reservar", async () => {
    const b = await hastaElCodigo({ [INICIAR]: [errorDePrueba(401, "codigo_invalido"), SESION_INICIADA], [RESERVAS]: [reservaOut()] });
    await escribirCodigo("123456");
    await confirmarCodigo();
    await screen.findByRole("alert");
    await userEvent.clear(screen.getByLabelText("Código"));
    await userEvent.type(screen.getByLabelText("Código"), "654321");
    await confirmarCodigo();
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(cuerpos(b, INICIAR)).toEqual([
      { email: "ana@ejemplo.com", codigo: "123456" },
      { email: "ana@ejemplo.com", codigo: "654321" },
    ]);
  });

  it("429 demasiados_intentos tiene su propio mensaje con la espera y deja pedir un código nuevo", async () => {
    await hastaElCodigo({ [INICIAR]: [errorDePrueba(429, "demasiados_intentos", { "Retry-After": "600" })] });
    await escribirCodigo("123456");
    await confirmarCodigo();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("demasiados intentos con códigos incorrectos desde esta conexión");
    expect(alerta).toHaveTextContent("en 10 minutos");
    expect(alerta).toHaveTextContent("pedí un código nuevo");
    expect(alerta).not.toHaveTextContent("El código no es válido o venció");
    expect(screen.getByRole("button", { name: "Pedir un código nuevo" })).toBeEnabled();
  });

  it("429 demasiados_intentos sin Retry-After dice 'en un rato'", async () => {
    await hastaElCodigo({ [INICIAR]: [errorDePrueba(429, "demasiados_intentos")] });
    await escribirCodigo("123456");
    await confirmarCodigo();
    expect(await screen.findByRole("alert")).toHaveTextContent("Probá de nuevo en un rato");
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
    await confirmarCodigo();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.getByLabelText("Código")).toHaveValue("123456");
  });

  it("pedir un código nuevo vuelve a los datos, conservados, y manda otro código", async () => {
    const b = await hastaElCodigo({ [INICIAR]: [errorDePrueba(401, "codigo_invalido")], [CODIGOS]: [CODIGO_ENVIADO, CODIGO_ENVIADO] });
    await escribirCodigo("000000");
    await confirmarCodigo();
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Pedir un código nuevo" }));
    expect(await screen.findByRole("heading", { name: "Tus datos" })).toHaveFocus();
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    expect(screen.getByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
    expect(screen.getByRole("checkbox", { name: /política de privacidad/ })).toBeChecked();
    await enviarDatos();
    expect(await screen.findByLabelText("Código")).toHaveValue("");
    expect(b.cuantas(CODIGOS)).toBe(2);
  });
});

describe("reservar: errores del pedido de reserva", () => {
  async function hastaLaReserva(rutas: Rutas) {
    const b = backend({ [SESION]: [CON_SESION], ...rutas });
    await llegarAlFormulario();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    return b;
  }

  it("409 horario_ocupado: avisa y vuelve a elegir con ese horario limpio y el motivo a la vista", async () => {
    const b = await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario se acaba de ocupar. Elegí otro.");
    await userEvent.click(screen.getByRole("button", { name: "Elegir otro horario" }));
    expect(await screen.findByRole("radio", { name: "11:00" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Tu turno" })).toHaveTextContent("Ese horario se acaba de ocupar. Elegí otro.");
    expect(screen.getByRole("region", { name: "Tu turno" })).toHaveTextContent("Falta elegir el día y el horario.");
    expect(screen.getByRole("radio", { name: "10:00" })).not.toBeChecked();
    expect(b.cuantas(HUECOS)).toBe(2); // se volvieron a pedir los horarios
  });

  it("el horario que se ocupó mientras pedía el código: lo escrito se conserva al elegir otro", async () => {
    const b = backend({
      [SESION]: [SIN_SESION, CON_SESION],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
      [RESERVAS]: [errorDePrueba(409, "horario_ocupado"), reservaOut({ inicio: "2026-12-18T11:00:00-03:00" })],
    });
    await llegarAlFormulario();
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await confirmarCodigo();
    await userEvent.click(await screen.findByRole("button", { name: "Elegir otro horario" }));
    await userEvent.click(await screen.findByRole("radio", { name: "11:00" }));
    await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
    // Ya hay sesión (el código se canjeó): solo se confirma, con lo que se había escrito.
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(cuerpos(b, RESERVAS)[1]).toMatchObject({ inicio: "2026-12-18T11:00:00-03:00", nombre: "Ana Pérez", telefono: "+5491155500101", acepta_politica: true });
  });

  it.each([
    ["422 anticipacion_insuficiente", errorDePrueba(422, "anticipacion_insuficiente")],
    ["422 fecha_fuera_de_rango", errorDePrueba(422, "fecha_fuera_de_rango")],
    ["422 inicio_invalido", errorDePrueba(422, "inicio_invalido")],
  ])("%s: dice que el horario ya no se puede reservar y vuelve a elegir", async (_n, error) => {
    await hastaLaReserva({ [RESERVAS]: [error] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario ya no se puede reservar. Elegí otro.");
    await userEvent.click(screen.getByRole("button", { name: "Elegir otro horario" }));
    expect(await screen.findByRole("radio", { name: "11:00" })).toBeInTheDocument();
  });

  it("si el horario venció mientras la persona tardaba, lo avisa sin pedirle nada al servidor y vuelve a elegir", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    const confirmar = await screen.findByRole("button", { name: "Confirmar la reserva" });
    vi.setSystemTime(new Date("2026-12-18T10:05:00-03:00"));
    await userEvent.click(confirmar);
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario ya pasó. Elegí otro.");
    expect(b.cuantas(RESERVAS)).toBe(0);
    await userEvent.click(screen.getByRole("button", { name: "Elegir otro horario" }));
    expect(await screen.findByRole("region", { name: "Tu turno" })).toHaveTextContent("Ese horario ya pasó. Elegí otro.");
  });

  it("401 sesion_invalida: la sesión venció, vuelve a los datos con el aviso y conserva lo escrito", async () => {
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
    await confirmarCodigo();
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Pedí un código nuevo para confirmar la reserva.");
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    expect(screen.getByLabelText("Email")).toHaveValue("Ana@Ejemplo.com");
  });

  it("409 politica_desactualizada: pide recargar la página", async () => {
    const recargar = vi.fn();
    vi.spyOn(window, "location", "get").mockReturnValue({ ...window.location, reload: recargar } as Location);
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "politica_desactualizada")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("La política de privacidad cambió mientras reservabas");
    await userEvent.click(screen.getByRole("button", { name: "Recargar la página" }));
    expect(recargar).toHaveBeenCalledTimes(1);
  });

  it("409 tope_de_turnos_activos: lo explica y deja cambiar el horario", async () => {
    await hastaLaReserva({ [RESERVAS]: [errorDePrueba(409, "tope_de_turnos_activos")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Ya tenés el máximo de turnos activos en este negocio");
    expect(screen.getByRole("button", { name: "Cambiar el horario" })).toBeEnabled();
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
    ["500 error_interno", errorDePrueba(500, "error_interno"), /No pudimos confirmar tu reserva/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s: ofrece reintentar el mismo pedido", async (_n, error, mensaje) => {
    const b = await hastaLaReserva({ [RESERVAS]: [error, reservaOut()] });
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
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
    await confirmarCodigo();
    expect((await screen.findAllByText(mensaje)).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
  });

  it("sin conexión al reservar ofrece reintentar", async () => {
    let cortada = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: string, init?: RequestInit) => {
        const url = new URL(String(entrada));
        if (url.pathname.endsWith("/negocios/" + SLUG)) return new Response(JSON.stringify(negocioConEquipo()), { status: 200 });
        if (url.pathname.endsWith("/huecos")) return new Response(JSON.stringify(huecosDePrueba([INICIO])), { status: 200 });
        if (url.pathname.endsWith("/sesion")) return new Response(JSON.stringify(CON_SESION.cuerpo), { status: 200 });
        if (init?.method === "POST" && cortada) throw new TypeError("Failed to fetch");
        return new Response(JSON.stringify(reservaOut().cuerpo), { status: 201 });
      }),
    );
    await llegarAlFormulario();
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    cortada = false;
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
  });
});

describe("reservar con 'Cualquiera'", () => {
  async function conCualquiera(rutas: Rutas) {
    const b = backend({ [SESION]: [CON_SESION], ...rutas });
    render(
      <MemoryRouter initialEntries={[`/${SLUG}`]}>
        <App />
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole("radio", { name: /Corte de pelo/ }));
    await userEvent.click(await screen.findByRole("radio", { name: /Cualquiera/ }));
    await userEvent.click(await screen.findByRole("radio", { name: "10:00" }));
    await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    return b;
  }

  const AMBOS: Rutas[typeof HUECOS] = () => ({ cuerpo: huecosDePrueba([INICIO]) });

  it("si el primer profesional se ocupó recién, prueba con el siguiente", async () => {
    const b = await conCualquiera({
      [HUECOS]: AMBOS,
      [RESERVAS]: [errorDePrueba(409, "horario_ocupado"), reservaOut({ profesional: "Mateo Ruiz" })],
    });
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    const usados = cuerpos(b, RESERVAS).map((c) => (c as { profesional_id: string }).profesional_id);
    expect(usados).toEqual([IDS.lucia, IDS.mateo]);
    expect(screen.getByText("Mateo Ruiz")).toBeInTheDocument();
  });

  it("si todos se ocuparon, dice que hay que elegir otro horario", async () => {
    const b = await conCualquiera({ [HUECOS]: AMBOS, [RESERVAS]: [errorDePrueba(409, "horario_ocupado")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Ese horario se acaba de ocupar");
    expect(b.cuantas(RESERVAS)).toBe(2);
  });

  it("otro error no prueba con el siguiente", async () => {
    const b = await conCualquiera({ [HUECOS]: AMBOS, [RESERVAS]: [errorDePrueba(429, "demasiadas_reservas")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("demasiadas reservas");
    expect(b.cuantas(RESERVAS)).toBe(1);
  });
});

describe("volver a elegir el horario", () => {
  it("'Cambiar el horario' vuelve a la elección con el horario elegido y lo escrito se conserva al volver", async () => {
    backend({ [SESION]: [SIN_SESION, SIN_SESION] });
    await llegarAlFormulario();
    await userEvent.type(await screen.findByLabelText("Nombre y apellido"), "Ana Pérez");
    await userEvent.click(screen.getAllByRole("button", { name: "Cambiar el horario" })[0]!);
    expect(await screen.findByRole("radio", { name: "10:00" })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: "11:00" }));
    await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
    expect(await screen.findByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    expect(screen.getByRole("heading", { name: "Tus datos" })).toBeInTheDocument();
  });
});

describe("verificación anti-bots (Turnstile)", () => {
  interface OpcionesFalsas {
    callback: (token: string) => void;
    "refresh-expired"?: string;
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

  it("sin site key no hay widget ni token", async () => {
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    expect(screen.queryByTestId("turnstile")).not.toBeInTheDocument();
    await enviarDatos();
    await screen.findByLabelText("Código");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: null }]);
    expect(b.cuantas(CODIGOS)).toBe(1);
  });

  it("con site key muestra el widget, no deja enviar hasta resolverlo y manda el token", async () => {
    activar();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    expect(await screen.findByTestId("turnstile")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeDisabled();
    await resolver("token-1");
    expect(opciones!.action).toBe("pedir_codigo");
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled());
    await enviarDatos();
    await screen.findByLabelText("Código");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-1" }]);
  });

  it("si el pedido falla reinicia el desafío (el token es de un solo uso) y hay que resolverlo de nuevo", async () => {
    activar();
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [errorDePrueba(400, "turnstile_invalido"), CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled());
    await enviarDatos();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos verificar que sos una persona");
    expect(reset).toHaveBeenCalledWith("widget-1");
    expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeDisabled();
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    act(() => opciones!.callback("token-2"));
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled());
  });

  it("una validación local fallida no gasta el token: se corrige el email y se reintenta con el mismo", async () => {
    activar();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos("ana@");
    await resolver("token-1");
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled());
    await enviarDatos();
    expect(await screen.findByText(/El email no es válido/)).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
    expect(reset).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled();
    await userEvent.clear(screen.getByLabelText("Email"));
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await enviarDatos();
    await screen.findByLabelText("Código");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-1" }]);
    expect(reset).not.toHaveBeenCalled();
  });

  it("si el desafío vence se renueva solo y, mientras tanto, se bloquea el envío", async () => {
    activar();
    const b = backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    expect(opciones!["refresh-expired"]).toBe("auto");
    act(() => opciones!["expired-callback"]());
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeDisabled());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    act(() => opciones!.callback("token-2"));
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled());
    await enviarDatos();
    await screen.findByLabelText("Código");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-2" }]);
  });

  it("si el widget falla se reinicia una vez solo; si vuelve a fallar, lo avisa sin colgar la pantalla", async () => {
    activar();
    backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    act(() => opciones!["error-callback"]());
    expect(reset).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/No se pudo completar la verificación anti-bots/)).not.toBeInTheDocument();
    act(() => opciones!["error-callback"]());
    expect(await screen.findByText(/No se pudo completar la verificación anti-bots/)).toBeInTheDocument();
    expect(reset).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("Ana Pérez");
    expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeDisabled();
  });

  it("un token nuevo después de un error limpia el aviso y rearma el reintento automático", async () => {
    activar();
    backend({ [SESION]: [SIN_SESION] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    act(() => opciones!["error-callback"]());
    act(() => opciones!["error-callback"]());
    await screen.findByText(/No se pudo completar la verificación anti-bots/);
    act(() => opciones!.callback("token-2"));
    await waitFor(() => expect(screen.queryByText(/No se pudo completar la verificación anti-bots/)).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled();
    act(() => opciones!["error-callback"]());
    expect(reset).toHaveBeenCalledTimes(2);
  });

  it("al pasar al código el widget se quita; al pedir otro código vuelve uno nuevo", async () => {
    activar();
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO, CODIGO_ENVIADO] });
    await llegarAlFormulario();
    await escribirDatos();
    await resolver("token-1");
    await waitFor(() => expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeEnabled());
    await enviarDatos();
    await screen.findByLabelText("Código");
    expect(remove).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Pedir un código nuevo" }));
    expect(await screen.findByTestId("turnstile")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enviarme el código" })).toBeDisabled();
  });

  it("con sesión no se pide la verificación", async () => {
    activar();
    backend({ [SESION]: [CON_SESION] });
    await llegarAlFormulario();
    await screen.findByRole("button", { name: "Confirmar la reserva" });
    expect(screen.queryByTestId("turnstile")).not.toBeInTheDocument();
  });
});

describe("accesibilidad del recorrido", () => {
  it("cada paso lleva el foco a su título y los avisos son anunciados", async () => {
    backend({ [SESION]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    await llegarAlFormulario();
    expect(await screen.findByRole("heading", { name: "Tus datos" })).toHaveFocus();
    await escribirDatos();
    await enviarDatos();
    expect(await screen.findByRole("heading", { name: "Ingresá el código" })).toHaveFocus();
    expect(within(screen.getByRole("region", { name: "Ingresá el código" })).getByRole("button", { name: "Pedir un código nuevo" })).toBeInTheDocument();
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
  const reintentar = () => userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
  const confirmar = async () => userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));

  it("cada reserva manda una clave UUID en Idempotency-Key", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    expect(claves(b)).toHaveLength(1);
    expect(claves(b)[0]).toMatch(UUID);
  });

  it("si la conexión se corta, Reintentar manda la misma clave y exactamente el mismo cuerpo", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    await reintentar();
    await waitFor(() => expect(b.cuantas(RESERVAS)).toBe(2));
    expect(await screen.findByRole("alert")).toHaveTextContent("No hay conexión con el servidor");
    await reintentar();
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    const [a, segunda, tercera] = claves(b);
    expect(a).toMatch(UUID);
    expect(segunda).toBe(a);
    expect(tercera).toBe(a);
    const [c1, c2, c3] = cuerpos(b, RESERVAS);
    expect(c2).toEqual(c1);
    expect(c3).toEqual(c1);
  });

  describe("cuando el servidor no contesta a tiempo", () => {
    const hastaElTiempoAgotado = async (rutas: Rutas) => {
      acortarTiempoMaximo();
      const b = backend({ [SESION]: [CON_SESION], ...rutas });
      await llegarAlFormulario();
      await confirmar();
      return b;
    };

    it("no dice que falló: avisa que no se pudo confirmar y que puede haberse hecho, en un aviso accesible", async () => {
      await hastaElTiempoAgotado({ [RESERVAS]: SIN_RESPUESTA });
      const alerta = await screen.findByRole("alert");
      expect(alerta).toHaveTextContent("No pudimos confirmar tu reserva");
      expect(alerta).toHaveTextContent("puede haberse hecho");
      expect(alerta).not.toHaveTextContent(/tardó demasiado|no se pudo reservar/i);
    });

    it("ofrece Reintentar, Ver mis turnos y Cambiar el horario", async () => {
      await hastaElTiempoAgotado({ [RESERVAS]: SIN_RESPUESTA });
      await screen.findByRole("alert");
      expect(screen.getByRole("button", { name: "Reintentar" })).toBeEnabled();
      expect(screen.getByRole("link", { name: "Ver mis turnos" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Cambiar el horario" })).toBeInTheDocument();
    });

    it("Reintentar vuelve a mandar la misma clave y el mismo cuerpo, y muestra el turno si ya se había creado", async () => {
      let n = 0;
      const b = await hastaElTiempoAgotado({
        [RESERVAS]: (url, cuerpo) => (n++ === 0 ? SIN_RESPUESTA(url, cuerpo) : { ...reservaOut(), headers: { "Idempotent-Replayed": "true" } }),
      });
      await screen.findByRole("alert");
      expect(screen.getByRole("link", { name: "Ver mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
      await reintentar();
      expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
      expect(new Set(claves(b)).size).toBe(1);
      expect(cuerpos(b, RESERVAS)[1]).toEqual(cuerpos(b, RESERVAS)[0]);
    });
  });

  it("un servidor que contesta con un error que no se entiende también reintenta con la misma clave", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(500, "error_interno"), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos confirmar tu reserva");
    await reintentar();
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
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
    await screen.findByRole("alert");
    await reintentar();
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(screen.getByText("Lucía Fernández")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Tu turno está confirmado.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(new Set(claves(b)).size).toBe(1);
  });

  it("un doble toque en Reintentar manda un solo pedido más, con la misma clave", async () => {
    const reserva = retenida();
    let n = 0;
    const b = backend({
      [SESION]: [CON_SESION],
      [RESERVAS]: () => (n++ === 0 ? Promise.reject(new TypeError("Failed to fetch")) : reserva.manejar()),
    });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    await userEvent.dblClick(screen.getByRole("button", { name: "Reintentar" }));
    await reserva.soltar(reservaOut());
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(b.cuantas(RESERVAS)).toBe(2);
    expect(new Set(claves(b)).size).toBe(1);
  });

  it("un doble toque en confirmar manda un solo pedido, con una sola clave", async () => {
    const reserva = retenida();
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: reserva.manejar });
    await llegarAlFormulario();
    await userEvent.dblClick(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    await reserva.soltar(reservaOut());
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    expect(claves(b)).toHaveLength(1);
    expect(claves(b)[0]).toMatch(UUID);
  });

  it("al elegir otro horario después de un corte, la clave es otra", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    await userEvent.click(screen.getAllByRole("button", { name: "Cambiar el horario" })[0]!);
    await userEvent.click(await screen.findByRole("radio", { name: "11:00" }));
    await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
    await confirmar();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    const [primera, segunda] = claves(b);
    expect(primera).toMatch(UUID);
    expect(segunda).toMatch(UUID);
    expect(segunda).not.toBe(primera);
    expect((cuerpos(b, RESERVAS)[1] as { inicio: string }).inicio).toBe("2026-12-18T11:00:00-03:00");
  });

  it("al volver a elegir el mismo horario después de un corte, la clave se conserva", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    await userEvent.click(screen.getAllByRole("button", { name: "Cambiar el horario" })[0]!);
    await userEvent.click(await screen.findByRole("button", { name: "Reservar este horario" }));
    await confirmar();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    const [primera, segunda] = claves(b);
    expect(segunda).toBe(primera);
  });

  it("al hacer otra reserva después de terminar, la clave es otra", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    await userEvent.click(screen.getByRole("button", { name: "Hacer otra reserva" }));
    await userEvent.click(await screen.findByRole("radio", { name: /Color/ }));
    await userEvent.click(await screen.findByRole("radio", { name: "10:00" }));
    await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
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
    await reintentar();
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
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
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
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
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    const [primera, segunda] = claves(b);
    expect(segunda).not.toBe(primera);
  });

  it("si la ficha pide datos (422) y se completan, el pedido cambia y la clave también", async () => {
    const b = backend({ [SESION]: [CON_SESION], [RESERVAS]: [errorDePrueba(422, "datos_requeridos"), reservaOut()] });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    await escribirDatos();
    await userEvent.click(screen.getByRole("button", { name: "Confirmar la reserva" }));
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    const [primera, segunda] = claves(b);
    expect(segunda).not.toBe(primera);
  });

  it("la clave no se guarda en el navegador", async () => {
    backend({ [SESION]: [CON_SESION], [RESERVAS]: secuencia([RED, reservaOut()]) });
    await llegarAlFormulario();
    await confirmar();
    await screen.findByRole("alert");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    await reintentar();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(document.location.search + document.location.hash).toBe("");
  });

  describe("con 'Cualquiera'", () => {
    const AMBOS: Rutas[typeof HUECOS] = () => ({ cuerpo: huecosDePrueba([INICIO]) });

    async function conCualquiera(rutas: Rutas) {
      const b = backend({ [SESION]: [CON_SESION], [HUECOS]: AMBOS, ...rutas });
      render(
        <MemoryRouter initialEntries={[`/${SLUG}`]}>
          <App />
        </MemoryRouter>,
      );
      await userEvent.click(await screen.findByRole("radio", { name: /Corte de pelo/ }));
      await userEvent.click(await screen.findByRole("radio", { name: /Cualquiera/ }));
      await userEvent.click(await screen.findByRole("radio", { name: "10:00" }));
      await userEvent.click(screen.getByRole("button", { name: "Reservar este horario" }));
      await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
      return b;
    }

    const profesionales = (b: ReturnType<typeof instalarBackend>) => cuerpos(b, RESERVAS).map((c) => (c as { profesional_id: string }).profesional_id);

    it("el reintento tras un corte manda el mismo profesional y la misma clave, sin saltar al siguiente", async () => {
      const b = await conCualquiera({ [RESERVAS]: secuencia([RED, reservaOut()]) });
      await screen.findByRole("alert");
      await reintentar();
      await screen.findByRole("heading", { name: "Reserva confirmada" });
      expect(profesionales(b)).toEqual([IDS.lucia, IDS.lucia]);
      expect(new Set(claves(b)).size).toBe(1);
    });

    it("si el primero se ocupó, el siguiente profesional va con una clave nueva", async () => {
      const b = await conCualquiera({ [RESERVAS]: [errorDePrueba(409, "horario_ocupado"), reservaOut({ profesional: "Mateo Ruiz" })] });
      await screen.findByRole("heading", { name: "Reserva confirmada" });
      expect(profesionales(b)).toEqual([IDS.lucia, IDS.mateo]);
      const [primera, segunda] = claves(b);
      expect(segunda).toMatch(UUID);
      expect(segunda).not.toBe(primera);
    });

    it("si se cortó al probar con el segundo, el reintento sigue con el segundo y su misma clave", async () => {
      const b = await conCualquiera({ [RESERVAS]: secuencia([errorDePrueba(409, "horario_ocupado"), RED, reservaOut({ profesional: "Mateo Ruiz" })]) });
      await screen.findByRole("alert");
      await reintentar();
      await screen.findByRole("heading", { name: "Reserva confirmada" });
      expect(profesionales(b)).toEqual([IDS.lucia, IDS.mateo, IDS.mateo]);
      const [primera, segunda, tercera] = claves(b);
      expect(segunda).not.toBe(primera);
      expect(tercera).toBe(segunda);
    });
  });
});

describe("dispositivo compartido: con quién se reserva y \"No soy yo\"", () => {
  const CON_EMAIL: RespuestaFalsa = { cuerpo: { autenticada: true, email_enmascarado: "f***@gmail.com", expira_en_seg: 2_000_000 } };
  const SIN_EMAIL: RespuestaFalsa = { cuerpo: { autenticada: true, email_enmascarado: null, expira_en_seg: 2_000_000 } };
  const CERRADA: RespuestaFalsa = { cuerpo: { estado: "sesion_cerrada" } };
  const noSoyYo = () => userEvent.click(screen.getByRole("button", { name: "No soy yo" }));
  const claveDe = (b: ReturnType<typeof instalarBackend>) => b.llamadas.filter((l) => l.clave === RESERVAS).map((l) => l.headers.get("Idempotency-Key"));

  it("muestra el email enmascarado tal cual viene y reserva a ese nombre", async () => {
    const b = backend({ [SESION]: [CON_EMAIL], [RESERVAS]: [reservaOut()] });
    await llegarAlFormulario();
    expect(await screen.findByText("f***@gmail.com")).toBeInTheDocument();
    expect(screen.getByText(/Vas a reservar como/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirmar la reserva" }));
    expect(await screen.findByRole("heading", { name: "Reserva confirmada" })).toBeInTheDocument();
    expect(cuerpos(b, RESERVAS)).toHaveLength(1);
    expect(b.cuantas(CERRAR)).toBe(0);
  });

  it("el email y el botón son legibles por lector de pantalla y alcanzables con teclado", async () => {
    backend({ [SESION]: [CON_EMAIL] });
    await llegarAlFormulario();
    const boton = await screen.findByRole("button", { name: "No soy yo" });
    expect(boton).toBeEnabled();
    expect(boton.tagName).toBe("BUTTON");
    expect(screen.getByText("f***@gmail.com").closest("p")).toHaveTextContent("Vas a reservar como f***@gmail.com");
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
    expect(await screen.findByText("Ya ingresaste en este dispositivo")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No soy yo" })).toBeInTheDocument();
    expect(screen.queryByText(/Vas a reservar como/)).not.toBeInTheDocument();
  });

  it("\"No soy yo\" cierra la sesión y vuelve al ingreso con los datos vacíos", async () => {
    const b = backend({ [SESION]: [CON_EMAIL], [CERRAR]: [CERRADA] });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    await noSoyYo();
    expect(await screen.findByRole("button", { name: "Enviarme el código" })).toBeInTheDocument();
    expect(b.cuantas(CERRAR)).toBe(1);
    expect(screen.queryByText("f***@gmail.com")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Nombre y apellido")).toHaveValue("");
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
    await userEvent.click(await screen.findByRole("button", { name: "Confirmar la reserva" }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await screen.findByRole("alert");
    const [primera, segunda] = claveDe(b);
    expect(segunda).toBe(primera);
    await userEvent.click(screen.getByRole("button", { name: "Cambiar el horario" }));
    await userEvent.click(await screen.findByRole("button", { name: "Reservar este horario" }));
    await userEvent.click(await screen.findByRole("button", { name: "No soy yo" }));
    await screen.findByRole("button", { name: "Enviarme el código" });
    expect(b.cuantas(CERRAR)).toBe(1);
    await escribirDatos();
    await enviarDatos();
    await escribirCodigo("123456");
    await confirmarCodigo();
    await screen.findByRole("heading", { name: "Reserva confirmada" });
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
    expect(screen.getByRole("button", { name: "Confirmar la reserva" })).toBeEnabled();
    expect(screen.getByText("f***@gmail.com")).toBeInTheDocument();
    await noSoyYo();
    expect(await screen.findByRole("button", { name: "Enviarme el código" })).toBeInTheDocument();
    expect(b.cuantas(CERRAR)).toBe(2);
  });

  it("un doble toque en \"No soy yo\" cierra una sola vez", async () => {
    const b = backend({ [SESION]: [CON_EMAIL], [CERRAR]: [CERRADA] });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    const boton = screen.getByRole("button", { name: "No soy yo" });
    await userEvent.dblClick(boton);
    await screen.findByRole("button", { name: "Enviarme el código" });
    expect(b.cuantas(CERRAR)).toBe(1);
  });

  it("si la sesión ya había vencido (401 al cerrar), vuelve igual al ingreso", async () => {
    backend({ [SESION]: [CON_EMAIL], [CERRAR]: [SIN_SESION] });
    await llegarAlFormulario();
    await screen.findByText("f***@gmail.com");
    await noSoyYo();
    expect(await screen.findByRole("button", { name: "Enviarme el código" })).toBeInTheDocument();
  });
});
