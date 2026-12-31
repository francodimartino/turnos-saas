import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type { Esquemas } from "../api/tipos";
import { acortarTiempoMaximo, errorDePrueba, instalarBackend, negocioConEquipo, retenida, SIN_RESPUESTA, type RespuestaFalsa } from "../test/falsoBackend";

const SLUG = "barberia-del-centro";
const NEGOCIO = `GET /negocios/${SLUG}`;
const VER = `GET /negocios/${SLUG}/mis-datos`;
const BORRAR = `DELETE /negocios/${SLUG}/mis-datos`;
const CODIGOS = `POST /negocios/${SLUG}/codigos`;
const INICIAR = `POST /negocios/${SLUG}/sesion`;
const REAUTENTICAR = `POST /negocios/${SLUG}/sesion/reautenticar`;
const MIS_TURNOS = `GET /negocios/${SLUG}/mis-turnos`;
const EDITAR = `PATCH /negocios/${SLUG}/mis-datos`;
const PEDIR_EMAIL = `POST /negocios/${SLUG}/mis-datos/email/codigos`;
const CAMBIAR_EMAIL = `POST /negocios/${SLUG}/mis-datos/email`;
const CAIDA = () => Promise.reject(new TypeError("Failed to fetch"));

const EMAIL = "ana.gomez@ejemplo.com";

function datos(cambios: Partial<Esquemas["MisDatosOut"]> = {}): RespuestaFalsa {
  const cuerpo: Esquemas["MisDatosOut"] = {
    nombre: "Ana Gómez",
    telefono: "+5493415551234",
    email: EMAIL,
    canales: [
      { canal: "whatsapp", identificador: "+5493415551234", verificado: true },
      { canal: "telegram", identificador: "98765", verificado: false },
    ],
    politica: { version: "2026-03", aceptada_at: "2026-11-03T14:30:00Z" },
    lista_espera: [],
    ...cambios,
  };
  return { cuerpo };
}

const SIN_SESION = errorDePrueba(401, "sesion_invalida");
const HACE_FALTA_CODIGO = errorDePrueba(403, "requiere_codigo_reciente");
const CODIGO_ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };
const SESION_INICIADA: RespuestaFalsa = { cuerpo: { estado: "sesion_iniciada", expira_en_seg: 2_592_000 } };
const REAUTENTICADA: RespuestaFalsa = { cuerpo: { estado: "reautenticada" } };
const BORRADO: RespuestaFalsa = { status: 204 };

function Ubicacion() {
  const { pathname, search, hash } = useLocation();
  return <p data-testid="ubicacion">{`${pathname}${search}${hash}`}</p>;
}

type Rutas = Parameters<typeof instalarBackend>[0];

function backend(rutas: Rutas) {
  return instalarBackend({ [NEGOCIO]: [{ cuerpo: negocioConEquipo() }], ...rutas });
}

function abrir(ruta = `/${SLUG}/mis-datos`) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <App />
      <Ubicacion />
    </MemoryRouter>,
  );
}

const cuerpos = (b: ReturnType<typeof instalarBackend>, clave: string) => b.llamadas.filter((l) => l.clave === clave).map((l) => l.cuerpo);

const campo = (etiqueta: "Nombre" | "WhatsApp" | "Email") => screen.getByLabelText(etiqueta);
const hoja = () => within(screen.getByRole("dialog"));

/** Pide el código con el email de la ficha y lo escribe: el paso común de ingresar y de verificar de nuevo. */
async function pedirYEscribirCodigo() {
  await userEvent.type(await screen.findByLabelText("Email"), EMAIL);
  await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
  await userEvent.type(await screen.findByLabelText("Código de 6 números"), "123456");
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  delete window.turnstile;
  document.title = "";
});

describe("/<slug>/mis-datos: con un código reciente", () => {
  it("muestra el nombre, el teléfono, el email, los canales y la política aceptada, con la fecha en la hora del negocio", async () => {
    const b = backend({ [VER]: [datos()] });
    abrir();
    expect(await screen.findByRole("heading", { level: 2, name: "Mis datos" })).toBeInTheDocument();
    const politica = await screen.findByText(/^Aceptaste la/);
    expect(campo("Nombre")).toHaveValue("Ana Gómez");
    expect(campo("WhatsApp")).toHaveValue("+5493415551234");
    expect(campo("Email")).toHaveValue(EMAIL);
    expect(campo("Email")).toHaveAccessibleDescription("Si lo cambiás, te pedimos un código.");
    const canales = screen.getByRole("list", { name: "Canales de contacto" });
    const items = within(canales).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("WhatsApp");
    expect(items[0]).toHaveTextContent("+5493415551234");
    expect(items[0]).toHaveTextContent("Verificado");
    expect(items[1]).toHaveTextContent("Telegram");
    expect(items[1]).toHaveTextContent("98765");
    expect(items[1]).toHaveTextContent("Sin verificar");
    expect(politica).toHaveTextContent("Aceptaste la política de privacidad (versión 2026-03) el 3 de noviembre de 2026 a las 11:30.");
    expect(within(politica).getByRole("link", { name: "política de privacidad" })).toHaveAttribute("href", "/privacidad");
    // Orden: formulario, canales, política, borrar y la vuelta al negocio.
    const enOrden = [screen.getByRole("button", { name: "Guardar" }), canales, politica, screen.getByRole("button", { name: "Borrar mis datos" }), screen.getByRole("link", { name: "Volver a la página del negocio" })];
    enOrden.slice(1).forEach((siguiente, i) => expect(enOrden[i]!.compareDocumentPosition(siguiente) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy());
    expect(b.llamadas.find((l) => l.clave === VER)?.credentials).toBe("include");
    expect(b.llamadas.find((l) => l.clave === VER)?.headers.has("Authorization")).toBe(false);
    await waitFor(() => expect(document.title).toBe("Mis datos — Barbería del Centro"));
  });

  it("con el navegador en otra zona horaria la fecha de la política sigue siendo la del negocio", async () => {
    const original = process.env["TZ"];
    process.env["TZ"] = "Asia/Tokyo";
    try {
      backend({ [VER]: [datos()] });
      abrir();
      expect(await screen.findByText(/^Aceptaste la/)).toHaveTextContent("el 3 de noviembre de 2026 a las 11:30.");
    } finally {
      if (original === undefined) delete process.env["TZ"];
      else process.env["TZ"] = original;
    }
  });

  it("lo que la ficha no tiene se dice sin inventar nada: sin email, sin canales y sin política", async () => {
    backend({ [VER]: [datos({ email: null, nombre: null, canales: [], politica: null })] });
    abrir();
    expect(await screen.findByText("No hay una política aceptada.")).toBeInTheDocument();
    expect(campo("Nombre")).toHaveValue("");
    expect(campo("Email")).toHaveValue("");
    expect(screen.getByText("No tenés canales de contacto cargados.")).toBeInTheDocument();
  });

  it("mientras carga avisa y un error del servidor se puede reintentar", async () => {
    // El servidor no responde hasta que el test lo suelta, y solo después de que el pedido llegó.
    const carga = retenida();
    let pedidos = 0;
    backend({
      [VER]: () => (++pedidos === 1 ? carga.manejar() : datos()),
    });
    abrir();
    const texto = await screen.findByText("Cargando tus datos…");
    expect(texto.parentElement).toHaveAttribute("role", "status");
    expect(texto.parentElement).toHaveAttribute("aria-busy", "true");
    await carga.soltar(errorDePrueba(503, "servicio_ocupado", { "Retry-After": "5" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("El servicio no está disponible en este momento. Probá de nuevo en 5 segundos.");
    expect(screen.getByRole("heading", { level: 3, name: "Algo se trabó." })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByRole("list", { name: "Canales de contacto" })).toBeInTheDocument();
  });

  it("un nombre reservado como dirección no se trata como negocio", async () => {
    const b = backend({});
    abrir("/privacidad/mis-datos");
    expect(await screen.findByRole("heading", { name: "No encontramos esta página" })).toBeInTheDocument();
    expect(b.cuantas(VER)).toBe(0);
  });

  it("ofrece volver a mis turnos y a la página del negocio", async () => {
    backend({ [VER]: [datos()] });
    abrir();
    await screen.findByRole("list", { name: "Canales de contacto" });
    expect(screen.getByRole("link", { name: "Mis turnos" })).toHaveAttribute("href", `/${SLUG}/mis-turnos`);
    expect(screen.getByRole("link", { name: "Volver a la página del negocio" })).toHaveAttribute("href", `/${SLUG}`);
  });

  it("desde mis turnos hay un enlace a mis datos", async () => {
    backend({ [MIS_TURNOS]: [{ cuerpo: { turnos: [], cancelados: [] } }] });
    abrir(`/${SLUG}/mis-turnos`);
    expect(await screen.findByRole("link", { name: "Mis datos" })).toHaveAttribute("href", `/${SLUG}/mis-datos`);
  });
});

describe("/<slug>/mis-datos: hace falta un código reciente", () => {
  it("si el servidor responde requiere_codigo_reciente pide uno nuevo con el email, lo canjea por reautenticar y muestra los datos", async () => {
    const b = backend({
      [VER]: [HACE_FALTA_CODIGO, datos()],
      [CODIGOS]: [CODIGO_ENVIADO],
      [REAUTENTICAR]: [REAUTENTICADA],
    });
    abrir();
    expect(await screen.findByText(/confirmes de nuevo tu email/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Canales de contacto" })).not.toBeInTheDocument();
    await pedirYEscribirCodigo();
    await screen.findByRole("list", { name: "Canales de contacto" });
    expect(campo("Nombre")).toHaveValue("Ana Gómez");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: EMAIL, turnstile_token: null }]);
    expect(cuerpos(b, REAUTENTICAR)).toEqual([{ email: EMAIL, codigo: "123456" }]);
    expect(b.cuantas(INICIAR)).toBe(0);
    expect(b.cuantas(VER)).toBe(2);
    expect(b.llamadas.find((l) => l.clave === REAUTENTICAR)?.credentials).toBe("include");
  });

  it("con Turnstile activo no deja pedir el código hasta resolver el desafío y manda el token", async () => {
    let opciones: { callback: (t: string) => void } | null = null;
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    window.turnstile = {
      render: vi.fn((_c: HTMLElement, o: { callback: (t: string) => void }) => {
        opciones = o;
        return "w1";
      }),
      reset: vi.fn(),
      remove: vi.fn(),
    };
    const b = backend({ [VER]: [HACE_FALTA_CODIGO], [CODIGOS]: [CODIGO_ENVIADO] });
    abrir();
    await userEvent.type(await screen.findByLabelText("Email"), EMAIL);
    expect(screen.getByRole("button", { name: "Mandame el código" })).toBeDisabled();
    await waitFor(() => expect(opciones).not.toBeNull());
    opciones!.callback("token-1");
    await waitFor(() => expect(screen.getByRole("button", { name: "Mandame el código" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Mandame el código" }));
    await screen.findByLabelText("Código de 6 números");
    expect(cuerpos(b, CODIGOS)).toEqual([{ email: EMAIL, turnstile_token: "token-1" }]);
  });

  it("un código rechazado muestra el mensaje genérico y deja pedir otro", async () => {
    backend({ [VER]: [HACE_FALTA_CODIGO], [CODIGOS]: [CODIGO_ENVIADO], [REAUTENTICAR]: [errorDePrueba(401, "codigo_invalido")] });
    abrir();
    await pedirYEscribirCodigo();
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("El código no es válido o venció. Revisalo o pedí uno nuevo.");
    expect(alerta).not.toHaveTextContent(/intento/i);
    expect(screen.getByRole("button", { name: "Pedir un código nuevo" })).toBeEnabled();
  });

  it("si la sesión se vence mientras tanto (sesion_invalida) pasa al ingreso completo con un aviso", async () => {
    const b = backend({
      [VER]: [HACE_FALTA_CODIGO, datos()],
      [CODIGOS]: [CODIGO_ENVIADO],
      [REAUTENTICAR]: [SIN_SESION],
      [INICIAR]: [SESION_INICIADA],
    });
    abrir();
    await pedirYEscribirCodigo();
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Ingresá de nuevo con tu email.");
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(b.cuantas(INICIAR)).toBe(0);
  });
});

describe("/<slug>/mis-datos: sin sesión", () => {
  it("pide el email, manda el código, abre la sesión con POST /sesion y muestra los datos", async () => {
    const b = backend({ [VER]: [SIN_SESION, datos()], [CODIGOS]: [CODIGO_ENVIADO], [INICIAR]: [SESION_INICIADA] });
    abrir();
    expect(await screen.findByText(/Para ver, cambiar o borrar tus datos, ingresá con el email con el que reservaste/)).toBeInTheDocument();
    await pedirYEscribirCodigo();
    await screen.findByRole("list", { name: "Canales de contacto" });
    expect(campo("Nombre")).toHaveValue("Ana Gómez");
    expect(cuerpos(b, INICIAR)).toEqual([{ email: EMAIL, codigo: "123456" }]);
    expect(b.cuantas(REAUTENTICAR)).toBe(0);
  });
});

async function abrirConfirmacion() {
  await screen.findByRole("list", { name: "Canales de contacto" });
  await userEvent.click(screen.getByRole("button", { name: "Borrar mis datos" }));
  return screen.findByRole("dialog", { name: "¿Borrar tus datos?" });
}

describe("borrar mis datos", () => {
  it("pide confirmación con el texto de qué se borra y no manda nada hasta confirmar; volver la cierra", async () => {
    const b = backend({ [VER]: [datos()], [BORRAR]: [BORRADO] });
    abrir();
    const confirmacion = await abrirConfirmacion();
    expect(confirmacion).toHaveTextContent("Se borran tu nombre, tu teléfono, tu email y la política de privacidad que aceptaste.");
    expect(confirmacion).toHaveTextContent("Se borran tus canales de contacto.");
    expect(confirmacion).toHaveTextContent("Se cierran todas tus sesiones, en este y en otros dispositivos.");
    expect(confirmacion).toHaveTextContent("Se cancelan tus turnos pendientes de aprobación que todavía no empezaron.");
    expect(confirmacion).toHaveTextContent("Tus turnos confirmados quedan en la agenda del negocio, sin tus datos.");
    expect(confirmacion).toHaveTextContent("No se puede deshacer.");
    expect(b.cuantas(BORRAR)).toBe(0);
    await userEvent.click(within(confirmacion).getByRole("button", { name: "Volver" }));
    expect(screen.queryByRole("dialog", { name: "¿Borrar tus datos?" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Borrar mis datos" })).toHaveFocus();
    expect(b.cuantas(BORRAR)).toBe(0);
  });

  it("al confirmar llama al DELETE una sola vez aunque se toque dos veces, vuelve a la página del negocio y avisa que la sesión terminó", async () => {
    // El servidor no responde hasta que el test lo suelta: el pedido sigue en vuelo durante los dos toques.
    const borrado = retenida();
    const b = backend({ [VER]: [datos()], [BORRAR]: borrado.manejar });
    abrir();
    const confirmacion = await abrirConfirmacion();
    await userEvent.dblClick(within(confirmacion).getByRole("button", { name: "Sí, borrar mis datos" }));
    expect(screen.getByRole("button", { name: "Borrando…" })).toBeDisabled();
    expect(hoja().getByRole("button", { name: "Volver" })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(document.querySelector(".ui-velo")!);
    await userEvent.click(screen.getByRole("button", { name: "Borrando…" }));
    expect(screen.getByRole("dialog")).toContainElement(document.activeElement as HTMLElement);
    await borrado.soltar(BORRADO);
    expect(await screen.findByText("Borramos tus datos y cerramos tu sesión.")).toBeInTheDocument();
    expect(screen.getByTestId("ubicacion")).toHaveTextContent(new RegExp(`^/${SLUG}$`));
    expect(await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" })).toBeInTheDocument();
    expect(b.cuantas(BORRAR)).toBe(1);
    const llamada = b.llamadas.find((l) => l.clave === BORRAR);
    expect(llamada?.credentials).toBe("include");
    expect(llamada?.cuerpo).toBeUndefined();
    expect(screen.queryByText("Ana Gómez")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(EMAIL);
  });

  it("el aviso de borrado no depende de la dirección ni del almacenamiento: al recargar la página del negocio ya no está", async () => {
    backend({ [VER]: [datos()], [BORRAR]: [BORRADO] });
    const { unmount } = abrir();
    await userEvent.click(await screen.findByRole("button", { name: "Borrar mis datos" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, borrar mis datos" }));
    await screen.findByText("Borramos tus datos y cerramos tu sesión.");
    unmount();
    backend({});
    abrir(`/${SLUG}`);
    await screen.findByRole("heading", { level: 1, name: "Barbería del Centro" });
    expect(screen.queryByText("Borramos tus datos y cerramos tu sesión.")).not.toBeInTheDocument();
  });

  it("con el código vencido (403) pide verificar de nuevo, explica por qué y después de verificar vuelve a los datos sin borrar nada", async () => {
    const b = backend({
      [VER]: [datos()],
      [BORRAR]: [HACE_FALTA_CODIGO, BORRADO],
      [CODIGOS]: [CODIGO_ENVIADO],
      [REAUTENTICAR]: [REAUTENTICADA],
    });
    abrir();
    const confirmacion = await abrirConfirmacion();
    await userEvent.click(within(confirmacion).getByRole("button", { name: "Sí, borrar mis datos" }));
    expect(await screen.findByText(/Pasaron más de 10 minutos desde que confirmaste tu código/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "¿Borrar tus datos?" })).not.toBeInTheDocument();
    await pedirYEscribirCodigo();
    expect(await screen.findByRole("list", { name: "Canales de contacto" })).toBeInTheDocument();
    expect(cuerpos(b, REAUTENTICAR)).toEqual([{ email: EMAIL, codigo: "123456" }]);
    // Nada se borra solo: hay que confirmar otra vez.
    expect(b.cuantas(BORRAR)).toBe(1);
    expect(screen.queryByRole("dialog", { name: "¿Borrar tus datos?" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Borrar mis datos" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, borrar mis datos" }));
    expect(await screen.findByText("Borramos tus datos y cerramos tu sesión.")).toBeInTheDocument();
    expect(b.cuantas(BORRAR)).toBe(2);
  });

  it("con la sesión vencida (401) vuelve al ingreso con un aviso", async () => {
    backend({ [VER]: [datos()], [BORRAR]: [SIN_SESION] });
    abrir();
    const confirmacion = await abrirConfirmacion();
    await userEvent.click(within(confirmacion).getByRole("button", { name: "Sí, borrar mis datos" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Ingresá de nuevo con tu email.");
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.queryByText("Ana Gómez")).not.toBeInTheDocument();
  });

  it("si el servidor no puede borrar ahora (503 borrado_no_disponible) lo dice, no borra nada y deja reintentar", async () => {
    const b = backend({
      [VER]: [datos()],
      [BORRAR]: [{ status: 503, cuerpo: { detail: { codigo: "borrado_no_disponible", mensaje: "x" } }, headers: { "Retry-After": "30" } }, BORRADO],
    });
    abrir();
    const confirmacion = await abrirConfirmacion();
    await userEvent.click(within(confirmacion).getByRole("button", { name: "Sí, borrar mis datos" }));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent("No pudimos borrar tus datos ahora. Tus datos siguen como estaban. Probá de nuevo en 30 segundos.");
    expect(campo("Nombre")).toHaveValue("Ana Gómez");
    await userEvent.click(screen.getByRole("button", { name: "Sí, borrar mis datos" }));
    expect(await screen.findByText("Borramos tus datos y cerramos tu sesión.")).toBeInTheDocument();
    expect(b.cuantas(BORRAR)).toBe(2);
  });

  const BAJA = "No sabemos si tu baja quedó guardada.";
  const verComoQuedo = () => userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));

  it("sin conexión no afirma que no se borró ni ofrece repetir: solo ver cómo quedó", async () => {
    let cortada = true;
    let lecturas = 0;
    backend({
      [VER]: () => (++lecturas > 1 && cortada ? CAIDA() : datos()),
      [BORRAR]: CAIDA,
    });
    abrir();
    const confirmacion = await abrirConfirmacion();
    await userEvent.click(within(confirmacion).getByRole("button", { name: "Sí, borrar mis datos" }));
    expect(await screen.findByRole("heading", { name: BAJA })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Sí, borrar mis datos" })).not.toBeInTheDocument();
    await verComoQuedo();
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    cortada = false;
    await verComoQuedo();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(campo("Nombre")).toHaveValue("Ana Gómez");
    expect(document.activeElement).not.toBe(document.body);
    expect(await abrirConfirmacion()).toHaveTextContent("No se puede deshacer.");
  });
});

describe("borrar con el servidor que no contesta a tiempo", () => {
  it("si ya se borraron, al ver cómo quedó la sesión terminó y pide ingresar de nuevo", async () => {
    acortarTiempoMaximo();
    const b = backend({ [VER]: [datos(), SIN_SESION], [BORRAR]: SIN_RESPUESTA });
    abrir();
    const confirmacion = await abrirConfirmacion();
    await userEvent.click(within(confirmacion).getByRole("button", { name: "Sí, borrar mis datos" }));
    await userEvent.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByLabelText("Email")).toBeInTheDocument();
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas(VER)).toBe(2);
  });
});

describe("nada personal queda en el navegador ni en la dirección", () => {
  it("ni mostrando los datos, ni verificando el código, ni borrándolos: almacenamiento, cookies de JavaScript y dirección sin datos personales", async () => {
    const b = backend({
      [VER]: [HACE_FALTA_CODIGO, datos()],
      [CODIGOS]: [CODIGO_ENVIADO],
      [REAUTENTICAR]: [REAUTENTICADA],
      [BORRAR]: [BORRADO],
    });
    const direcciones: string[] = [];
    const sinPersonales = () => {
      expect(localStorage.length).toBe(0);
      expect(sessionStorage.length).toBe(0);
      expect(document.cookie).toBe("");
      const ubicacion = screen.getByTestId("ubicacion").textContent ?? "";
      direcciones.push(ubicacion);
      for (const dato of ["Ana", "G%C3%B3mez", "Gómez", "ana.gomez", "ejemplo.com", "5493415551234", "98765", "123456"]) {
        expect(ubicacion).not.toContain(dato);
        expect(document.location.href).not.toContain(dato);
      }
      expect(document.location.search + document.location.hash).toBe("");
    };
    abrir();
    await screen.findByLabelText("Email");
    sinPersonales();
    await pedirYEscribirCodigo();
    await screen.findByRole("list", { name: "Canales de contacto" });
    sinPersonales();
    await userEvent.click(screen.getByRole("button", { name: "Borrar mis datos" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, borrar mis datos" }));
    await screen.findByText("Borramos tus datos y cerramos tu sesión.");
    sinPersonales();
    expect(direcciones).toEqual([`/${SLUG}/mis-datos`, `/${SLUG}/mis-datos`, `/${SLUG}`]);
    // Los pedidos tampoco llevan datos en la dirección: el email y el código viajan en el cuerpo.
    for (const llamada of b.llamadas) {
      // Al volver a la página del negocio se piden horarios: ahí solo viajan el servicio, el profesional y las fechas.
      if (!llamada.clave.endsWith("/huecos")) expect(new URL(llamada.url).search).toBe("");
      expect(llamada.headers.has("Authorization")).toBe(false);
    }
  });
});

async function abrirFormulario(rutas: Rutas = {}) {
  const b = backend({ [VER]: [datos()], ...rutas });
  abrir();
  await screen.findByRole("list", { name: "Canales de contacto" });
  return b;
}

async function escribir(etiqueta: "Nombre" | "WhatsApp" | "Email", valor: string) {
  await userEvent.clear(campo(etiqueta));
  if (valor !== "") await userEvent.type(campo(etiqueta), valor);
}

const guardar = () => userEvent.click(screen.getByRole("button", { name: "Guardar" }));
const ficha = (cambios: Partial<Esquemas["MisDatosOut"]>) => datos(cambios);

describe("editar el nombre y el WhatsApp", () => {
  it("manda solo lo que cambió, con el teléfono normalizado; mientras espera no se repite ni se pierde el foco", async () => {
    const pedido = retenida();
    const b = await abrirFormulario({ [EDITAR]: pedido.manejar });
    await escribir("WhatsApp", "11 5555-9999");
    await userEvent.dblClick(screen.getByRole("button", { name: "Guardar" }));
    await pedido.llego;
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    for (const etiqueta of ["Nombre", "WhatsApp", "Email"] as const) expect(campo(etiqueta)).toHaveAttribute("readonly");
    await userEvent.click(screen.getByRole("button", { name: "Guardando…" }));
    await userEvent.type(campo("Nombre"), "{Enter}");
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas(EDITAR)).toBe(1);
    await pedido.soltar(ficha({ telefono: "+5491155559999" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Guardado");
    expect(cuerpos(b, EDITAR)).toEqual([{ telefono: "+5491155559999" }]);
    expect(campo("WhatsApp")).toHaveValue("+5491155559999");
    await waitFor(() => expect(campo("WhatsApp").closest("[data-foco-de-respaldo]")).toHaveFocus());
    expect(b.llamadas.find((l) => l.clave === EDITAR)?.credentials).toBe("include");
  });

  it("sin cambios lo dice y no manda nada", async () => {
    const b = await abrirFormulario();
    await guardar();
    expect(screen.getByRole("status")).toHaveTextContent("No cambiaste ningún dato.");
    expect(b.cuantas(EDITAR)).toBe(0);
  });

  it.each([
    ["Nombre", "", "Decinos tu nombre."],
    ["WhatsApp", "123", "Revisá el número de WhatsApp."],
    ["Email", "ana@", "Revisá el email."],
  ] as const)("%s inválido: lo marca en el campo, lo enfoca y no manda nada", async (etiqueta, valor, mensaje) => {
    const b = await abrirFormulario();
    await escribir(etiqueta, valor);
    await guardar();
    expect(campo(etiqueta)).toHaveAttribute("aria-invalid", "true");
    expect(campo(etiqueta)).toHaveAccessibleDescription(expect.stringContaining(mensaje));
    await waitFor(() => expect(campo(etiqueta)).toHaveFocus());
    expect(b.cuantas(EDITAR) + b.cuantas(PEDIR_EMAIL)).toBe(0);
  });

  it.each([
    ["nombre_invalido", 422, "Revisá tu nombre."],
    ["telefono_invalido", 422, "Revisá el número de WhatsApp."],
    ["sin_cambios", 422, "No se guardó. Probá de nuevo."],
    ["no_disponible", 404, "Este negocio dejó de estar disponible."],
    ["demasiados_intentos", 429, "Probaste muchas veces. Probá de nuevo en un rato."],
  ])("el rechazo %s se explica y conserva lo escrito", async (codigo, status, mensaje) => {
    await abrirFormulario({ [EDITAR]: [errorDePrueba(status, codigo)] });
    await escribir("Nombre", "Ana María");
    await guardar();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(campo("Nombre")).toHaveValue("Ana María");
  });

  it.each([
    ["sin conexión", CAIDA],
    ["500", () => errorDePrueba(500, "error_interno")],
  ] as const)("%s: si al releer quedó guardado, lo dice", async (_n, falla) => {
    let lecturas = 0;
    await abrirFormulario({ [VER]: () => (++lecturas === 1 ? datos() : ficha({ nombre: "Ana María" })), [EDITAR]: () => falla() });
    await escribir("Nombre", "Ana María");
    await guardar();
    expect(await screen.findByRole("status")).toHaveTextContent("Guardado");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("sin respuesta, si al releer no figura no afirma que no se guardó", async () => {
    await abrirFormulario({ [EDITAR]: CAIDA });
    await escribir("Nombre", "Ana María");
    await guardar();
    expect(await screen.findByRole("heading", { name: "No sabemos si tu cambio quedó guardado." })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Guardar" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos confirmar si se guardó. Fijate cómo quedaron tus datos y probá de nuevo.");
    expect(document.activeElement).not.toBe(document.body);
  });

  it("sin respuesta y sin poder releer, lo dice", async () => {
    let lecturas = 0;
    await abrirFormulario({ [VER]: () => (++lecturas === 1 ? datos() : CAIDA()), [EDITAR]: CAIDA });
    await escribir("Nombre", "Ana María");
    await guardar();
    await userEvent.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Seguimos sin conexión. Probá de nuevo en un rato.");
    expect(screen.getByRole("button", { name: "Ver cómo quedó" })).toBeEnabled();
  });

  it("con el código vencido pide verificar y, al volver, lo escrito sigue ahí sin mandarse solo", async () => {
    const b = await abrirFormulario({ [EDITAR]: [HACE_FALTA_CODIGO], [CODIGOS]: [CODIGO_ENVIADO], [REAUTENTICAR]: [REAUTENTICADA] });
    await escribir("Nombre", "Ana María");
    await guardar();
    expect(await screen.findByRole("alert")).toHaveTextContent("Pasaron más de 10 minutos desde que confirmaste tu código. Confirmalo de nuevo para guardar tus cambios.");
    await pedirYEscribirCodigo();
    await screen.findByRole("list", { name: "Canales de contacto" });
    expect(campo("Nombre")).toHaveValue("Ana María");
    expect(b.cuantas(EDITAR)).toBe(1);
  });

  it("con la sesión vencida vuelve al ingreso", async () => {
    await abrirFormulario({ [EDITAR]: [SIN_SESION] });
    await escribir("Nombre", "Ana María");
    await guardar();
    expect(await screen.findByRole("alert")).toHaveTextContent("Tu sesión venció. Ingresá de nuevo con tu email.");
  });
});

describe("cambiar el email", () => {
  const NUEVO = "nueva@ejemplo.com";
  const ENVIADO: RespuestaFalsa = { status: 202, cuerpo: { estado: "enviado", vigencia_minutos: 10 } };

  async function hastaElCodigo(rutas: Rutas = {}) {
    const b = await abrirFormulario({ [PEDIR_EMAIL]: [ENVIADO], ...rutas });
    await escribir("Email", NUEVO);
    await guardar();
    await screen.findByRole("heading", { level: 3, name: "Revisá tu email" });
    return b;
  }
  const codigo = () => screen.getByLabelText("Código de 6 números");

  it("pide un código al email nuevo y lo confirma solo al sexto número; mientras espera no se repite", async () => {
    const pedido = retenida();
    const confirmacion = retenida();
    const b = await abrirFormulario({ [PEDIR_EMAIL]: pedido.manejar, [CAMBIAR_EMAIL]: confirmacion.manejar });
    await escribir("Email", NUEVO);
    await guardar();
    await pedido.llego;
    expect(screen.getByRole("button", { name: "Guardando…" })).toBeDisabled();
    expect(document.activeElement).not.toBe(document.body);
    await pedido.soltar(ENVIADO);
    expect(await screen.findByText(/Mandamos 6 números a/)).toHaveTextContent(`Mandamos 6 números a ${NUEVO}. El código vale 10 minutos.`);
    await waitFor(() => expect(codigo()).toHaveFocus());
    await userEvent.type(codigo(), "123456");
    await confirmacion.llego;
    expect(screen.getByRole("button", { name: "Confirmando…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Pedir un código nuevo" })).toBeDisabled();
    expect(codigo()).toHaveAttribute("readonly");
    await userEvent.type(codigo(), "{Enter}");
    expect(document.activeElement).not.toBe(document.body);
    expect(b.cuantas(CAMBIAR_EMAIL)).toBe(1);
    // En ningún cambio de la pantalla el foco queda en la página, ni por un instante.
    let cayo = false;
    const vigia = new MutationObserver(() => (cayo ||= document.activeElement === document.body));
    vigia.observe(document.body, { childList: true, subtree: true });
    await confirmacion.soltar(ficha({ email: NUEVO }));
    expect(await screen.findByRole("status")).toHaveTextContent("Guardado");
    expect(campo("Email")).toHaveValue(NUEVO);
    expect(cuerpos(b, PEDIR_EMAIL)).toEqual([{ email: NUEVO, turnstile_token: null }]);
    expect(cuerpos(b, CAMBIAR_EMAIL)).toEqual([{ email: NUEVO, codigo: "123456" }]);
    vigia.disconnect();
    expect(cayo).toBe(false);
    // El código ya no está: el foco queda en el contenedor del formulario, cuando corre el efecto.
    await waitFor(() => expect(campo("Email").closest("[data-foco-de-respaldo]")).toHaveFocus());
  });

  it("junto con el nombre: guarda primero el nombre y avisa que quedó", async () => {
    const b = await abrirFormulario({ [EDITAR]: [ficha({ nombre: "Ana María" })], [PEDIR_EMAIL]: [ENVIADO] });
    await escribir("Nombre", "Ana María");
    await escribir("Email", NUEVO);
    await guardar();
    await screen.findByRole("heading", { level: 3, name: "Revisá tu email" });
    expect(screen.getByRole("status")).toHaveTextContent("Guardamos tu nombre y tu WhatsApp.");
    expect(cuerpos(b, EDITAR)).toEqual([{ nombre: "Ana María" }]);
  });

  it("Pedir un código nuevo vuelve al formulario con el email conservado", async () => {
    await hastaElCodigo();
    await userEvent.click(screen.getByRole("button", { name: "Pedir un código nuevo" }));
    expect(campo("Email")).toHaveValue(NUEVO);
    expect(document.activeElement).not.toBe(document.body);
  });

  it.each([
    ["demasiados_pedidos", 429, { "Retry-After": "90" }, "Pediste demasiados códigos. Probá de nuevo en 2 minutos."],
    ["email_sin_cambios", 422, {}, "Ese ya es tu email."],
    ["envio_no_disponible", 503, {}, "No pudimos mandar el código."],
    ["turnstile_invalido", 400, {}, "No pudimos verificar que sos una persona. Probá de nuevo."],
  ] as const)("al pedir el código, %s se explica en el formulario", async (error, status, cabeceras, mensaje) => {
    await abrirFormulario({ [PEDIR_EMAIL]: [errorDePrueba(status, error, cabeceras)] });
    await escribir("Email", NUEVO);
    await guardar();
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(campo("Email")).toHaveValue(NUEVO);
  });

  it.each([
    ["codigo_invalido", 401, "El código no es válido o venció. Revisalo o pedí uno nuevo."],
    ["demasiados_intentos", 429, "Probaste muchas veces. Probá de nuevo en un rato."],
  ])("al confirmar, %s se explica sin salir del paso ni de la sesión", async (error, status, mensaje) => {
    await hastaElCodigo({ [CAMBIAR_EMAIL]: [errorDePrueba(status, error)] });
    await userEvent.type(codigo(), "123456");
    expect(await screen.findByRole("alert")).toHaveTextContent(mensaje);
    expect(codigo()).toHaveValue("123456");
    await waitFor(() => expect(codigo()).toHaveFocus());
  });

  it("un email que no se puede usar vuelve al formulario y lo dice", async () => {
    await hastaElCodigo({ [CAMBIAR_EMAIL]: [errorDePrueba(409, "email_no_disponible")] });
    await userEvent.type(codigo(), "123456");
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos usar ese email. Escribile al negocio para cambiarlo.");
    expect(campo("Email")).toHaveValue(NUEVO);
  });

  it.each([
    ["ya cambió", () => ficha({ email: NUEVO }), "status", "Guardado"],
    ["sigue el anterior", () => datos(), "alert", "No pudimos confirmar si cambió tu email. Por ahora sigue el anterior."],
    ["la sesión ya no vale", () => SIN_SESION, "alert", "No pudimos confirmar si cambió tu email. Ingresá de nuevo para ver cómo quedó."],
    ["el código es viejo", () => HACE_FALTA_CODIGO, "alert", "No pudimos confirmar si cambió tu email. Confirmá tu código para ver cómo quedó."],
    ["no se puede releer", () => errorDePrueba(500, "error_interno"), "alert", "Seguimos sin conexión. Probá de nuevo en un rato."],
  ] as const)("sin respuesta al confirmar, si al releer %s lo dice así", async (_n, relectura, rol, mensaje) => {
    let lecturas = 0;
    const b = await hastaElCodigo({ [VER]: () => (++lecturas === 1 ? datos() : relectura()), [CAMBIAR_EMAIL]: CAIDA });
    await userEvent.type(codigo(), "123456");
    if (/sigue el anterior|Seguimos/.test(mensaje)) await userEvent.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    expect(await screen.findByRole(rol)).toHaveTextContent(mensaje);
    expect(b.cuantas(CAMBIAR_EMAIL)).toBe(1);
  });

  it("con Turnstile, el desafío aparece solo al cambiar el email y sin token no se puede guardar", async () => {
    let opciones: { callback: (t: string) => void } | null = null;
    const render = vi.fn((_c: HTMLElement, o: { callback: (t: string) => void }) => {
      opciones = o;
      return "w1";
    });
    vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "1x00000000000000000000AA");
    window.turnstile = { render, reset: vi.fn(), remove: vi.fn() };
    const b = await abrirFormulario({ [PEDIR_EMAIL]: [ENVIADO] });
    expect(render).not.toHaveBeenCalled();
    await escribir("Email", NUEVO);
    expect(screen.getByRole("button", { name: "Guardar" })).toBeDisabled();
    await waitFor(() => expect(opciones).not.toBeNull());
    act(() => opciones!.callback("token-9"));
    await waitFor(() => expect(screen.getByRole("button", { name: "Guardar" })).toBeEnabled());
    await guardar();
    await screen.findByRole("heading", { level: 3, name: "Revisá tu email" });
    expect(cuerpos(b, PEDIR_EMAIL)).toEqual([{ email: NUEVO, turnstile_token: "token-9" }]);
  });
});
