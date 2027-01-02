import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { solicitar } from "../api/cliente";
import { crearConClave } from "../api/idempotencia";
import { invitacionPendiente, recordarInvitacion } from "../auth/invitacionPendiente";
import { ProveedorReautenticacion } from "../auth/Reautenticacion";
import { ProveedorSesion, useSesion } from "../auth/SesionContext";
import { SIN_SESION, type RespuestaFalsa } from "../test/falsoBackend";
import { conAncho } from "../test/medios";

const NORTE = { id: "aaaaaaaa-0000-4000-8000-000000000001", nombre: "Peluquería Norte", is_owner: false };
const SUR = { id: "bbbbbbbb-0000-4000-8000-000000000002", nombre: "Estética Sur", is_owner: false };
const LOGIN_OK = { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } };
const SIN_NEGOCIO_ELEGIDO = {
  status: 409,
  cuerpo: { detail: { codigo: "negocio_no_elegido", mensaje: "Elegí con qué negocio querés trabajar" } },
};
const NO_DISPONIBLE = {
  status: 403,
  cuerpo: { detail: { codigo: "negocio_no_disponible", mensaje: "No tenés acceso a ese negocio" } },
};

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

interface Pedido {
  clave: string;
  negocio: string | null;
  claveIdempotencia: string | null;
}

interface Opciones {
  negocios?: (typeof NORTE)[];
  conSesion?: boolean;
  /** Respuestas que reemplazan a las de siempre, por "METODO /ruta". */
  rutas?: Record<string, (negocio: string | null) => RespuestaFalsa | Promise<RespuestaFalsa> | undefined>;
}

/** Un backend con estado: responde según el `X-Negocio-Id` de cada pedido. */
function backendDeVariosNegocios({ negocios = [NORTE, SUR], conSesion = true, rutas = {} }: Opciones = {}) {
  const pedidos: Pedido[] = [];
  let ingresado = conSesion;

  function responder(clave: string, negocio: string | null): RespuestaFalsa | Promise<RespuestaFalsa> {
    const propia = rutas[clave]?.(negocio);
    if (propia) {
      if (clave === "POST /auth/login" || clave === "POST /auth/invitacion/aceptar") ingresado = true;
      return propia;
    }
    if (clave === "POST /auth/login") {
      ingresado = true;
      return LOGIN_OK;
    }
    if (clave === "POST /auth/logout") return { status: 204 };
    if (!ingresado) return SIN_SESION;
    if (clave === "GET /auth/negocios") return { cuerpo: { negocios } };
    if (clave === "GET /auth/invitaciones") return { cuerpo: { invitaciones: [] } };
    const entrada = /^POST \/auth\/negocios\/(.+)\/entrar$/.exec(clave);
    if (entrada) return { cuerpo: { tenant_id: entrada[1], is_owner: false, permisos: [] } };
    const unico = negocios.length === 1 ? negocios[0]!.id : null;
    if (clave === "GET /auth/sesion")
      return {
        cuerpo: {
          user_id: "u-1",
          tenant_id: negocio ?? unico,
          is_owner: false,
          aal: "aal1",
          permisos: [],
          factor_mfa_id: null,
        },
      };
    if (clave === "GET /local/settings")
      return { cuerpo: { settings: {}, logo_url: null } };
    return { status: 404, cuerpo: { detail: "no existe" } };
  }

  vi.stubGlobal(
    "fetch",
    vi.fn(async (entrada: RequestInfo | URL, init?: RequestInit) => {
      const clave = `${init?.method ?? "GET"} ${new URL(String(entrada), "http://localhost").pathname}`;
      const cabeceras = new Headers(init?.headers);
      const negocio = cabeceras.get("X-Negocio-Id");
      pedidos.push({ clave, negocio, claveIdempotencia: cabeceras.get("Idempotency-Key") });
      const r = await responder(clave, negocio);
      const status = r.status ?? 200;
      return new Response(status === 204 ? null : JSON.stringify(r.cuerpo ?? {}), { status });
    }),
  );
  return { pedidos, de: (clave: string) => pedidos.filter((p) => p.clave === clave) };
}

/** Lo que la sesión tiene anotado del segundo factor, y los botones atrás y adelante del navegador. */
function Sonda() {
  const { pasoMfa, negocioTrasMfa } = useSesion();
  const navegar = useNavigate();
  return (
    <aside>
      <output data-testid="paso-mfa">{`${pasoMfa?.paso ?? "sin paso"} ${negocioTrasMfa ?? "sin negocio"}`}</output>
      <button onClick={() => void navegar(-1)}>Atrás</button>
      <button onClick={() => void navegar(1)}>Adelante</button>
      <button onClick={() => void navegar("/")}>Ir al inicio</button>
    </aside>
  );
}

function montar(ruta = "/", { sonda = false }: { sonda?: boolean } = {}) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        {sonda && <Sonda />}
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

/** El negocio que el encabezado dice que está activo. */
const enElEncabezado = (negocio: typeof NORTE) =>
  screen.getByRole("button", { name: `Cambiar de negocio. Ahora: ${negocio.nombre}` });

const elegir = async (usuario: ReturnType<typeof userEvent.setup>, nombre: string) =>
  usuario.click(await screen.findByRole("button", { name: nombre }));

describe("elegir negocio al ingresar", () => {
  it("con varios muestra 'Elegí un negocio' y recién al elegir manda X-Negocio-Id", async () => {
    const backend = backendDeVariosNegocios({ conSesion: false });
    const usuario = userEvent.setup();
    montar("/login");
    await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
    await usuario.type(screen.getByLabelText("Contraseña"), "secreta123");
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));

    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: NORTE.nombre })).toBeInTheDocument();
    expect(backend.de("GET /local/settings")).toHaveLength(0);
    await elegir(usuario, SUR.nombre);

    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
    expect(backend.de(`POST /auth/negocios/${SUR.id}/entrar`)).toHaveLength(1);
    // El panel pide los datos en un efecto, que corre después de pintar el encabezado.
    await waitFor(() => expect(backend.de("GET /local/settings").map((p) => p.negocio)).toEqual([SUR.id]));
    expect(window.sessionStorage.getItem("negocio-activo")).toBe(SUR.id);
    // Del negocio elegido, nada: solo la marca del aviso entre pestañas que dejó el ingreso.
    expect(Object.keys(window.localStorage)).toEqual(["marca-de-sesion"]);
  });

  it("con uno solo entra directo y no muestra ningún selector", async () => {
    backendDeVariosNegocios({ negocios: [NORTE] });
    montar("/");
    expect(await screen.findByRole("banner")).toHaveTextContent(NORTE.nombre);
    expect(screen.queryByRole("button", { name: /Cambiar de negocio/ })).not.toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(screen.queryByText(/Sesión iniciada como/)).not.toBeInTheDocument();
  });

  it("sin ninguno muestra que no tiene acceso y deja cerrar sesión", async () => {
    backendDeVariosNegocios({ negocios: [], rutas: { "GET /auth/sesion": () => NO_DISPONIBLE } });
    const usuario = userEvent.setup();
    montar("/");
    expect(await screen.findByRole("heading", { name: "Sin acceso" })).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    expect(await screen.findByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
  });

  it("al recargar la pestaña sigue en el mismo negocio, sin volver a preguntar", async () => {
    window.sessionStorage.setItem("negocio-activo", SUR.id);
    backendDeVariosNegocios();
    montar("/");
    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
  });

  it("si el negocio que recordaba la pestaña ya no sirve, lo olvida y vuelve a preguntar", async () => {
    window.sessionStorage.setItem("negocio-activo", SUR.id);
    backendDeVariosNegocios({
      rutas: { "GET /auth/sesion": (negocio) => (negocio === SUR.id ? NO_DISPONIBLE : undefined) },
    });
    montar("/");
    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("negocio-activo")).toBeNull();
  });
});

async function enNorte(opciones: Opciones = {}, ruta = "/", sonda = false) {
  window.sessionStorage.setItem("negocio-activo", NORTE.id);
  const backend = backendDeVariosNegocios(opciones);
  const usuario = userEvent.setup();
  montar(ruta, { sonda });
  await screen.findByRole("banner");
  return { backend, usuario };
}

describe("cambiar de negocio desde el encabezado", () => {
  it("la agenda no conserva el turno elegido del negocio anterior", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-06-10T12:00:00+00:00"));
    conAncho(1366);
    // Los dos negocios usan los mismos ids: si quedara el elegido, se vería el segundo turno del nuevo.
    const turnos = (negocio: string | null) => {
      const de = negocio === NORTE.id ? "Norte" : "Sur";
      const uno = (id: string, nombre: string, hora: string) => ({
        id,
        end_customer_id: id,
        professional_id: "p-1",
        service_id: "s-1",
        status: "confirmed",
        start_at: `2026-06-10T${hora}:00:00+00:00`,
        end_at: `2026-06-10T${hora}:30:00+00:00`,
        customer_name: `${nombre} de ${de}`,
        service_name: "Corte",
        professional_name: "Ana",
        starts_at_propuesto: null,
      });
      return { cuerpo: { turnos: [uno("t-1", "Primera", "13"), uno("t-2", "Segunda", "14")], limite: 200, offset: 0 } };
    };
    const acceso = { is_owner: false, permisos: ["view_bookings"] };
    const { usuario } = await enNorte(
      {
        rutas: {
          "GET /auth/sesion": (negocio) => ({
            cuerpo: { user_id: "u-1", tenant_id: negocio, aal: "aal1", factor_mfa_id: null, ...acceso },
          }),
          [`POST /auth/negocios/${SUR.id}/entrar`]: () => ({ cuerpo: { tenant_id: SUR.id, ...acceso } }),
          "GET /turnos": turnos,
          "GET /profesionales": () => ({ cuerpo: [{ id: "p-1", name: "Ana", is_active: true, tenant_user_id: null }] }),
          "GET /profesionales/p-1/servicios": () => ({ cuerpo: [] }),
          "GET /servicios": () => ({ cuerpo: [] }),
          "GET /clientes": () => ({ cuerpo: { clientes: [] } }),
          "GET /reglas-disponibilidad": () => ({ cuerpo: [] }),
          "GET /bloqueos-disponibilidad": () => ({ cuerpo: [] }),
          "GET /packs": () => ({ cuerpo: { packs: [] } }),
        },
      },
      "/turnos",
    );
    await usuario.click(await screen.findByRole("button", { name: /Segunda/ }));
    const panel = () => screen.getByRole("complementary", { name: "El talón que tocaste" });
    expect(within(panel()).getByRole("heading", { name: "Segunda de Norte" })).toBeInTheDocument();

    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);
    await waitFor(() => expect(screen.getByRole("button", { name: /Cambiar de negocio/ })).toHaveTextContent(SUR.nombre));
    await usuario.click(screen.getByRole("link", { name: "Agenda" }));

    expect(await screen.findByRole("button", { name: /Primera/ })).toBeInTheDocument();
    expect(within(panel()).getByText("Tocá un turno o un hueco para verlo.")).toBeInTheDocument();
    expect(screen.queryByText(/de Norte/)).not.toBeInTheDocument();
  });

  it("entra al otro, vuelve al inicio y no queda ningún dato del anterior en pantalla", async () => {
    const clientes = (negocio: string | null) => ({
      cuerpo: {
        clientes: negocio === NORTE.id ? [{ id: "c-1", name: "Clienta de Norte", phone: "1100000000" }] : [],
        total: negocio === NORTE.id ? 1 : 0,
      },
    });
    const { backend, usuario } = await enNorte({ rutas: { "GET /clientes": clientes } }, "/clientes");
    expect(await screen.findByText("Clienta de Norte")).toBeInTheDocument();
    await waitFor(() => expect(enElEncabezado(NORTE)).toBeInTheDocument());

    await usuario.click(screen.getByRole("button", { name: `Cambiar de negocio. Ahora: ${NORTE.nombre}` }));
    const lista = screen.getByRole("list", { name: "Tus negocios" });
    await usuario.click(within(lista).getByRole("button", { name: SUR.nombre }));

    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
    expect(screen.getByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(screen.queryByText("Clienta de Norte")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: `Cambiar de negocio. Ahora: ${NORTE.nombre}` }),
    ).not.toBeInTheDocument();
    expect(backend.de("POST /auth/logout")).toHaveLength(0);
    const despues = backend.pedidos.slice(backend.pedidos.findIndex((p) => p.clave.endsWith("/entrar")) + 1);
    expect(despues.length).toBeGreaterThan(0);
    expect(despues.every((p) => p.negocio === SUR.id)).toBe(true);
  });

  it("en Hoy, con una hoja recién cerrada, no queda nada del negocio anterior", async () => {
    const ve = (tenant: string | null) => ({ tenant_id: tenant, is_owner: false, permisos: ["view_bookings", "approve_bookings"] });
    const hoy = (negocio: string | null) => ({
      cuerpo: {
        dia: "2030-03-06",
        ahora: "2030-03-06T09:10:00-03:00",
        cerrado: false,
        titular: { linea1: negocio === NORTE.id ? "Titular de Norte." : "Titular de Sur.", linea2: "Vas bien." },
        onda: [],
        hueco: null,
        tareas:
          negocio === NORTE.id
            ? [{ tipo: "recuperar", cantidad: 1, destinatarios: [{ end_customer_id: "c-1", customer_name: "Clienta de Norte", dias_desde_ultima: 56, intervalo_dias: 35, enviado: false }] }]
            : [],
      },
    });
    const { usuario } = await enNorte({
      rutas: {
        "GET /auth/sesion": (negocio) => ({ cuerpo: { user_id: "u-1", aal: "aal1", factor_mfa_id: null, ...ve(negocio) } }),
        [`POST /auth/negocios/${NORTE.id}/entrar`]: () => ({ cuerpo: ve(NORTE.id) }),
        [`POST /auth/negocios/${SUR.id}/entrar`]: () => ({ cuerpo: ve(SUR.id) }),
        "GET /hoy": hoy,
      },
    });
    expect(await screen.findByRole("heading", { name: "Titular de Norte. Vas bien." })).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Escribirle" }));
    expect(screen.getByRole("dialog", { name: "Escribirle" })).toHaveTextContent("Clienta de Norte");
    await usuario.keyboard("{Escape}");

    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);

    expect(await screen.findByRole("heading", { name: "Titular de Sur. Vas bien." })).toBeInTheDocument();
    expect(screen.queryByText(/Norte\.|Clienta de Norte|Julia|Clienta/)).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("con notas sin guardar pregunta, y lo del negocio anterior no queda en pantalla ni se guarda en el nuevo", async () => {
    conAncho(1366);
    const fila = {
      id: "c-1",
      name: "Clienta de Norte",
      phone: "+5491155500101",
      email: null,
      sin_cliente_identificable: false,
      canales: [],
      ultima_visita: null,
      proximo_turno: null,
      para_recuperar: false,
    };
    const ficha = { ...fila, visitas: 0, intervalo_dias: null, extra_data: {}, notas: "Nota de Norte" };
    let soltar: () => void = () => undefined;
    let lecturas = 0;
    const retenida = new Promise<RespuestaFalsa>((ok) => (soltar = () => ok({ cuerpo: ficha })));
    const puede = { is_owner: false, permisos: ["view_bookings", "manage_customers"] };
    const { backend, usuario } = await enNorte(
      {
        rutas: {
          "GET /auth/sesion": (negocio) => ({
            cuerpo: { user_id: "u-1", tenant_id: negocio, aal: "aal1", factor_mfa_id: null, ...puede },
          }),
          [`POST /auth/negocios/${SUR.id}/entrar`]: () => ({ cuerpo: { tenant_id: SUR.id, ...puede } }),
          "GET /clientes": (negocio) => ({ cuerpo: { clientes: negocio === NORTE.id ? [fila] : [], limite: 50, offset: 0 } }),
          // La primera lectura abre la ficha; la segunda es la de antes de guardar, y queda retenida.
          "GET /clientes/c-1": () => (++lecturas === 1 ? { cuerpo: ficha } : retenida),
          "PATCH /clientes/c-1": () => ({ cuerpo: {} }),
          "GET /packs": () => ({ cuerpo: { packs: [] } }),
          "GET /servicios": () => ({ cuerpo: [] }),
        },
      },
      "/clientes",
    );
    await usuario.click(await screen.findByRole("button", { name: /Clienta de Norte/ }));
    await usuario.type(await screen.findByRole("textbox", { name: "Notas internas" }), " y algo más");

    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);
    expect(await screen.findByText("Tenés cambios sin guardar.")).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Salir igual" }));
    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
    await act(async () => soltar());

    expect(backend.de("PATCH /clientes/c-1")).toHaveLength(0);
    expect(backend.de("GET /clientes/c-1").every((p) => p.negocio === NORTE.id)).toBe(true);
    expect(screen.queryByText(/de Norte/)).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Notas internas" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Notas de|Nota de/)).not.toBeInTheDocument();
  });

  it("el negocio nuevo no aparece nunca con la pantalla en la que estaba el anterior", async () => {
    const { backend, usuario } = await enNorte({ rutas: { "GET /clientes": () => ({ cuerpo: { clientes: [] } }) } }, "/clientes");
    await waitFor(() => expect(backend.de("GET /clientes")).toHaveLength(1));

    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);
    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();

    // Si en algún render intermedio se viera Clientes ya con el negocio nuevo, habría pedido sus clientes.
    expect(backend.de("GET /clientes").map((p) => p.negocio)).toEqual([NORTE.id]);
  });

  it("la lista se cierra con Escape y devuelve el foco al botón, sin cambiar de negocio", async () => {
    const { backend, usuario } = await enNorte();
    const boton = screen.getByRole("button", { name: /Cambiar de negocio/ });
    await usuario.click(boton);
    await usuario.tab();
    await usuario.keyboard("{Escape}");
    expect(boton).toHaveAttribute("aria-expanded", "false");
    expect(boton).toHaveFocus();
    expect(backend.pedidos.some((p) => p.clave.endsWith("/entrar"))).toBe(false);
  });

  it("si al entrar falta el segundo factor, lo pide y retoma la entrada", async () => {
    let verificado = false;
    const { backend, usuario } = await enNorte({
      rutas: {
        [`POST /auth/negocios/${SUR.id}/entrar`]: () =>
          verificado
            ? undefined
            : { status: 403, cuerpo: { detail: { codigo: "mfa_requerida", mensaje: "Falta el segundo factor" } } },
        "POST /auth/mfa/enrolar": () => ({ cuerpo: { factor_id: "factor-uno", qr_code: "data:,", secret: "ABC", uri: "x" } }),
        "POST /auth/mfa/verificar": () => {
          verificado = true;
          return LOGIN_OK;
        },
      },
    });
    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);

    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    // Sigue deshabilitado hasta que llega el factor: un clic antes se pierde.
    await waitFor(() => expect(screen.getByRole("button", { name: "Activar" })).toBeEnabled());
    await usuario.click(screen.getByRole("button", { name: "Activar" }));

    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
    expect(backend.de(`POST /auth/negocios/${SUR.id}/entrar`)).toHaveLength(2);
  });

  const FALTA_MFA = { status: 403, cuerpo: { detail: { codigo: "mfa_requerida", mensaje: "Falta el segundo factor" } } };

  /** Entra a Sur pidiendo el código de una cuenta que ya tiene factor; `despues` es lo que responde el segundo intento. */
  async function entrarASurConCodigo(despues?: RespuestaFalsa) {
    let verificado = false;
    const armado = await enNorte({
      rutas: {
        "GET /auth/sesion": (negocio) => ({
          cuerpo: { user_id: "u-1", tenant_id: negocio, is_owner: false, aal: "aal1", permisos: [], factor_mfa_id: "factor-uno" },
        }),
        [`POST /auth/negocios/${SUR.id}/entrar`]: () => (verificado ? despues : FALTA_MFA),
        "POST /auth/mfa/verificar": () => {
          verificado = true;
          return LOGIN_OK;
        },
      },
    });
    await armado.usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(armado.usuario, SUR.nombre);
    await armado.usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await armado.usuario.click(screen.getByRole("button", { name: "Verificar" }));
    return armado;
  }

  it("con un factor ya dado de alta, pide el código en /mfa/verificar y retoma la entrada", async () => {
    const { backend } = await entrarASurConCodigo();
    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
    expect(backend.de(`POST /auth/negocios/${SUR.id}/entrar`)).toHaveLength(2);
    expect(backend.de("POST /auth/mfa/enrolar")).toHaveLength(0);
  });

  it("si la entrada falla después del código, vuelve al selector y dice por qué", async () => {
    await entrarASurConCodigo(NO_DISPONIBLE);
    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("No pudimos entrar a ese negocio. No tenés acceso a ese negocio");
  });

  it("un 409 negocio_no_elegido en un pedido lleva al selector", async () => {
    await enNorte({ rutas: { "GET /clientes": () => SIN_NEGOCIO_ELEGIDO, "GET /auth/sesion": sesionSinElegir() } }, "/clientes");
    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
  });

  it("un 403 de negocio inaccesible vuelve a pedir la lista y pide elegir de nuevo", async () => {
    const { backend } = await enNorte({ rutas: { "GET /clientes": () => NO_DISPONIBLE } }, "/clientes");
    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(backend.de("GET /auth/negocios").length).toBeGreaterThan(1);
  });
});

/** La primera carga responde con el negocio de la pestaña; después, sin ninguno elegido. */
function sesionSinElegir() {
  return (negocio: string | null): RespuestaFalsa => ({
    cuerpo: { user_id: "u-1", tenant_id: negocio, is_owner: false, aal: "aal1", permisos: [] },
  });
}

describe("dos pestañas", () => {
  /** Una pestaña es otra copia de los módulos con su propio `sessionStorage`; las cookies son las mismas. */
  async function pestana() {
    const datos = new Map<string, string>();
    const almacen = {
      getItem: (k: string) => datos.get(k) ?? null,
      setItem: (k: string, v: string) => void datos.set(k, v),
      removeItem: (k: string) => void datos.delete(k),
    };
    vi.resetModules();
    const negocio = await import("../api/negocioActivo");
    const cliente = await import("../api/cliente");
    const usar = () => Object.defineProperty(window, "sessionStorage", { configurable: true, value: almacen });
    return {
      fijar: (id: string) => (usar(), negocio.fijarNegocio(id)),
      pedir: (ruta: string) => (usar(), cliente.solicitar(ruta)),
    };
  }

  it("cada una manda su propio negocio aunque la otra cambie", async () => {
    const original = Object.getOwnPropertyDescriptor(window, "sessionStorage");
    const backend = backendDeVariosNegocios({ rutas: { "GET /x": () => ({ cuerpo: {} }) } });
    try {
      const primera = await pestana();
      const segunda = await pestana();
      primera.fijar(NORTE.id);
      segunda.fijar(NORTE.id);
      segunda.fijar(SUR.id);
      await primera.pedir("/x");
      await segunda.pedir("/x");
      await primera.pedir("/x");
      expect(backend.de("GET /x").map((p) => p.negocio)).toEqual([NORTE.id, SUR.id, NORTE.id]);
    } finally {
      if (original) Object.defineProperty(window, "sessionStorage", original);
      else delete (window as { sessionStorage?: unknown }).sessionStorage;
    }
  });

  it("sin negocio elegido no manda la cabecera", async () => {
    const backend = backendDeVariosNegocios({ rutas: { "GET /x": () => ({ cuerpo: {} }) } });
    await solicitar("/x");
    expect(backend.de("GET /x")[0]?.negocio).toBeNull();
  });
});

describe("confirmar el cambio de email con varios negocios", () => {
  const CONFIRMAR = "POST /cuenta/email/confirmar";

  afterEach(() => {
    window.history.replaceState(null, "", "/");
  });

  function abrirEnlace(rutas: Opciones["rutas"] = {}) {
    window.history.replaceState(null, "", "/cuenta/confirmar-email#token=token-del-email");
    const backend = backendDeVariosNegocios({
      rutas: { [CONFIRMAR]: () => ({ cuerpo: { otras_sesiones_cerradas: true } }), ...rutas },
    });
    const usuario = userEvent.setup();
    montar("/cuenta/confirmar-email");
    return { backend, usuario };
  }

  it("elige el negocio en la misma pantalla y confirma sin perder el enlace", async () => {
    const { backend, usuario } = abrirEnlace();
    await elegir(usuario, SUR.nombre);
    await usuario.click(await screen.findByRole("button", { name: "Confirmar cambio de email" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Listo, cambiaste tu email.");
    expect(backend.de(CONFIRMAR).map((p) => p.negocio)).toEqual([SUR.id]);
    expect(window.localStorage.length).toBe(0);
  });

  it("si ese negocio pide el segundo factor, explica cómo seguir y el enlace sirve para elegir otro", async () => {
    const { usuario } = abrirEnlace({
      [`POST /auth/negocios/${SUR.id}/entrar`]: () => ({
        status: 403,
        cuerpo: { detail: { codigo: "mfa_requerida", mensaje: "Falta el segundo factor" } },
      }),
    });
    await elegir(usuario, SUR.nombre);

    expect(await screen.findByRole("alert")).toHaveTextContent("volvé a abrir el enlace del email");
    expect(screen.getByRole("link", { name: "Ir a la verificación en dos pasos" })).toHaveAttribute("href", "/mfa/enrolar");
    await elegir(usuario, NORTE.nombre);
    expect(await screen.findByRole("button", { name: "Confirmar cambio de email" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("segundo factor a medias", () => {
  const FALTA_MFA = { status: 403, cuerpo: { detail: { codigo: "mfa_requerida", mensaje: "Falta el segundo factor" } } };
  const RUTAS: Opciones["rutas"] = {
    [`POST /auth/negocios/${SUR.id}/entrar`]: () => FALTA_MFA,
    "POST /auth/mfa/enrolar": () => ({ cuerpo: { factor_id: "factor-uno", qr_code: "data:,", secret: "ABC", uri: "x" } }),
  };
  const paso = () => screen.getByTestId("paso-mfa").textContent;
  const PENDIENTE = `enrolar ${SUR.id}`;
  const LIMPIO = "sin paso sin negocio";

  async function elegirSurDesdeElPanel(rutas: Opciones["rutas"] = {}) {
    const armado = await enNorte({ rutas: { ...RUTAS, ...rutas } }, "/", true);
    await armado.usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(armado.usuario, SUR.nombre);
    await screen.findByRole("heading", { name: "Configurá la verificación en dos pasos" });
    expect(paso()).toBe(PENDIENTE);
    return armado;
  }

  it("volver atrás lo abandona y, si después vence la sesión, se llega al login", async () => {
    let vencida = false;
    const vence = () => (vencida ? SIN_SESION : undefined);
    const { usuario } = await elegirSurDesdeElPanel({
      "GET /clientes": vence,
      "POST /auth/refrescar": () => SIN_SESION,
    });
    await usuario.click(screen.getByRole("button", { name: "Atrás" }));
    await waitFor(() => expect(paso()).toBe(LIMPIO));
    await usuario.click(screen.getByRole("button", { name: "Adelante" }));
    expect(screen.queryByRole("heading", { name: "Configurá la verificación en dos pasos" })).not.toBeInTheDocument();

    await usuario.click(screen.getByRole("button", { name: "Ir al inicio" }));
    await screen.findByRole("region", { name: "Hoy" });
    vencida = true;
    await act(() => solicitar("/clientes").catch(() => undefined));
    expect(await screen.findByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
  });

  it("desde el alta del segundo factor hay una salida al panel que lo abandona", async () => {
    const { usuario } = await elegirSurDesdeElPanel();
    await usuario.click(screen.getByRole("link", { name: "Volver al panel" }));
    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(paso()).toBe(LIMPIO);
    expect(enElEncabezado(NORTE)).toBeInTheDocument();
  });

  it("la pantalla del código también tiene salida al panel", async () => {
    const { usuario } = await enNorte(
      {
        rutas: {
          ...RUTAS,
          "GET /auth/sesion": (negocio) => ({
            cuerpo: { user_id: "u-1", tenant_id: negocio, is_owner: false, aal: "aal1", permisos: [], factor_mfa_id: "factor-uno" },
          }),
        },
      },
      "/",
      true,
    );
    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);
    await screen.findByRole("heading", { name: "Verificación en dos pasos" });
    await usuario.click(screen.getByRole("link", { name: "Volver al panel" }));
    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(paso()).toBe(LIMPIO);
  });

  it("si todavía no había negocio elegido, la salida vuelve al selector", async () => {
    backendDeVariosNegocios({ rutas: RUTAS });
    const usuario = userEvent.setup();
    montar("/elegir-negocio", { sonda: true });
    await elegir(usuario, SUR.nombre);
    await usuario.click(await screen.findByRole("link", { name: "Volver a elegir negocio" }));
    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(paso()).toBe(LIMPIO);
  });

  /** En el enlace de cambio de email se puede elegir un negocio que pide MFA sin ir a la pantalla del código. */
  async function pendienteSinPasarPorLaPantalla(rutas: Opciones["rutas"]) {
    window.history.replaceState(null, "", "/cuenta/confirmar-email#token=token-del-email");
    backendDeVariosNegocios({ rutas: { ...RUTAS, ...rutas } });
    const usuario = userEvent.setup();
    montar("/cuenta/confirmar-email", { sonda: true });
    await elegir(usuario, SUR.nombre);
    await screen.findByRole("alert");
    expect(paso()).toBe(PENDIENTE);
    return usuario;
  }

  it("entrar con éxito a un negocio lo da por abandonado", async () => {
    const usuario = await pendienteSinPasarPorLaPantalla({});
    await elegir(usuario, NORTE.nombre);
    await screen.findByRole("button", { name: "Confirmar cambio de email" });
    expect(paso()).toBe(LIMPIO);
    window.history.replaceState(null, "", "/");
  });

  it("al perderse la sesión se limpia y una ruta privada lleva al login", async () => {
    const usuario = await pendienteSinPasarPorLaPantalla({
      [`POST /auth/negocios/${NORTE.id}/entrar`]: () => SIN_SESION,
      "POST /auth/refrescar": () => SIN_SESION,
    });
    await elegir(usuario, NORTE.nombre);
    await waitFor(() => expect(paso()).toBe(LIMPIO));
    await usuario.click(screen.getByRole("button", { name: "Ir al inicio" }));
    expect(await screen.findByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
    window.history.replaceState(null, "", "/");
  });
});

describe("lo que un ingreso, un cambio o una salida olvidan", () => {
  afterEach(() => {
    window.history.replaceState(null, "", "/");
  });

  it("un ingreso nuevo olvida el negocio que recordaba la pestaña y vuelve a preguntar", async () => {
    window.sessionStorage.setItem("negocio-activo", SUR.id);
    backendDeVariosNegocios({ conSesion: false });
    const usuario = userEvent.setup();
    montar("/login");
    await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
    await usuario.type(screen.getByLabelText("Contraseña"), "secreta123");
    await usuario.click(screen.getByRole("button", { name: "Ingresar" }));

    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("negocio-activo")).toBeNull();
  });

  it("aceptar la invitación del email también vuelve a preguntar", async () => {
    window.sessionStorage.setItem("negocio-activo", SUR.id);
    backendDeVariosNegocios({ conSesion: false, rutas: { "POST /auth/invitacion/aceptar": () => LOGIN_OK } });
    const usuario = userEvent.setup();
    montar("/invitacion?token_hash=token-de-invitacion");
    await usuario.type(await screen.findByLabelText("Contraseña nueva"), "una frase bien larga 42");
    await usuario.type(screen.getByLabelText("Repetí la contraseña"), "una frase bien larga 42");
    await usuario.click(screen.getByRole("button", { name: "Crear mi cuenta" }));

    expect(await screen.findByRole("heading", { name: "Elegí un negocio" })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("negocio-activo")).toBeNull();
  });

  it("cambiar de negocio vacía las claves de idempotencia pendientes", async () => {
    const { backend, usuario } = await enNorte({ rutas: { "POST /clientes": () => ({ status: 500 }) } });
    const alta = () => crearConClave("/clientes", { name: "Ana" }).catch(() => undefined);
    await alta();
    await alta();

    await usuario.click(screen.getByRole("button", { name: /Cambiar de negocio/ }));
    await elegir(usuario, SUR.nombre);
    await waitFor(() => expect(enElEncabezado(SUR)).toBeInTheDocument());
    await alta();

    const [primera, reintento, enSur] = backend.de("POST /clientes").map((p) => p.claveIdempotencia);
    expect(reintento).toBe(primera);
    expect(enSur).toBeTruthy();
    expect(enSur).not.toBe(primera);
  });

  it("cerrar sesión olvida la invitación pendiente", async () => {
    recordarInvitacion("cccccccc-0000-4000-8000-000000000003");
    backendDeVariosNegocios({ negocios: [], rutas: { "GET /auth/sesion": () => NO_DISPONIBLE } });
    const usuario = userEvent.setup();
    montar("/");
    await usuario.click(await screen.findByRole("button", { name: "Cerrar sesión" }));
    await screen.findByRole("heading", { name: "Iniciar sesión" });
    expect(invitacionPendiente()).toBeNull();
  });
});
