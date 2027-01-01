import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Esquemas } from "../api/tipos";
import { errorDePrueba, huecosDePrueba, huecosNegocioDePrueba, instalarBackend, negocioConEquipo, NO_DISPONIBLE, retenida, type RespuestaFalsa } from "../test/falsoBackend";

const SLUG = "barberia-del-centro";
const NEGOCIO = `GET /negocios/${SLUG}`;
const MIS_TURNOS = `GET /negocios/${SLUG}/mis-turnos`;
const CERRAR = `POST /negocios/${SLUG}/sesion/cerrar`;
const CODIGOS = `POST /negocios/${SLUG}/codigos`;
const INICIAR = `POST /negocios/${SLUG}/sesion`;

const ID_COLOR = "c4d5e6f7-0a1b-4c2d-8e3f-a1b2c3d4e5f6";
const ID_CORTE = "d5e6f708-1b2c-4d3e-9f40-b2c3d4e5f607";
const ID_CAMBIO = "e6f70819-2c3d-4e4f-a051-c3d4e5f60718";
const CANCELAR = (id: string) => `POST /negocios/${SLUG}/reservas/${id}/cancelar`;
const MOVER = (id: string) => `POST /negocios/${SLUG}/reservas/${id}/mover`;
const HUECOS = (id: string) => `GET /negocios/${SLUG}/reservas/${id}/huecos`;

const AHORA = new Date("2026-12-17T15:00:00-03:00");

function turno(cambios: Partial<Esquemas["TurnoPropioOut"]> = {}): Esquemas["TurnoPropioOut"] {
  return {
    id: ID_COLOR,
    codigo: "K7M4",
    servicio: "Color",
    profesional: "Lucía Fernández",
    inicio: "2026-12-21T11:00:00-03:00",
    fin: "2026-12-21T12:30:00-03:00",
    estado: "confirmed",
    inicio_propuesto: null,
    fin_propuesto: null,
    cambio_vence_en: null,
    atendia_antes: null,
    profesional_atiende: true,
    resultado_cambio: null,
    ...cambios,
  };
}

const T_COLOR = turno();
const T_CORTE = turno({ id: ID_CORTE, servicio: "Corte de pelo", profesional: "Mateo Ruiz", inicio: "2026-12-23T16:30:00-03:00", fin: "2026-12-23T17:00:00-03:00", estado: "pending" });
const T_CAMBIO = turno({
  id: ID_CAMBIO,
  servicio: "Peinado",
  inicio: "2026-12-22T10:00:00-03:00",
  fin: "2026-12-22T11:00:00-03:00",
  inicio_propuesto: "2026-12-24T15:00:00-03:00",
  fin_propuesto: "2026-12-24T16:00:00-03:00",
  cambio_vence_en: "2026-12-19T12:00:00-03:00",
});

const lista = (...turnos: Esquemas["TurnoPropioOut"][]): RespuestaFalsa => ({ cuerpo: { turnos, cancelados: [] } });
const conAnteriores = (cancelados: Esquemas["TurnoCanceladoOut"][], ...turnos: Esquemas["TurnoPropioOut"][]): RespuestaFalsa => ({ cuerpo: { turnos, cancelados } });
const CAIDA = () => Promise.reject(new TypeError("Failed to fetch"));
const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const CODIGO_ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };
const SESION_INICIADA: RespuestaFalsa = { cuerpo: { estado: "sesion_iniciada", expira_en_seg: 2_592_000 } };

function Ubicacion() {
  return <p data-testid="ubicacion">{useLocation().pathname}</p>;
}

type Rutas = Parameters<typeof instalarBackend>[0];

function backend(rutas: Rutas) {
  return instalarBackend({ [NEGOCIO]: [{ cuerpo: negocioConEquipo() }], ...rutas });
}

function abrir(ruta = `/${SLUG}/mis-turnos`) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <App />
      <Ubicacion />
      <Link to="/otro">otro</Link>
    </MemoryRouter>,
  );
}

const cuerpos = (b: ReturnType<typeof instalarBackend>, clave: string) => b.llamadas.filter((l) => l.clave === clave).map((l) => l.cuerpo);

const hoja = () => within(screen.getByRole("dialog"));
const botonDeTalon = (servicio: string) => screen.getByRole("button", { name: new RegExp(`^Ver talón de ${servicio} del `) });
const tocarEnHoja = (nombre: string) => userEvent.click(hoja().getByRole("button", { name: nombre }));

async function abrirEnTalon(servicio: string, accion: "Cancelar" | "Cambiar") {
  await screen.findByRole("article", { name: servicio });
  await userEvent.click(botonDeTalon(servicio));
  await tocarEnHoja(accion);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: AHORA });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  delete window.turnstile;
  document.title = "";
});

describe("/<slug>/mis-turnos: con sesión", () => {
  it("lista los turnos en la hora del negocio, con su estado, y ofrece reservar otro y cerrar sesión", async () => {
    const b = backend({ [MIS_TURNOS]: [lista(T_COLOR, T_CORTE)] });
    abrir();
    expect(await screen.findByRole("heading", { level: 2, name: "Mis turnos" })).toBeInTheDocument();
    const color = await screen.findByRole("article", { name: "Color" });
    expect(within(color).getByRole("heading", { level: 3 })).toHaveTextContent("Lun 21 dic · 11:00");
    expect(color).toHaveTextContent("Color con Lucía Fernández");
    expect(color).toHaveTextContent("K7M4 · Agendado");
    expect(botonDeTalon("Color")).toHaveAccessibleName("Ver talón de Color del lunes 21 de diciembre, 11:00 hs");
    expect(screen.getByRole("list", { name: "Próximos turnos" })).toContainElement(color);
    const corte = screen.getByRole("article", { name: "Corte de pelo" });
    expect(corte).toHaveTextContent("Mié 23 dic · 16:30");
    expect(corte).toHaveTextContent("K7M4 · En espera");
    expect(corte).toHaveTextContent("El negocio todavía tiene que aprobar este turno.");
    expect(screen.getByRole("link", { name: "Sacar otro turno" })).toHaveAttribute("href", `/${SLUG}`);
    expect(screen.getByRole("link", { name: "Mis datos" })).toHaveAttribute("href", `/${SLUG}/mis-datos`);
    expect(screen.getByRole("button", { name: "Salir" })).toBeEnabled();
    expect(b.llamadas.find((l) => l.clave === MIS_TURNOS)?.credentials).toBe("include");
    await waitFor(() => expect(document.title).toBe("Mis turnos — Barbería del Centro"));
  });

  it("los turnos se muestran por horario de inicio, venga como venga la lista del servidor", async () => {
    backend({ [MIS_TURNOS]: [lista(T_CORTE, T_CAMBIO, T_COLOR)] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    const nombres = screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"));
    expect(nombres).toEqual(["Color", "Peinado", "Corte de pelo"]);
  });

  it("dos turnos con el mismo inicio quedan siempre en el mismo orden, el de su id", async () => {
    const igual = { inicio: "2026-12-21T11:00:00-03:00", fin: "2026-12-21T11:30:00-03:00" };
    const a = turno({ id: "00000000-0000-4000-8000-00000000000a", servicio: "Barba", ...igual });
    const b = turno({ id: "00000000-0000-4000-8000-00000000000b", servicio: "Corte de pelo", ...igual });
    backend({ [MIS_TURNOS]: [lista(b, a)] });
    abrir();
    await screen.findByRole("article", { name: "Barba" });
    expect(screen.getAllByRole("article").map((x) => x.getAttribute("aria-label"))).toEqual(["Barba", "Corte de pelo"]);
  });

  it("con el navegador en otra zona horaria los turnos se ven en la hora del negocio", async () => {
    const original = process.env["TZ"];
    process.env["TZ"] = "Asia/Tokyo";
    try {
      backend({ [MIS_TURNOS]: [lista(turno({ inicio: "2026-12-22T01:30:00Z" }))] });
      abrir();
      expect(await screen.findByRole("article", { name: "Color" })).toHaveTextContent("Lun 21 dic · 22:30");
    } finally {
      if (original === undefined) delete process.env["TZ"];
      else process.env["TZ"] = original;
    }
  });

  it("un turno con cambio pendiente muestra el horario vigente y el propuesto en espera, y no ofrece mover", async () => {
    backend({ [MIS_TURNOS]: [lista(T_CAMBIO)] });
    abrir();
    const t = await screen.findByRole("article", { name: "Peinado" });
    expect(t).toHaveTextContent("Mar 22 dic · 10:00");
    expect(t).toHaveTextContent("Cambio en espera: pediste moverlo al jueves 24 de diciembre, 15:00 hs");
    expect(t).toHaveTextContent("El negocio tiene que aprobarlo (hasta el sábado 19 de diciembre, 12:00 hs)");
    expect(t).toHaveTextContent("tu turno sigue en su horario vigente");
    await userEvent.click(botonDeTalon("Peinado"));
    expect(hoja().queryByRole("button", { name: "Cambiar" })).not.toBeInTheDocument();
    expect(hoja().getByRole("button", { name: "Cancelar" })).toBeEnabled();
  });

  it("Ver talón abre la hoja con el turno; Cerrar, Escape y el velo la cierran y devuelven el foco", async () => {
    backend({ [MIS_TURNOS]: [lista(T_COLOR)] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    for (const cerrar of [() => tocarEnHoja("Cerrar"), () => userEvent.keyboard("{Escape}"), () => userEvent.click(document.querySelector(".ui-velo")!)]) {
      await userEvent.click(botonDeTalon("Color"));
      expect(screen.getByRole("dialog", { name: "Ver talón" })).toContainElement(document.activeElement as HTMLElement);
      const talon = hoja().getByRole("article", { name: "Talón de Color" });
      expect(hoja().queryByRole("button", { name: "Volver" })).not.toBeInTheDocument();
      expect(talon).toHaveTextContent("K7M4 · Agendado");
      expect(talon).toHaveTextContent("11:00");
      expect(talon).toHaveTextContent("lunes 21 de diciembre");
      expect(talon).toHaveTextContent("Color con Lucía Fernández");
      await cerrar();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(botonDeTalon("Color")).toHaveFocus();
    }
  });

  it("No se hicieron: cancelados, rechazados y vencidos con su motivo, sin acciones", async () => {
    const base = { profesional: "Ana", inicio: "2026-12-15T11:00:00-03:00", fin: "2026-12-15T12:00:00-03:00", motivo: null };
    backend({
      [MIS_TURNOS]: [
        conAnteriores(
          [
            { ...base, id: "1", servicio: "Barba", desenlace: "cancelado" },
            { ...base, id: "2", servicio: "Brushing", desenlace: "rechazado", motivo: "Ese día no abrimos" },
            { ...base, id: "3", servicio: "Lavado", desenlace: "vencido" },
          ],
          T_COLOR,
        ),
      ],
    });
    abrir();
    const anteriores = await screen.findByRole("list", { name: "No se hicieron" });
    const [cancelado, rechazado, vencido] = within(anteriores).getAllByRole("listitem");
    expect(cancelado).toHaveTextContent("15 dic · Barba");
    expect(cancelado).toHaveTextContent("Cancelado.");
    expect(cancelado).not.toHaveTextContent("Motivo");
    expect(rechazado).toHaveTextContent("Rechazado. El local no pudo tomarlo.");
    expect(rechazado).toHaveTextContent("Motivo: Ese día no abrimos");
    expect(vencido).toHaveTextContent("Vencido. No llegaron a confirmarte.");
    expect(within(anteriores).queryByRole("button")).not.toBeInTheDocument();
    expect(within(anteriores).queryByRole("link")).not.toBeInTheDocument();
  });

  it("sin turnos próximos lo dice y ofrece reservar uno", async () => {
    backend({ [MIS_TURNOS]: [lista()] });
    abrir();
    expect(await screen.findByText("No tenés turnos por venir.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "No se hicieron" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sacar otro turno" })).toHaveAttribute("href", `/${SLUG}`);
  });

  it("mientras carga muestra un estado de carga", async () => {
    const carga = retenida();
    backend({ [MIS_TURNOS]: carga.manejar });
    abrir();
    const texto = await screen.findByText("Cargando tus turnos…");
    expect(texto.parentElement).toHaveAttribute("role", "status");
    expect(texto.parentElement).toHaveAttribute("aria-busy", "true");
    await carga.soltar(lista(T_COLOR));
    expect(await screen.findByRole("article", { name: "Color" })).toBeInTheDocument();
  });

  it.each([
    ["500 error_interno", errorDePrueba(500, "error_interno"), /No pudimos cargar tus turnos/],
    ["503 base_no_disponible", errorDePrueba(503, "base_no_disponible", { "Retry-After": "4" }), /4 segundos/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s al listar: avisa y reintentar vuelve a pedir", async (_n, error, mensaje) => {
    const b = backend({ [MIS_TURNOS]: [error, lista(T_COLOR)] });
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(screen.getByRole("heading", { level: 3, name: "Algo se trabó." })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(screen.getByRole("heading", { level: 2, name: "Mis turnos" })).toHaveFocus();
    expect(await screen.findByRole("article", { name: "Color" })).toBeInTheDocument();
    expect(b.cuantas(MIS_TURNOS)).toBe(2);
  });

  it("sin conexión al listar lo dice", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entrada: string) => {
        if (String(entrada).endsWith("/mis-turnos")) throw new TypeError("Failed to fetch");
        return new Response(JSON.stringify(negocioConEquipo()), { status: 200 });
      }),
    );
    abrir();
    expect(await screen.findByRole("alert")).toHaveTextContent("Sin conexión. Revisá internet y probá de nuevo.");
  });

  it("nada de lo mostrado queda en el navegador ni en la dirección", async () => {
    backend({ [MIS_TURNOS]: [lista(T_COLOR)] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(document.location.search + document.location.hash).toBe("");
    expect(screen.getByTestId("ubicacion")).toHaveTextContent(`/${SLUG}/mis-turnos`);
  });
});

describe("/<slug>/mis-turnos: sin sesión o con la sesión vencida", () => {
  it("pide el email, manda el código y al canjearlo muestra los turnos", async () => {
    const b = backend({
      [MIS_TURNOS]: [SIN_SESION, lista(T_COLOR)],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "Ana@Ejemplo.com");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Salir" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    const campo = await screen.findByLabelText("Código de 6 números");
    expect(campo).toHaveAttribute("autocomplete", "one-time-code");
    await userEvent.type(campo, "123456");
    expect(await screen.findByRole("article", { name: "Color" })).toBeInTheDocument();
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: null }]);
    expect(cuerpos(b, INICIAR)).toEqual([{ email: "ana@ejemplo.com", codigo: "123456" }]);
    expect(b.cuantas(MIS_TURNOS)).toBe(2);
  });

  it("un email vacío o inválido se explica antes de enviar", async () => {
    const b = backend({ [MIS_TURNOS]: [SIN_SESION] });
    abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Mandame el código" }));
    expect(await screen.findByText("Escribí tu email.")).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveFocus();
    await userEvent.type(screen.getByLabelText("Email"), "ana@");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    expect(await screen.findByText(/El email no es válido/)).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
  });

  it("un código rechazado muestra el mensaje genérico, sin intentos restantes", async () => {
    backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [errorDePrueba(401, "codigo_invalido")] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("El código no es válido o venció. Revisalo o pedí uno nuevo.");
    expect(alerta).not.toHaveTextContent(/intento/i);
    expect(screen.getByRole("button", { name: "Pedir un código nuevo" })).toBeEnabled();
  });

  it("si piden demasiados códigos, dice cuánto esperar y conserva el email", async () => {
    backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [errorDePrueba(429, "demasiados_pedidos", { "Retry-After": "90" })] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Pediste demasiados códigos. Probá de nuevo en 2 minutos");
    expect(screen.getByLabelText("Email")).toHaveValue("ana@ejemplo.com");
  });

  it("pedir un código nuevo vuelve al email conservado", async () => {
    const b = backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO, CODIGO_ENVIADO] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await userEvent.click(await screen.findByRole("button", { name: "Pedir un código nuevo" }));
    expect(await screen.findByLabelText("Email")).toHaveValue("ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    expect(await screen.findByLabelText("Código de 6 números")).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(2);
  });

  it("con Turnstile activo no deja enviar hasta resolver el desafío y manda el token", async () => {
    let opciones: { callback: (t: string) => void; action: string } | null = null;
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    window.turnstile = {
      render: vi.fn((_c: HTMLElement, o: { callback: (t: string) => void; action: string }) => {
        opciones = o;
        return "w1";
      }),
      reset: vi.fn(),
      remove: vi.fn(),
    };
    const b = backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    expect(screen.getByRole("button", { name: "Mandame el código" })).toBeDisabled();
    await waitFor(() => expect(opciones).not.toBeNull());
    expect(opciones!.action).toBe("pedir_codigo");
    opciones!.callback("token-1");
    await waitFor(() => expect(screen.getByRole("button", { name: "Mandame el código" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await screen.findByLabelText("Código de 6 números");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-1" }]);
  });
});

describe("ingreso con Turnstile: el token solo se gasta al llegar al servidor", () => {
  let opciones: { callback: (t: string) => void; "expired-callback": () => void } | null = null;
  const reset = vi.fn();

  function activar() {
    opciones = null;
    reset.mockClear();
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    window.turnstile = {
      render: vi.fn((_c: HTMLElement, o: { callback: (t: string) => void; "expired-callback": () => void }) => {
        opciones = o;
        return "w1";
      }),
      reset,
      remove: vi.fn(),
    };
  }

  const boton = () => screen.getByRole("button", { name: "Mandame el código" });
  const resolver = async (token: string) => {
    await waitFor(() => expect(opciones).not.toBeNull());
    act(() => opciones!.callback(token));
    await waitFor(() => expect(boton()).toBeEnabled());
  };

  it("un email inválido no gasta el token y el reintento sale con el mismo", async () => {
    activar();
    const b = backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@");
    await resolver("token-1");
    await userEvent.click(boton());
    expect(await screen.findByText(/El email no es válido/)).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
    expect(reset).not.toHaveBeenCalled();
    expect(boton()).toBeEnabled();
    await userEvent.clear(screen.getByLabelText("Email"));
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(boton());
    await screen.findByLabelText("Código de 6 números");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-1" }]);
    expect(reset).not.toHaveBeenCalled();
  });

  it("un email vacío tampoco lo gasta", async () => {
    activar();
    const b = backend({ [MIS_TURNOS]: [SIN_SESION] });
    abrir();
    await screen.findByLabelText("Email");
    await resolver("token-1");
    await userEvent.click(boton());
    expect(await screen.findByText("Escribí tu email.")).toBeInTheDocument();
    expect(b.cuantas(CODIGOS)).toBe(0);
    expect(reset).not.toHaveBeenCalled();
  });

  it("si el servidor rechaza el pedido, el token se gastó: se reinicia y hace falta uno nuevo", async () => {
    activar();
    backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [errorDePrueba(400, "turnstile_invalido")] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await resolver("token-1");
    await userEvent.click(boton());
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos verificar que sos una persona");
    expect(reset).toHaveBeenCalledWith("w1");
    expect(boton()).toBeDisabled();
  });

  it("un token vencido antes de enviar bloquea el botón hasta que llega el renovado, que es el que se manda", async () => {
    activar();
    const b = backend({ [MIS_TURNOS]: [SIN_SESION], [CODIGOS]: [CODIGO_ENVIADO] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), "ana@ejemplo.com");
    await resolver("token-1");
    act(() => opciones!["expired-callback"]());
    await waitFor(() => expect(boton()).toBeDisabled());
    await resolver("token-2");
    await userEvent.click(boton());
    await screen.findByLabelText("Código de 6 números");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: "ana@ejemplo.com", turnstile_token: "token-2" }]);
  });
});

describe("cerrar sesión", () => {
  it("cierra la sesión y vuelve al ingreso con el aviso", async () => {
    const b = backend({ [MIS_TURNOS]: [lista(T_COLOR)], [CERRAR]: [{ cuerpo: { estado: "sesion_cerrada" } }] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await userEvent.click(screen.getByRole("button", { name: "Salir" }));
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Cerraste tu sesión.");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(b.cuantas(CERRAR)).toBe(1);
  });

  it("si la sesión ya estaba vencida (401) también queda cerrada", async () => {
    backend({ [MIS_TURNOS]: [lista(T_COLOR)], [CERRAR]: [SIN_SESION] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await userEvent.click(screen.getByRole("button", { name: "Salir" }));
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
  });

  it.each([
    ["500", errorDePrueba(500, "error_interno"), /No pudimos cerrar la sesión. Probá de nuevo/],
    ["503", errorDePrueba(503, "servicio_ocupado", { "Retry-After": "3" }), /No pudimos cerrar la sesión. Probá de nuevo en 3 segundos/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("un %s al cerrar avisa y deja la lista", async (_n, error, mensaje) => {
    backend({ [MIS_TURNOS]: [lista(T_COLOR)], [CERRAR]: [error] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await userEvent.click(screen.getByRole("button", { name: "Salir" }));
    expect(await screen.findByRole("status")).toHaveTextContent(mensaje);
    expect(screen.getByRole("article", { name: "Color" })).toBeInTheDocument();
  });
});

describe("salir: mientras espera", () => {
  it("no se repite, deshabilita los talones y el foco no cae a la página", async () => {
    const cierre = retenida();
    const b = backend({ [MIS_TURNOS]: [lista(T_COLOR)], [CERRAR]: cierre.manejar });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await userEvent.dblClick(screen.getByRole("button", { name: "Salir" }));
    await cierre.llego;
    expect(screen.getByRole("button", { name: "Salir" })).toBeDisabled();
    expect(botonDeTalon("Color")).toBeDisabled();
    expect(b.cuantas(CERRAR)).toBe(1);
    await cierre.soltar({ cuerpo: { estado: "sesion_cerrada" } });
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
  });
});

describe("cancelar un turno", () => {
  it("pide confirmación con el turno a la vista; 'Volver', Escape y el velo no cancelan nada", async () => {
    const b = backend({ [MIS_TURNOS]: [lista(T_COLOR)], [CANCELAR(ID_COLOR)]: [{ cuerpo: {} }] });
    abrir();
    for (const cerrar of [() => tocarEnHoja("Volver"), () => userEvent.keyboard("{Escape}"), () => userEvent.click(document.querySelector(".ui-velo")!)]) {
      await abrirEnTalon("Color", "Cancelar");
      const dialogo = screen.getByRole("dialog", { name: "¿Cancelar tu turno?" });
      expect(dialogo).toHaveTextContent("Lunes 21 a las 11:00.");
      expect(hoja().queryByRole("button", { name: "Cerrar" })).not.toBeInTheDocument();
      expect(dialogo).toContainElement(document.activeElement as HTMLElement);
      await cerrar();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(botonDeTalon("Color")).toHaveFocus();
    }
    expect(b.cuantas(CANCELAR(ID_COLOR))).toBe(0);
  });

  it("al confirmar cancela, avisa y actualiza la lista", async () => {
    const b = backend({
      [MIS_TURNOS]: [lista(T_COLOR, T_CORTE), lista(T_CORTE)],
      [CANCELAR(ID_COLOR)]: [{ cuerpo: { id: ID_COLOR, estado: "cancelled", inicio: T_COLOR.inicio, fin: T_COLOR.fin } }],
    });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByText("Cancelaste tu turno de Color del lunes 21 de diciembre, 11:00 hs.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("article", { name: "Color" })).not.toBeInTheDocument());
    expect(screen.getByRole("article", { name: "Corte de pelo" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Mis turnos" })).toHaveFocus();
    expect(b.cuantas(MIS_TURNOS)).toBe(2);
    expect(b.llamadas.find((l) => l.clave === CANCELAR(ID_COLOR))?.credentials).toBe("include");
  });

  it("un doble toque en confirmar manda un solo pedido y mientras tanto nada más actúa", async () => {
    // El servidor no responde hasta que el test lo suelta: el pedido sigue en vuelo durante los dos toques.
    const cancelacion = retenida();
    const b = backend({ [MIS_TURNOS]: [lista(T_COLOR, T_CORTE), lista(T_CORTE)], [CANCELAR(ID_COLOR)]: cancelacion.manejar });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.dblClick(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(screen.getByRole("button", { name: "Cancelando…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Salir" })).toBeDisabled();
    expect(botonDeTalon("Corte de pelo")).toBeDisabled();
    expect(hoja().getByRole("button", { name: "Volver" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(document.querySelector(".ui-velo")!);
    await userEvent.click(screen.getByRole("button", { name: "Cancelando…" }));
    expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement);
    await cancelacion.soltar({ cuerpo: {} });
    await screen.findByText(/Cancelaste tu turno de Color/);
    expect(b.cuantas(CANCELAR(ID_COLOR))).toBe(1);
  });

  it("409 fuera_de_plazo: dice que contacte al negocio con las horas del plazo y no cambia la lista", async () => {
    // Sin `horas_plazo` en el detalle: el texto no dice cuántas horas.
    backend({ [MIS_TURNOS]: [lista(T_COLOR)], [CANCELAR(ID_COLOR)]: [errorDePrueba(409, "fuera_de_plazo")] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Fuera de plazo: contactá al negocio.");
    expect(screen.getByRole("article", { name: "Color" })).toBeInTheDocument();
  });

  it("409 fuera_de_plazo con horas_plazo las incluye", async () => {
    backend({
      [MIS_TURNOS]: [lista(T_COLOR)],
      [CANCELAR(ID_COLOR)]: [{ status: 409, cuerpo: { detail: { codigo: "fuera_de_plazo", mensaje: "x", horas_plazo: 24 } } }],
    });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Fuera de plazo: contactá al negocio. Solo se puede cancelar un turno hasta 24 horas antes.");
  });

  it("409 fuera_de_plazo con 1 hora de plazo dice 'hora'", async () => {
    backend({
      [MIS_TURNOS]: [lista(T_COLOR)],
      [CANCELAR(ID_COLOR)]: [{ status: 409, cuerpo: { detail: { codigo: "fuera_de_plazo", mensaje: "x", horas_plazo: 1 } } }],
    });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("hasta 1 hora antes");
  });

  it.each([
    ["409 turno_no_modificable", errorDePrueba(409, "turno_no_modificable"), /ya no se puede modificar/],
    ["409 cambio_ya_pendiente", errorDePrueba(409, "cambio_ya_pendiente"), /cambio de horario esperando la respuesta del negocio/],
    ["404 no_encontrado", errorDePrueba(404, "no_encontrado"), /No encontramos ese turno/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s: lo explica y actualiza la lista", async (_n, error, mensaje) => {
    const b = backend({ [MIS_TURNOS]: [lista(T_COLOR, T_CORTE), lista(T_CORTE)], [CANCELAR(ID_COLOR)]: [error] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("status")).toHaveTextContent(mensaje);
    await waitFor(() => expect(screen.queryByRole("article", { name: "Color" })).not.toBeInTheDocument());
    expect(b.cuantas(MIS_TURNOS)).toBe(2);
  });

  const DUDA = "No pudimos confirmar si se canceló.";
  /** La pantalla de "no se sabe": un solo botón y nada para repetir el pedido. */
  async function verComoQuedo(titulo: string) {
    expect(await screen.findByRole("heading", { name: titulo })).toHaveFocus();
    expect(screen.getByText("Se cortó la conexión justo cuando tocaste. Antes de repetirlo, fijate cómo quedó.")).toBeInTheDocument();
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancelar|Cambiar|Guardar|Reintentar|Salir/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
  }
  const BAJA = "No sabemos si tu baja quedó guardada.";
  const FALLAS = [
    ["sin conexión", CAIDA],
    ["500", () => errorDePrueba(500, "error_interno")],
    ["503", () => errorDePrueba(503, "operacion_para_reintentar", { "Retry-After": "1" })],
  ] as const;

  async function cancelarCon(falla: () => RespuestaFalsa | Promise<never>, relectura: RespuestaFalsa | (() => Promise<never>)) {
    let lecturas = 0;
    const b = backend({
      [MIS_TURNOS]: () => (++lecturas === 1 ? lista(T_COLOR) : typeof relectura === "function" ? relectura() : relectura),
      [CANCELAR(ID_COLOR)]: () => falla(),
    });
    abrir();
    await abrirEnTalon("Color", "Cancelar");
    await tocarEnHoja("Sí, cancelar");
    return b;
  }

  it.each(FALLAS)("%s: relee y, si el turno sigue, no afirma que no se canceló", async (_n, falla) => {
    const b = await cancelarCon(falla, lista(T_COLOR));
    await verComoQuedo(BAJA);
    expect(await screen.findByRole("status")).toHaveTextContent(`${DUDA} Tu turno de Color por ahora sigue agendado: esperá unos instantes antes de volver a intentar.`);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Mis turnos" })).toHaveFocus();
    expect(b.cuantas(CANCELAR(ID_COLOR))).toBe(1);
  });

  it("sin respuesta, si al releer figura cancelado lo da por hecho", async () => {
    const hecho = conAnteriores([{ id: ID_COLOR, servicio: "Color", profesional: "Lucía Fernández", inicio: T_COLOR.inicio, fin: T_COLOR.fin, desenlace: "cancelado", motivo: null }]);
    await cancelarCon(CAIDA, hecho);
    expect(await screen.findByRole("status")).toHaveTextContent("Cancelaste tu turno de Color del lunes 21 de diciembre, 11:00 hs.");
  });

  it("sin respuesta, si el turno no está en ninguna lista lo dice", async () => {
    await cancelarCon(CAIDA, lista());
    await verComoQuedo(BAJA);
    expect(await screen.findByRole("status")).toHaveTextContent(`${DUDA} Ese turno ya no está entre los próximos.`);
  });

  it("sin respuesta y sin conexión para releer: queda el botón hasta que se pueda ver", async () => {
    let lecturas = 0;
    const b = backend({
      [MIS_TURNOS]: () => (++lecturas === 1 || lecturas === 5 ? lista(T_COLOR) : CAIDA()),
      [CANCELAR(ID_COLOR)]: CAIDA,
    });
    abrir();
    await abrirEnTalon("Color", "Cancelar");
    await tocarEnHoja("Sí, cancelar");
    await verComoQuedo(BAJA);
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    expect(screen.getByRole("heading", { name: BAJA })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión.");
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("article", { name: "Color" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("heading", { level: 2, name: "Mis turnos" })).toHaveFocus());
    expect(b.cuantas(CANCELAR(ID_COLOR))).toBe(1);
  });

  it("sin respuesta y con la sesión vencida al releer, pide el código diciendo que no se sabe", async () => {
    await cancelarCon(CAIDA, SIN_SESION);
    expect(await screen.findByRole("alert")).toHaveTextContent(`${DUDA} Tu sesión venció: pedí un código nuevo para ver cómo quedó.`);
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("si la sesión vence al confirmar, pide el código y al volver la confirmación sigue abierta (no se cancela sola)", async () => {
    const b = backend({
      [MIS_TURNOS]: [lista(T_COLOR), lista(T_COLOR)],
      [CANCELAR(ID_COLOR)]: [errorDePrueba(401, "sesion_invalida")],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cancelar");
    await userEvent.click(screen.getByRole("button", { name: "Sí, cancelar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Pedí un código nuevo para seguir.");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    expect(await screen.findByRole("dialog", { name: "¿Cancelar tu turno?" })).toBeInTheDocument();
    expect(b.cuantas(CANCELAR(ID_COLOR))).toBe(1);
  });
});

describe("mover un turno", () => {
  const HORARIOS = ["2026-12-22T10:00:00-03:00", "2026-12-22T15:30:00-03:00", "2026-12-28T09:00:00-03:00"];

  async function abrirMover(rutas: Rutas, turnos = [T_COLOR, T_CORTE]) {
    const b = backend({ [MIS_TURNOS]: [lista(...turnos), lista(...turnos)], ...rutas });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cambiar");
    return b;
  }

  it("los horarios salen del endpoint del turno (no del de la página) y usan el mismo selector", async () => {
    const b = await abrirMover({ [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }) });
    expect(await screen.findByRole("heading", { level: 3, name: "Horarios del martes 22 de diciembre" })).toBeInTheDocument();
    const [pedido] = b.llamadas.filter((l) => l.clave === HUECOS(ID_COLOR));
    const consulta = new URL(pedido!.url).searchParams;
    expect(Object.fromEntries(consulta)).toEqual({ desde: "2026-12-17", hasta: "2027-01-16" });
    expect(pedido?.credentials).toBe("include");
    expect(b.cuantas(`GET /negocios/${SLUG}/huecos`)).toBe(0);
    expect(screen.getByRole("group", { name: "Día" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar cambio" })).toBeDisabled();
  });

  it("al llegar al límite de anticipación del negocio avisa el plazo y el último día, y no ofrece más fechas", async () => {
    await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosNegocioDePrueba(HORARIOS, { limiteAlcanzado: true, ultimaFecha: "2027-01-16" }) }),
    });
    const fin = await screen.findByText(/Ya ves todas las fechas disponibles/);
    expect(fin).toHaveTextContent("hasta 30 días adelante");
    expect(fin).toHaveTextContent("el último día para reservar es el sábado 16 de enero");
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
  });

  it("'Ver más fechas' al mover pide la ventana siguiente del turno y desaparece al llegar al último día reservable", async () => {
    const b = await abrirMover({
      [HUECOS(ID_COLOR)]: (url) => {
        const desde = new URL(url).searchParams.get("desde");
        if (desde === "2026-12-17") return { cuerpo: huecosNegocioDePrueba(HORARIOS, { limiteAlcanzado: false, ultimaFecha: "2027-03-17" }) };
        return { cuerpo: huecosNegocioDePrueba(["2027-03-17T11:00:00-03:00"], { limiteAlcanzado: true, ultimaFecha: "2027-03-17" }) };
      },
    });
    await screen.findByRole("radio", { name: "10:00" });
    await userEvent.click(screen.getByRole("button", { name: "Ver más fechas" }));
    expect(await screen.findByText(/el último día para reservar es el miércoles 17 de marzo/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Ver más fechas" })).not.toBeInTheDocument();
    const pedidos = b.llamadas.filter((l) => l.clave === HUECOS(ID_COLOR));
    expect(pedidos).toHaveLength(2);
    expect(Object.fromEntries(new URL(pedidos[1]!.url).searchParams)).toEqual({ desde: "2027-01-17", hasta: "2027-02-16" });
    expect(b.cuantas(`GET /negocios/${SLUG}/huecos`)).toBe(0);
  });

  it("un pedido posterior al límite (200 con lista vacía y límite alcanzado) muestra el aviso, no un error", async () => {
    await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosNegocioDePrueba([], { limiteAlcanzado: true, ultimaFecha: "2027-01-16" }) }),
    });
    expect(await screen.findByText(/hasta 30 días adelante/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("mover con el horario elegido: movido, avisa y actualiza la lista", async () => {
    const b = await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [
        {
          cuerpo: {
            id: ID_COLOR,
            codigo: "K7M4",
            resultado: "movido",
            inicio: "2026-12-22T15:30:00-03:00",
            fin: "2026-12-22T17:00:00-03:00",
            inicio_propuesto: null,
            fin_propuesto: null,
            cambio_vence_en: null,
          } satisfies Esquemas["MovimientoOut"],
        },
      ],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    expect(screen.getByText("Nuevo horario: martes 22 de diciembre, 15:30 hs.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByText("Listo: tu turno de Color ahora es el martes 22 de diciembre, 15:30 hs.")).toBeInTheDocument();
    expect(cuerpos(b, MOVER(ID_COLOR))).toEqual([{ inicio: "2026-12-22T15:30:00-03:00" }]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() => expect(b.cuantas(MIS_TURNOS)).toBe(2));
  });

  it("mover con aprobación: dice que el horario original se mantiene hasta que el negocio responda", async () => {
    await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [
        {
          cuerpo: {
            id: ID_COLOR,
            codigo: "K7M4",
            resultado: "pendiente_de_aprobacion",
            inicio: "2026-12-21T11:00:00-03:00",
            fin: "2026-12-21T12:30:00-03:00",
            inicio_propuesto: "2026-12-22T15:30:00-03:00",
            fin_propuesto: "2026-12-22T17:00:00-03:00",
            cambio_vence_en: "2026-12-19T12:00:00-03:00",
          } satisfies Esquemas["MovimientoOut"],
        },
      ],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    const aviso = await screen.findByRole("status");
    expect(aviso).toHaveTextContent("Pedimos mover tu turno de Color al martes 22 de diciembre, 15:30 hs.");
    expect(aviso).toHaveTextContent("Tu turno sigue en su horario original (lunes 21 de diciembre, 11:00 hs) hasta que el negocio responda.");
  });

  it("un doble toque en 'Mover el turno' manda un solo pedido", async () => {
    const movimiento = retenida();
    const b = await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: movimiento.manejar,
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.dblClick(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(hoja().getByRole("button", { name: "Cerrar" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(document.querySelector(".ui-velo")!);
    await userEvent.click(screen.getByRole("button", { name: "Guardando…" }));
    expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement);
    await movimiento.soltar({
      cuerpo: { id: ID_COLOR, resultado: "movido", inicio: HORARIOS[1], fin: HORARIOS[1], inicio_propuesto: null, fin_propuesto: null, cambio_vence_en: null },
    });
    await screen.findByText(/Listo: tu turno de Color/);
    expect(b.cuantas(MOVER(ID_COLOR))).toBe(1);
  });

  it("'Cerrar' cierra la hoja sin pedir nada", async () => {
    const b = await abrirMover({ [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }) });
    await screen.findByRole("radio", { name: "15:30" });
    expect(screen.getByRole("dialog", { name: "Cambiar" })).toBeInTheDocument();
    await tocarEnHoja("Cerrar");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(b.cuantas(MOVER(ID_COLOR))).toBe(0);
  });

  it("409 fuera_de_plazo al pedir los horarios: lo dice con las horas y no ofrece el selector", async () => {
    await abrirMover({
      [HUECOS(ID_COLOR)]: [{ status: 409, cuerpo: { detail: { codigo: "fuera_de_plazo", mensaje: "x", horas_plazo: 48 } } }],
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Fuera de plazo: contactá al negocio. Solo se puede mover un turno hasta 48 horas antes.");
    expect(screen.queryByRole("group", { name: "Día" })).not.toBeInTheDocument();
    await tocarEnHoja("Cerrar");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["409 turno_no_modificable", errorDePrueba(409, "turno_no_modificable"), /ya no se puede modificar/],
    ["409 cambio_ya_pendiente", errorDePrueba(409, "cambio_ya_pendiente"), /cambio de horario esperando/],
    ["404 no_encontrado", errorDePrueba(404, "no_encontrado"), /No encontramos ese turno/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s al pedir los horarios: lo explica y 'Actualizar mis turnos' recarga la lista", async (_n, error, mensaje) => {
    const b = await abrirMover({ [HUECOS(ID_COLOR)]: [error] });
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    await userEvent.click(screen.getByRole("button", { name: "Actualizar mis turnos" }));
    expect(await screen.findByRole("status")).toHaveTextContent(mensaje);
    await waitFor(() => expect(b.cuantas(MIS_TURNOS)).toBe(2));
  });

  it("500 al pedir los horarios ofrece reintentar", async () => {
    const b = await abrirMover({ [HUECOS(ID_COLOR)]: [errorDePrueba(500, "error_interno"), errorDePrueba(500, "error_interno"), { cuerpo: huecosDePrueba(HORARIOS) }] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Algo salió mal de nuestro lado");
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("radio", { name: "15:30" })).toBeInTheDocument();
    expect(b.cuantas(HUECOS(ID_COLOR))).toBe(3);
  });

  it("sin horarios libres lo dice", async () => {
    await abrirMover({ [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba([]) }) });
    expect(await screen.findByText(/No hay horarios libres en los próximos 31 días/)).toBeInTheDocument();
  });

  it("401 al pedir los horarios: pide el código y al volver el panel de mover sigue abierto", async () => {
    const b = backend({
      [MIS_TURNOS]: [lista(T_COLOR), lista(T_COLOR)],
      [HUECOS(ID_COLOR)]: [errorDePrueba(401, "sesion_invalida"), { cuerpo: huecosDePrueba(HORARIOS) }],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cambiar");
    expect(await screen.findByText("Tu sesión venció. Pedí un código nuevo para seguir.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    expect(await screen.findByRole("radio", { name: "15:30" })).toBeInTheDocument();
    expect(b.cuantas(HUECOS(ID_COLOR))).toBe(2);
  });

  it("401 al mover: pide el código y conserva el horario elegido", async () => {
    backend({
      [MIS_TURNOS]: [lista(T_COLOR), lista(T_COLOR)],
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [errorDePrueba(401, "sesion_invalida")],
      [CODIGOS]: [CODIGO_ENVIADO],
      [INICIAR]: [SESION_INICIADA],
    });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    await abrirEnTalon("Color", "Cambiar");
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció");
    await userEvent.type(screen.getByLabelText("Email"), "ana@ejemplo.com");
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
    expect(await screen.findByText("Nuevo horario: martes 22 de diciembre, 15:30 hs.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar cambio" })).toBeEnabled();
  });

  it.each([
    ["409 horario_ocupado", errorDePrueba(409, "horario_ocupado"), "Ese horario se acaba de ocupar. Elegí otro."],
    ["422 horario_pasado", errorDePrueba(422, "horario_pasado"), "Ese horario ya pasó. Elegí otro."],
    ["422 horario_sin_cambios", errorDePrueba(422, "horario_sin_cambios"), "Elegiste el mismo horario que ya tenés. Elegí otro para moverlo."],
    ["422 anticipacion_insuficiente", errorDePrueba(422, "anticipacion_insuficiente"), "Ese horario ya no se puede reservar. Elegí otro."],
    ["422 fecha_fuera_de_rango", errorDePrueba(422, "fecha_fuera_de_rango"), "Ese horario ya no se puede reservar. Elegí otro."],
  ] satisfies [string, RespuestaFalsa, string][])("%s: avisa, limpia el horario y vuelve a pedir los horarios", async (_n, error, mensaje) => {
    const b = await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [error],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByText(mensaje)).toBeInTheDocument();
    await waitFor(() => expect(b.cuantas(HUECOS(ID_COLOR))).toBe(2));
    expect(await screen.findByRole("radio", { name: "15:30" })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Guardar cambio" })).toBeDisabled();
  });

  it("409 demasiados_cambios al mover: dice que se comunique con el negocio, sin reintentar ni elegir otro horario", async () => {
    const b = await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [errorDePrueba(409, "demasiados_cambios")],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    const aviso = await screen.findByRole("alert");
    expect(aviso).toHaveTextContent("comunicate con el negocio");
    expect(screen.queryByRole("button", { name: /reintentar/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Día" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "15:30" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Guardar cambio" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
    expect(b.cuantas(MOVER(ID_COLOR))).toBe(1);
    expect(b.cuantas(HUECOS(ID_COLOR))).toBe(1);
  });

  it.each([
    ["turno", /Este turno ya se movió el máximo de veces/],
    ["cliente", /máximo de cambios de horario permitidos para tus turnos/],
  ])("409 demasiados_cambios (motivo %s) al mover: muestra el texto de ese tope", async (motivo, texto) => {
    await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [{ status: 409, cuerpo: { detail: { codigo: "demasiados_cambios", mensaje: "x", motivo } } }],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(texto);
    expect(screen.queryByRole("button", { name: "Guardar cambio" })).not.toBeInTheDocument();
  });

  it("409 demasiados_cambios al pedir los horarios: lo explica y no ofrece el selector", async () => {
    await abrirMover({ [HUECOS(ID_COLOR)]: [errorDePrueba(409, "demasiados_cambios")] });
    expect(await screen.findByRole("alert")).toHaveTextContent("comunicate con el negocio");
    expect(screen.queryByRole("group", { name: "Día" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /reintentar/i })).not.toBeInTheDocument();
  });

  it("409 fuera_de_plazo al mover: lo dice con las horas", async () => {
    await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [{ status: 409, cuerpo: { detail: { codigo: "fuera_de_plazo", mensaje: "x", horas_plazo: 24 } } }],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByText("Fuera de plazo: contactá al negocio. Solo se puede mover un turno hasta 24 horas antes.")).toBeInTheDocument();
  });

  it.each([
    ["409 turno_no_modificable", errorDePrueba(409, "turno_no_modificable"), /ya no se puede modificar/],
    ["409 cambio_ya_pendiente", errorDePrueba(409, "cambio_ya_pendiente"), /cambio de horario esperando/],
    ["404 no_encontrado", errorDePrueba(404, "no_encontrado"), /No encontramos ese turno/],
  ] satisfies [string, RespuestaFalsa, RegExp][])("%s al mover: avisa y actualiza la lista", async (_n, error, mensaje) => {
    const b = await abrirMover({
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: [error],
    });
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await userEvent.click(screen.getByRole("button", { name: "Guardar cambio" }));
    expect(await screen.findByRole("status")).toHaveTextContent(mensaje);
    await waitFor(() => expect(b.cuantas(MIS_TURNOS)).toBe(2));
  });

  const DUDA = "No pudimos confirmar si se cambió.";

  it.each([
    ["ya figura en el horario pedido", lista(turno({ inicio: HORARIOS[1]! })), "status", "Listo: tu turno de Color ahora es el martes 22 de diciembre, 15:30 hs."],
    ["figura como cambio pedido", lista(turno({ inicio_propuesto: HORARIOS[1]! })), "status", "Pedimos mover tu turno de Color al martes 22 de diciembre, 15:30 hs."],
    ["sigue en el de antes", lista(T_COLOR), "status", `${DUDA} Tu turno de Color por ahora sigue el lunes 21 de diciembre, 11:00 hs.`],
    ["ya no está", lista(), "status", `${DUDA} Ese turno ya no está entre los próximos.`],
    ["no se puede releer", errorDePrueba(500, "error_interno"), "alert", "Seguimos sin conexión. Probá de nuevo en un rato."],
    ["encuentra la sesión vencida", SIN_SESION, "alert", `${DUDA} Tu sesión venció: pedí un código nuevo para ver cómo quedó.`],
  ] satisfies [string, RespuestaFalsa, string, string][])("sin respuesta al mover, si al releer %s lo dice así", async (_n, relectura, rol, mensaje) => {
    const b = backend({
      [MIS_TURNOS]: [lista(T_COLOR), relectura],
      [HUECOS(ID_COLOR)]: () => ({ cuerpo: huecosDePrueba(HORARIOS) }),
      [MOVER(ID_COLOR)]: CAIDA,
    });
    abrir();
    await abrirEnTalon("Color", "Cambiar");
    await userEvent.click(await screen.findByRole("radio", { name: "15:30" }));
    await tocarEnHoja("Guardar cambio");
    // Si la relectura no prueba que se hizo, primero se dice que no se sabe.
    if (!/^(Listo|Pedimos)|sesión venció/.test(mensaje)) {
      expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toHaveFocus();
      expect(screen.queryByRole("article")).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    }
    expect(await screen.findByRole(rol)).toHaveTextContent(mensaje);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(b.cuantas(MOVER(ID_COLOR))).toBe(1);
  });
});

describe("rutas y negocios", () => {
  it("un slug anterior lleva al vigente en la misma pantalla", async () => {
    instalarBackend({
      "GET /negocios/barberia-vieja": [{ cuerpo: negocioConEquipo({ slug: "barberia-nueva", nombre: "Barbería Nueva" }) }],
      "GET /negocios/barberia-nueva": [{ cuerpo: negocioConEquipo({ slug: "barberia-nueva", nombre: "Barbería Nueva" }) }],
      "GET /negocios/barberia-nueva/mis-turnos": [lista(T_COLOR)],
    });
    abrir("/barberia-vieja/mis-turnos");
    expect(await screen.findByRole("article", { name: "Color" })).toBeInTheDocument();
    expect(screen.getByTestId("ubicacion")).toHaveTextContent("/barberia-nueva/mis-turnos");
  });

  it("un negocio que no está disponible muestra la página de aviso", async () => {
    instalarBackend({ [NEGOCIO]: [NO_DISPONIBLE] });
    abrir();
    expect(await screen.findByRole("heading", { name: "Esta página no está disponible" })).toBeInTheDocument();
  });

  it("un nombre reservado o inválido no consulta al backend", () => {
    const b = instalarBackend({});
    abrir("/precios/mis-turnos");
    expect(screen.getByRole("heading", { name: "No encontramos esta página" })).toBeInTheDocument();
    expect(b.llamadas).toHaveLength(0);
  });

  it("desde la página del negocio hay un enlace a mis turnos", async () => {
    backend({});
    abrir(`/${SLUG}`);
    expect(await screen.findByRole("link", { name: "Mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
  });

  it("los colores del negocio se aplican igual que en su página", async () => {
    backend({ [NEGOCIO]: [{ cuerpo: negocioConEquipo({ color_principal: "#d81b60" }) }], [MIS_TURNOS]: [lista(T_COLOR)] });
    abrir();
    await screen.findByRole("article", { name: "Color" });
    expect(document.querySelector<HTMLElement>(".pagina-cliente")?.style.getPropertyValue("--negocio-acento")).toMatch(/^#[0-9A-F]{6}$/);
  });
});

describe("Mis turnos: qué pasó con el pedido de cambio", () => {
  it.each([
    ["aprobado", "Cambio aprobado.", "Este es tu horario nuevo."],
    ["rechazado", "No pudieron cambiarlo.", "Tu turno sigue en este horario."],
    ["vencido", "Tu pedido de cambio venció.", "Tu turno sigue en este horario."],
  ] as const)("un pedido %s se cuenta dentro de la tarjeta del turno, sin botón para cerrarlo", async (resultado, titulo, detalle) => {
    backend({ [MIS_TURNOS]: [lista(turno({ resultado_cambio: resultado }), T_CORTE)] });
    abrir();
    const tarjeta = await screen.findByRole("article", { name: "Color" });
    const franja = within(tarjeta).getByText(titulo).closest(".resultado-cambio") as HTMLElement;
    expect(franja).toHaveClass(`resultado-cambio-${resultado}`);
    expect(franja).toHaveTextContent(`${titulo} ${detalle}`);
    expect(within(franja).queryByRole("button")).not.toBeInTheDocument();
    // Debajo del servicio y antes del pie del talón (lo que va sobre la línea punteada).
    const servicio = within(tarjeta).getByText("Color con Lucía Fernández");
    expect(servicio.compareDocumentPosition(franja) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
    expect(franja.compareDocumentPosition(within(tarjeta).getByText("K7M4 · Agendado")) & Node.DOCUMENT_POSITION_FOLLOWING).not.toBe(0);
    expect(screen.getByRole("article", { name: "Corte de pelo" }).querySelector(".resultado-cambio")).toBeNull();
  });

  it.each([
    ["sin resultado", turno()],
    ["con un backend que todavía no informa el dato", { ...turno(), resultado_cambio: undefined as never }],
  ])("%s no muestra ninguna franja", async (_caso, propio) => {
    backend({ [MIS_TURNOS]: [lista(propio)] });
    abrir();
    const tarjeta = await screen.findByRole("article", { name: "Color" });
    expect(tarjeta.querySelector(".resultado-cambio")).toBeNull();
  });
});

describe("cuando cambió quién atiende", () => {
  it("la tarjeta dice quién atendía antes y quién ahora", async () => {
    backend({ [MIS_TURNOS]: [lista({ ...T_COLOR, atendia_antes: "Juanita" })] });
    abrir();
    const tarjeta = await screen.findByRole("article", { name: "Color" });
    expect(tarjeta).toHaveTextContent("Color con Lucía Fernández");
    expect(tarjeta).toHaveTextContent("Cambió quién te atiende.Juanita ya no atiende. Ahora es con Lucía Fernández.");
  });

  it("sin cambio no se dice nada", async () => {
    backend({ [MIS_TURNOS]: [lista({ ...T_COLOR, atendia_antes: null })] });
    abrir();
    expect(await screen.findByRole("article", { name: "Color" })).not.toHaveTextContent("Cambió quién te atiende");
  });

  it("sin resolver: al querer cambiarlo dice que escriba al local y no pide horarios", async () => {
    const servidor = backend({ [MIS_TURNOS]: [lista({ ...T_COLOR, profesional_atiende: false })] });
    const u = userEvent.setup();
    abrir();
    await u.click(await screen.findByRole("button", { name: /Ver talón de Color/ }));
    await u.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cambiar" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Lucía Fernández ya no atiende. Para cambiarlo, escribile al local.");
    expect(servidor.cuantas(HUECOS(ID_COLOR))).toBe(0);
  });
});
