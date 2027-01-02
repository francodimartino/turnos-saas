import { act, screen, waitFor, within } from "@testing-library/react";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cerrarSesion, login, obtenerSesion } from "../../api/auth";
import { solicitar } from "../../api/cliente";
import { App } from "../../App";
import { atarInvitacionASesion, invitacionPendiente, recordarInvitacion } from "../../auth/invitacionPendiente";
import { ProveedorReautenticacion } from "../../auth/Reautenticacion";
import { ProveedorSesion } from "../../auth/SesionContext";
import { instalarBackend, retenida, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { mirarComoQuedo } from "../../test/sinSaber";

const ID = "cccccccc-0000-4000-8000-000000000003";
const NEGOCIO = { id: "aaaaaaaa-0000-4000-8000-000000000001", nombre: "Peluquería Norte", is_owner: false };
const ACEPTAR = `POST /auth/invitaciones/${ID}/aceptar`;
const LOGIN_OK = { cuerpo: { siguiente_paso: "listo", expira_en: 3600 } };
const SIN_ENTRAR = {
  status: 404,
  cuerpo: { detail: { codigo: "invitacion_no_encontrada", mensaje: "Esa invitación no está disponible." } },
};

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Una cuenta sin ningún negocio: `/auth/sesion` la rechaza hasta que acepta y renueva el token. */
function cuentaSinNegocios({ conSesion = false, extra = {} as Record<string, ManejadorFalso> } = {}) {
  let ingresada = conSesion;
  let aceptada = false;
  let renovada = false;
  const orden: string[] = [];
  const sesion = (): RespuestaFalsa =>
    ingresada && renovada
      ? { cuerpo: { user_id: "u-1", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] } }
      : SIN_SESION;
  const backend = instalarBackend({
    "GET /auth/sesion": sesion,
    "GET /auth/cuenta": () => (ingresada ? { cuerpo: { user_id: "u-1" } } : SIN_SESION),
    "GET /auth/negocios": () => ({ cuerpo: { negocios: renovada ? [NEGOCIO] : [] } }),
    "POST /auth/login": () => {
      ingresada = true;
      return LOGIN_OK;
    },
    "POST /auth/logout": () => ((ingresada = false), { status: 204 }),
    [ACEPTAR]: () => {
      if (!ingresada) return SIN_SESION;
      aceptada = true;
      orden.push("aceptar");
      return { cuerpo: { tenant_id: NEGOCIO.id } };
    },
    "POST /auth/refrescar": () => {
      if (!ingresada) return SIN_SESION;
      if (aceptada) {
        renovada = true;
        orden.push("refrescar");
      }
      return { cuerpo: { expira_en: 3600 } };
    },
    [`POST /auth/negocios/${NEGOCIO.id}/entrar`]: () => {
      orden.push("entrar");
      return { cuerpo: { tenant_id: NEGOCIO.id, is_owner: false, permisos: [] } };
    },
    ...extra,
  });
  return { ...backend, orden };
}

function montar(ruta = `/invitaciones/${ID}`) {
  return render(
    <MemoryRouter initialEntries={[ruta]}>
      <ProveedorSesion>
        <ProveedorReautenticacion>
          <App />
        </ProveedorReautenticacion>
      </ProveedorSesion>
    </MemoryRouter>,
  );
}

const botonAceptar = () => screen.findByRole("button", { name: "Aceptar invitación" });

/** Se puede volver a tocar: ni deshabilitado ni aceptando (que lo marca con `aria-disabled` y conserva el foco). */
function esperarLibre(boton: HTMLElement) {
  expect(boton).toBeEnabled();
  expect(boton).toHaveAttribute("aria-disabled", "false");
}

async function ingresar(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
  await usuario.type(screen.getByLabelText("Contraseña"), "secreta123");
  await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
}

async function aceptarCuandoSePuede(usuario: ReturnType<typeof userEvent.setup>) {
  const boton = await botonAceptar();
  await waitFor(() => esperarLibre(boton));
  await usuario.click(boton);
}

describe("aceptar la invitación a un negocio", () => {
  it("con sesión y sin negocios: acepta, renueva el token y entra, en ese orden", async () => {
    const backend = cuentaSinNegocios({ conSesion: true });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);

    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(backend.orden).toEqual(["aceptar", "refrescar", "entrar"]);
    expect(invitacionPendiente()).toBeNull();
  });

  it("si la sesión venció al aceptar, la invitación queda anotada para retomarla al ingresar", async () => {
    let vencida = false;
    const sesion = { user_id: "u-1", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] };
    instalarBackend({
      "GET /auth/sesion": () => (vencida ? SIN_SESION : { cuerpo: sesion }),
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
      "POST /auth/refrescar": () => SIN_SESION,
      [ACEPTAR]: () => ((vencida = true), SIN_SESION),
    });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);

    expect(await screen.findByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
    expect(invitacionPendiente()).toBe(ID);
  });

  it("sin sesión: ingresa mandando tenant_user_id y la invitación se acepta sola", async () => {
    const backend = cuentaSinNegocios();
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);

    expect(await screen.findByText("Ingresá para aceptar la invitación.")).toBeInTheDocument();
    await ingresar(usuario);

    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    const login = backend.llamadas.find((l) => l.clave === "POST /auth/login");
    expect(login?.cuerpo).toMatchObject({ tenant_user_id: ID });
    expect(backend.orden).toEqual(["aceptar", "refrescar", "entrar"]);
  });

  it("conserva el id durante el segundo factor", async () => {
    const backend = cuentaSinNegocios({
      extra: {
        "POST /auth/mfa/verificar": () => LOGIN_OK,
      },
    });
    const usuario = userEvent.setup();
    recordarInvitacion(ID);
    // El login pide el código antes de dejar aceptar.
    const original = globalThis.fetch;
    vi.stubGlobal("fetch", async (entrada: RequestInfo | URL, init?: RequestInit) => {
      const respuesta = await original(entrada, init);
      if (!String(entrada).endsWith("/auth/login")) return respuesta;
      return new Response(JSON.stringify({ siguiente_paso: "verificar_mfa", factor_id: "factor-uno", expira_en: 3600 }));
    });
    montar("/login");
    await ingresar(usuario);
    await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
    await usuario.click(screen.getByRole("button", { name: "Verificar" }));

    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(backend.orden).toEqual(["aceptar", "refrescar", "entrar"]);
  });

  it("el id sobrevive a otra pestaña (recuperación de contraseña) y caduca solo", async () => {
    recordarInvitacion(ID);
    cuentaSinNegocios();
    montar("/login");
    expect(await screen.findByText("Ingresá para aceptar la invitación.")).toBeInTheDocument();

    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 3 * 60 * 60 * 1000);
    expect(invitacionPendiente()).toBeNull();
    expect(window.localStorage.length).toBe(0);
  });

  it("ajena o inexistente: lo dice, olvida el id y ofrece ingresar con otra cuenta", async () => {
    cuentaSinNegocios({ conSesion: true, extra: { [ACEPTAR]: () => SIN_ENTRAR } });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);

    expect(await screen.findByRole("alert")).toHaveTextContent("no está disponible para tu cuenta");
    expect(invitacionPendiente()).toBeNull();
    await usuario.click(screen.getByRole("button", { name: "Ingresar con otra cuenta" }));
    expect(await screen.findByRole("heading", { name: "Iniciar sesión" })).toBeInTheDocument();
    expect(invitacionPendiente()).toBe(ID);
  });

  it.each(["listo", "verificar_mfa"])(
    "si ingresó otra cuenta con negocios (login: %s), 'Ir al panel' entra sin volver al login",
    async (paso) => {
      let ingresada = false;
      const sesion = { user_id: "u-2", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] };
      instalarBackend({
        "GET /auth/sesion": () => (ingresada ? { cuerpo: sesion } : SIN_SESION),
        "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
        "POST /auth/refrescar": () => SIN_SESION,
        "POST /auth/login": () => {
          ingresada = paso === "listo";
          return { cuerpo: { siguiente_paso: paso, factor_id: "factor-uno", expira_en: 3600 } };
        },
        "POST /auth/mfa/verificar": () => ((ingresada = true), LOGIN_OK),
        [ACEPTAR]: () => SIN_ENTRAR,
      });
      const usuario = userEvent.setup();
      recordarInvitacion(ID);
      montar("/login");
      await ingresar(usuario);
      if (paso === "verificar_mfa") {
        await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
        await usuario.click(screen.getByRole("button", { name: "Verificar" }));
      }

      await usuario.click(await screen.findByRole("link", { name: "Ir al panel" }));
      expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    },
  );

  it("un enlace con un id mal formado no llama a nadie", async () => {
    const backend = cuentaSinNegocios();
    montar("/invitaciones/cualquier-cosa");
    expect(await screen.findByRole("alert")).toHaveTextContent("no está disponible");
    expect(screen.queryByRole("button", { name: "Aceptar invitación" })).not.toBeInTheDocument();
    expect(backend.llamadas.some((l) => l.clave.includes("/invitaciones/"))).toBe(false);
  });
});

describe("la sesión cambia con la invitación a medio aceptar", () => {
  const ENTRAR = `POST /auth/negocios/${NEGOCIO.id}/entrar`;

  it("con la aceptación en el aire: no renueva, no entra ni la anota para nadie", async () => {
    const lenta = retenida();
    const backend = cuentaSinNegocios({ conSesion: true, extra: { [ACEPTAR]: lenta.manejador } });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    const antes = backend.cuantas("POST /auth/refrescar");
    await act(async () => {
      await login("b@n.com", "clave");
    });
    await lenta.responder({ cuerpo: { tenant_id: NEGOCIO.id } });

    esperarLibre(await screen.findByRole("button", { name: "Aceptar invitación" }));
    expect(backend.cuantas("POST /auth/refrescar")).toBe(antes);
    expect(backend.cuantas(ENTRAR)).toBe(0);
    expect(invitacionPendiente()).toBeNull();
  });

  it("saliendo con el refresco en el aire: no entra al negocio", async () => {
    const refresco = retenida();
    let aceptada = false;
    const extra: Record<string, ManejadorFalso> = {
      "POST /auth/refrescar": () => (aceptada ? refresco.manejador() : SIN_SESION),
      [ACEPTAR]: () => ((aceptada = true), { cuerpo: { tenant_id: NEGOCIO.id } }),
    };
    const backend = cuentaSinNegocios({ conSesion: true, extra });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await waitFor(() => expect(backend.cuantas("POST /auth/refrescar")).toBeGreaterThan(0));
    const salida = cerrarSesion();
    await refresco.responder({ cuerpo: { expira_en: 3600 } });
    await act(() => salida);

    expect(backend.cuantas(ENTRAR)).toBe(0);
    // El botón queda libre y, al volver a tocarlo, se acepta de nuevo: no se guarda la de antes.
    const boton = screen.getByRole("button", { name: "Aceptar invitación" });
    esperarLibre(boton);
    const antes = backend.cuantas(ACEPTAR);
    await userEvent.setup().click(boton);
    await waitFor(() => expect(backend.cuantas(ACEPTAR)).toBe(antes + 1));
  });

  /** Con la sesión de `u-1` leída; `quien` dice de quién son las cookies de ahí en más. */
  function aceptarCon401({ despues, refresco }: { despues: string; refresco: RespuestaFalsa }) {
    let quien = "u-1";
    return cuentaSinNegocios({
      conSesion: true,
      extra: {
        "GET /auth/sesion": () => ({
          cuerpo: { user_id: quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
        }),
        "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
        [ACEPTAR]: () => ((quien = despues), SIN_SESION),
        "POST /auth/refrescar": () => refresco,
      },
    });
  }

  it("el 401 de aceptar renueva y la sesión es de otra persona: no la anota ni va al ingreso", async () => {
    const backend = aceptarCon401({ despues: "u-2", refresco: { cuerpo: { expira_en: 3600 } } });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await waitFor(() => expect(backend.cuantas("POST /auth/refrescar")).toBe(1));

    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(backend.cuantas(ACEPTAR)).toBe(1);
    expect(invitacionPendiente()).toBeNull();
  });

  it("el 401 de aceptar llega después de que ingresó otra persona: no la anota ni va al ingreso", async () => {
    const lenta = retenida();
    cuentaSinNegocios({ conSesion: true, extra: { [ACEPTAR]: lenta.manejador } });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await act(async () => {
      await login("b@n.com", "clave");
    });
    await lenta.responder(SIN_SESION);

    esperarLibre(await screen.findByRole("button", { name: "Aceptar invitación" }));
    expect(invitacionPendiente()).toBeNull();
  });

  it("con la sesión leída y vencida de verdad: la anota y va al ingreso", async () => {
    aceptarCon401({ despues: "u-1", refresco: SIN_SESION });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());

    await waitFor(() => expect(invitacionPendiente()).toBe(ID));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Aceptar invitación" })).not.toBeInTheDocument());
  });
});

describe("aceptar sin saber si quedó", () => {
  /** El pedido llega (o no) al servidor y la respuesta se pierde; la lista de negocios dice lo que pasó. */
  function sinRespuesta(llego: boolean) {
    let aceptada = false;
    return cuentaSinNegocios({
      conSesion: true,
      extra: {
        [ACEPTAR]: () => {
          aceptada = llego;
          return { status: 500 };
        },
        "GET /auth/negocios": () => ({ cuerpo: { negocios: aceptada ? [NEGOCIO] : [] } }),
        "GET /auth/sesion": () =>
          aceptada ? { cuerpo: { user_id: "u-1", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] } } : SIN_SESION,
      },
    });
  }

  it("si quedó aceptada, ver cómo quedó sigue el camino normal sin aceptar de nuevo", async () => {
    const backend = sinRespuesta(true);
    // Con la sesión sin negocios todavía: la lista de antes es la vacía.
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await usuario.click(await screen.findByRole("button", { name: "Ver cómo quedó" }));
    await waitFor(() => expect(backend.cuantas(`POST /auth/negocios/${NEGOCIO.id}/entrar`)).toBe(1));
    expect(backend.cuantas(ACEPTAR)).toBe(1);
    expect(invitacionPendiente()).toBeNull();
  });

  it("si no quedó, vuelve a la invitación sin afirmar que falló", async () => {
    const backend = sinRespuesta(false);
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await mirarComoQuedo(usuario);
    esperarLibre(await botonAceptar());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(backend.cuantas(ACEPTAR)).toBe(1);
  });
});

describe("el foco mientras se espera y al cerrar la pregunta", () => {
  // El navegador tarda un instante en quitarle el foco a un botón deshabilitado: la respuesta llega después.
  const demora = () => act(() => new Promise<void>((ok) => setTimeout(ok, 60)));
  const FALLA_LENTA = async (): Promise<RespuestaFalsa> => {
    await new Promise((ok) => setTimeout(ok, 60));
    return { status: 500 };
  };

  const preguntaConFoco = () =>
    waitFor(() => expect(screen.getByRole("button", { name: "Ver cómo quedó" })).toHaveFocus());

  it("mientras acepta, el botón conserva el foco y no manda otro pedido", async () => {
    const espera = retenida();
    const b = cuentaSinNegocios({ conSesion: true, extra: { [ACEPTAR]: espera.manejador } });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await demora();

    const boton = screen.getByRole("button", { name: "Aceptando…" });
    expect(boton).toHaveFocus();
    expect(boton).toHaveAttribute("aria-disabled", "true");
    await usuario.click(boton);
    expect(b.cuantas(ACEPTAR)).toBe(1);

    await espera.responder(SIN_ENTRAR);
  });

  it("la respuesta tarda y no se sabe: al cerrar la pregunta, el foco vuelve a «Aceptar invitación»", async () => {
    cuentaSinNegocios({ conSesion: true, extra: { [ACEPTAR]: FALLA_LENTA } });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await preguntaConFoco();
    await mirarComoQuedo(usuario);

    await waitFor(() => expect(screen.getByRole("button", { name: "Aceptar invitación" })).toHaveFocus());
  });

  it("aceptada sola después de ingresar y no se sabe: el foco queda en «Aceptar invitación»", async () => {
    let pedidos = 0;
    // El primero, todavía sin entrar, manda a ingresar; el de después es el que arranca solo.
    cuentaSinNegocios({ extra: { [ACEPTAR]: () => (pedidos++ === 0 ? SIN_SESION : FALLA_LENTA()) } });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await ingresar(usuario);
    await preguntaConFoco();
    await mirarComoQuedo(usuario);

    await waitFor(() => expect(screen.getByRole("button", { name: "Aceptar invitación" })).toHaveFocus());
  });
});

describe("lo aceptado en una sesión no se usa en otra", () => {
  const ENTRAR = `POST /auth/negocios/${NEGOCIO.id}/entrar`;
  const REFRESCAR = "POST /auth/refrescar";
  const RENOVADA = { cuerpo: { expira_en: 3600 } };
  const ACEPTADA = { cuerpo: { tenant_id: NEGOCIO.id } };
  const TOPE = { status: 429, cuerpo: { detail: { codigo: "demasiados_pedidos" } } };

  /** Con la sesión de `u-1` leída. `s` dice de quién son las cookies y qué contesta el servidor. */
  function conSesionLeida(extra: Record<string, ManejadorFalso> = {}) {
    const s: { quien: string; refresco: RespuestaFalsa; aceptar: RespuestaFalsa; aceptada: boolean } = {
      quien: "u-1",
      refresco: RENOVADA,
      aceptar: ACEPTADA,
      aceptada: false,
    };
    const backend = cuentaSinNegocios({
      conSesion: true,
      extra: {
        "GET /auth/sesion": () => ({
          cuerpo: { user_id: s.quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
        }),
        "GET /auth/negocios": () => ({ cuerpo: { negocios: s.aceptada ? [NEGOCIO] : [] } }),
        [ACEPTAR]: () => ((s.aceptada = true), s.aceptar),
        [REFRESCAR]: () => s.refresco,
        "GET /turnos": () => SIN_SESION,
        ...extra,
      },
    });
    return { ...backend, s };
  }
  type Backend = ReturnType<typeof conSesionLeida>;

  const otroIngreso = async () => {
    await act(async () => {
      await login("b@n.com", "clave");
    });
  };
  /** Otro pedido de la pestaña encuentra la sesión vencida. */
  const vence = async (b: Backend) => {
    b.s.refresco = SIN_SESION;
    await act(async () => {
      await solicitar("/turnos").catch(() => undefined);
    });
  };
  const CAMBIOS: [string, (b: Backend) => Promise<void>][] = [
    ["ingresó otra persona", otroIngreso],
    ["venció la sesión", vence],
  ];

  it.each(CAMBIOS)("falló la renovación y %s antes de «Ver cómo quedó»: no sigue", async (_n, cambiar) => {
    const b = conSesionLeida();
    b.s.refresco = { status: 500 };
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByRole("alertdialog");
    await cambiar(b);
    const renovaciones = b.cuantas(REFRESCAR);
    await mirarComoQuedo(usuario);

    esperarLibre(await botonAceptar());
    expect(b.cuantas(REFRESCAR)).toBe(renovaciones);
    expect(b.cuantas(ENTRAR)).toBe(0);
    expect(b.cuantas(ACEPTAR)).toBe(1);
  });

  it.each(CAMBIOS)("no se sabe si aceptó y %s antes de «Ver cómo quedó»: no sigue", async (_n, cambiar) => {
    const b = conSesionLeida();
    b.s.aceptar = { status: 500 };
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByRole("alertdialog");
    await cambiar(b);
    const renovaciones = b.cuantas(REFRESCAR);
    await mirarComoQuedo(usuario);

    esperarLibre(await botonAceptar());
    expect(b.cuantas(REFRESCAR)).toBe(renovaciones);
    expect(b.cuantas(ENTRAR)).toBe(0);
    expect(b.cuantas(ACEPTAR)).toBe(1);
  });

  it("ingresa otra persona mientras se vuelve a leer la lista: no sigue", async () => {
    const lista = retenida();
    let retener = false;
    const b = conSesionLeida({
      "GET /auth/negocios": () => (retener ? lista.manejador() : { cuerpo: { negocios: [] } }),
    });
    b.s.aceptar = { status: 500 };
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    const hoja = await screen.findByRole("alertdialog");
    retener = true;
    await usuario.click(within(hoja).getByRole("button"));
    await otroIngreso();
    await lista.responder({ cuerpo: { negocios: [NEGOCIO] } });

    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(b.cuantas(REFRESCAR)).toBe(0);
    expect(b.cuantas(ENTRAR)).toBe(0);
  });

  it("otra persona en otra pestaña, descubierta al seguir: no entra al negocio", async () => {
    const b = conSesionLeida();
    b.s.refresco = { status: 500 };
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByRole("alertdialog");
    b.s.quien = "u-2";
    b.s.refresco = RENOVADA;
    await mirarComoQuedo(usuario);

    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(b.cuantas(ENTRAR)).toBe(0);
  });

  it("en la misma sesión, reintentar no vuelve a aceptar", async () => {
    const b = conSesionLeida();
    b.s.refresco = TOPE;
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByRole("alert");
    b.s.refresco = RENOVADA;
    await aceptarCuandoSePuede(usuario);

    await waitFor(() => expect(b.cuantas(ENTRAR)).toBe(1));
    expect(b.cuantas(ACEPTAR)).toBe(1);
  });

  it.each(CAMBIOS)("tras un error, si %s, el botón no usa el negocio aceptado antes", async (_n, cambiar) => {
    const b = conSesionLeida();
    b.s.refresco = TOPE;
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByRole("alert");
    await cambiar(b);
    b.s.aceptar = SIN_ENTRAR;
    await aceptarCuandoSePuede(usuario);

    await waitFor(() => expect(b.cuantas(ACEPTAR)).toBe(2));
    expect(b.cuantas(ENTRAR)).toBe(0);
  });

  it.each([
    ["sin sesión", SIN_SESION],
    ["bien", ACEPTADA],
  ])("aceptar contesta %s con un ingreso en curso: no anota, no renueva ni va al ingreso", async (_n, respuesta) => {
    const aceptando = retenida();
    const ingresando = retenida();
    const b = conSesionLeida({ [ACEPTAR]: aceptando.manejador, "POST /auth/login": ingresando.manejador });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    const ingreso = login("b@n.com", "clave");
    await aceptando.responder(respuesta);

    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(invitacionPendiente()).toBeNull();
    expect(b.cuantas(REFRESCAR)).toBe(0);
    await ingresando.responder(LOGIN_OK);
    await act(() => ingreso);
  });

  it("la sesión vence con la aceptación en el aire y llega bien: libera el botón y no sigue", async () => {
    const aceptando = retenida();
    const b = conSesionLeida({ [ACEPTAR]: aceptando.manejador });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await vence(b);
    const renovaciones = b.cuantas(REFRESCAR);
    await aceptando.responder(ACEPTADA);

    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(b.cuantas(REFRESCAR)).toBe(renovaciones);
    expect(b.cuantas(ENTRAR)).toBe(0);
  });

  it("al renovar, la sesión ya es de otra persona: no entra al negocio", async () => {
    const b = conSesionLeida();
    b.s.aceptar = ACEPTADA;
    montar();
    await botonAceptar();
    b.s.quien = "u-2";
    await aceptarCuandoSePuede(userEvent.setup());

    await waitFor(() => expect(b.cuantas(REFRESCAR)).toBe(1));
    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(b.cuantas(ENTRAR)).toBe(0);
  });

  it("la sesión vence justo al renovar: va al ingreso y queda anotada", async () => {
    const b = conSesionLeida();
    b.s.refresco = SIN_SESION;
    montar();
    await aceptarCuandoSePuede(userEvent.setup());

    await waitFor(() => expect(invitacionPendiente()).toBe(ID));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Aceptar invitación" })).not.toBeInTheDocument());
    expect(b.cuantas(ENTRAR)).toBe(0);
  });

  it("ingresa otra persona con la entrada al negocio en el aire: se queda en la invitación", async () => {
    const entrando = retenida();
    const b = conSesionLeida({ [ENTRAR]: entrando.manejador });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await waitFor(() => expect(b.cuantas(ENTRAR)).toBe(1));
    await otroIngreso();
    await entrando.responder({ cuerpo: { tenant_id: NEGOCIO.id, is_owner: false, permisos: [] } });

    esperarLibre(await screen.findByRole("button", { name: "Aceptar invitación" }));
    expect(invitacionPendiente()).toBeNull();
  });

  it("la sesión vence al entrar al negocio: va al ingreso", async () => {
    const entrando = retenida();
    const b = conSesionLeida({ [ENTRAR]: entrando.manejador });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await waitFor(() => expect(b.cuantas(ENTRAR)).toBe(1));
    b.s.refresco = SIN_SESION;
    await entrando.responder(SIN_SESION);

    await waitFor(() => expect(invitacionPendiente()).toBe(ID));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Aceptar invitación" })).not.toBeInTheDocument());
  });
});

describe("aceptar la invitación de un equipo del que ya se es parte", () => {
  const YA_ERA = { [ACEPTAR]: () => ({ cuerpo: { tenant_id: NEGOCIO.id, ya_era_parte: true } }) };

  function miembro(extra: Record<string, ManejadorFalso> = {}) {
    return instalarBackend({
      "GET /auth/sesion": () => ({
        cuerpo: { user_id: "u-1", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
      }),
      "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
      "POST /auth/refrescar": () => ({ cuerpo: { expira_en: 3600 } }),
      [`POST /auth/negocios/${NEGOCIO.id}/entrar`]: () => ({
        cuerpo: { tenant_id: NEGOCIO.id, is_owner: false, permisos: [] },
      }),
      ...YA_ERA,
      ...extra,
    });
  }

  it("lo dice, con el foco en el paso que sigue, y entra recién al pedirlo", async () => {
    const backend = miembro();
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);

    expect(await screen.findByRole("status")).toHaveTextContent("Ya sos parte de este equipo.");
    const ir = screen.getByRole("button", { name: "Ir al panel" });
    expect(ir).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Aceptar invitación" })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(backend.cuantas(`POST /auth/negocios/${NEGOCIO.id}/entrar`)).toBe(0);

    await usuario.click(ir);
    await waitFor(() => expect(backend.cuantas(`POST /auth/negocios/${NEGOCIO.id}/entrar`)).toBe(1));
    await waitFor(() => expect(screen.queryByText("Ya sos parte de este equipo.")).not.toBeInTheDocument());
  });

  const ENTRAR = `POST /auth/negocios/${NEGOCIO.id}/entrar`;
  const MENSAJE = "Ya sos parte de este equipo.";

  async function conElMensaje(extra: Record<string, ManejadorFalso> = {}) {
    const backend = miembro(extra);
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByText(MENSAJE);
    return { backend, usuario };
  }

  async function quedaDescartado() {
    await waitFor(() => expect(screen.queryByText(MENSAJE)).not.toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Ir al panel" })).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Aceptar invitación" })).toHaveFocus());
  }

  /** Un pedido cualquiera con el acceso vencido: ahí es donde la pestaña se entera. */
  const pedirConElAccesoVencido = () =>
    act(async () => {
      await solicitar("/turnos").catch(() => undefined);
    });

  it.each([
    ["ingresó otra persona", "u-2"],
    ["la sesión venció", null],
  ])("si %s, el mensaje se descarta", async (_caso, otra) => {
    let cambio = false;
    const sesion = (userId: string) => ({
      cuerpo: { user_id: userId, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
    });
    const { backend } = await conElMensaje({
      "GET /auth/sesion": () => sesion(cambio && otra ? otra : "u-1"),
      "POST /auth/refrescar": () => (cambio && !otra ? SIN_SESION : { cuerpo: { expira_en: 3600 } }),
      "GET /turnos": () => SIN_SESION,
    });
    cambio = true;
    await pedirConElAccesoVencido();
    await quedaDescartado();
    expect(backend.cuantas(ENTRAR)).toBe(0);
  });

  it("si la sesión se cerró, tocar «Ir al panel» no entra al negocio de la anterior", async () => {
    const { backend, usuario } = await conElMensaje({ "POST /auth/logout": () => ({ status: 204 }) });
    await act(() => cerrarSesion());
    const ir = screen.queryByRole("button", { name: "Ir al panel" });
    if (ir) await usuario.click(ir);
    await quedaDescartado();
    expect(backend.cuantas(ENTRAR)).toBe(0);
  });

  it("si no se puede entrar, lo dice, conserva el foco y se puede reintentar", async () => {
    const { backend, usuario } = await conElMensaje({ [ENTRAR]: () => ({ status: 500 }) });
    const ir = screen.getByRole("button", { name: "Ir al panel" });
    await usuario.click(ir);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByText(MENSAJE)).toBeInTheDocument();
    expect(ir).toHaveFocus();
    expect(ir).toHaveAttribute("aria-disabled", "false");
    await usuario.click(ir);
    await waitFor(() => expect(backend.cuantas(ENTRAR)).toBe(2));
  });

  it("si la sesión se cerró mientras se entraba, el fallo no queda para quien siga", async () => {
    const lenta = retenida();
    const { backend, usuario } = await conElMensaje({
      [ENTRAR]: lenta.manejador,
      "POST /auth/logout": () => ({ status: 204 }),
    });
    await usuario.click(screen.getByRole("button", { name: "Ir al panel" }));
    await waitFor(() => expect(backend.cuantas(ENTRAR)).toBe(1));
    const salida = cerrarSesion();
    await lenta.responder({ status: 500 });
    await act(() => salida);
    await quedaDescartado();
  });
});

describe("la cuenta invitada que todavía no tiene negocio", () => {
  const ENTRAR = `POST /auth/negocios/${NEGOCIO.id}/entrar`;

  /** `/auth/sesion` la rechaza siempre hasta que acepta; `s` dice de quién son las cookies y si el acceso venció. */
  function invitada(extra: Record<string, ManejadorFalso> = {}) {
    const s = { quien: "u-1", vencido: false, aceptada: false };
    const backend = cuentaSinNegocios({
      conSesion: true,
      extra: {
        "GET /auth/sesion": () =>
          s.aceptada ? { cuerpo: { user_id: s.quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] } } : SIN_SESION,
        "GET /auth/cuenta": () => (s.vencido ? SIN_SESION : { cuerpo: { user_id: s.quien } }),
        [ACEPTAR]: () => (s.vencido ? SIN_SESION : ((s.aceptada = true), { cuerpo: { tenant_id: NEGOCIO.id } })),
        "POST /auth/refrescar": () => ((s.vencido = false), { cuerpo: { expira_en: 3600 } }),
        ...extra,
      },
    });
    return { ...backend, s };
  }

  it("el 401 de aceptar renueva con las cookies de otra persona: no la repite, no la anota ni va al ingreso", async () => {
    const b = invitada();
    montar();
    const boton = await botonAceptar();
    await waitFor(() => esperarLibre(boton));
    b.s.quien = "u-2";
    b.s.vencido = true;
    await userEvent.setup().click(boton);

    await waitFor(() => expect(b.cuantas("GET /auth/cuenta")).toBeGreaterThan(1));
    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(b.cuantas(ACEPTAR)).toBe(1);
    expect(invitacionPendiente()).toBeNull();
  });

  it.each([
    ["401", SIN_SESION],
    ["negocio_no_disponible", { status: 403, cuerpo: { detail: { codigo: "negocio_no_disponible" } } }],
  ])("con el acceso vencido al cargar y al aceptar (la sesión contesta %s): renueva, acepta y entra", async (_n, rechazo) => {
    const b: ReturnType<typeof invitada> = invitada({
      "GET /auth/sesion": () =>
        b.s.aceptada
          ? { cuerpo: { user_id: "u-1", tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] } }
          : rechazo,
    });
    b.s.vencido = true;
    montar();
    const boton = await botonAceptar();
    await waitFor(() => esperarLibre(boton));
    b.s.vencido = true;
    await userEvent.setup().click(boton);

    await waitFor(() => expect(b.cuantas(ENTRAR)).toBe(1));
    expect(b.cuantas(ACEPTAR)).toBe(2);
  });

  it("si no se pudo saber de quién es la sesión, no repite la aceptación; al volver a tocar, sale", async () => {
    const b = invitada({ "GET /auth/cuenta": () => ({ status: 500 }) });
    montar();
    const boton = await botonAceptar();
    await waitFor(() => esperarLibre(boton));
    b.s.vencido = true;
    const usuario = userEvent.setup();
    await usuario.click(boton);

    await waitFor(() => expect(b.cuantas("POST /auth/refrescar")).toBeGreaterThan(1));
    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(b.cuantas(ACEPTAR)).toBe(1);
    expect(invitacionPendiente()).toBeNull();
    await usuario.click(screen.getByRole("button", { name: "Aceptar invitación" }));
    await waitFor(() => expect(b.cuantas(ENTRAR)).toBe(1));
  });
});

describe("«Ya sos parte» en una cuenta que entró sin negocio", () => {
  const ENTRAR = `POST /auth/negocios/${NEGOCIO.id}/entrar`;
  const MENSAJE = "Ya sos parte de este equipo.";

  /** `/auth/sesion` la rechaza hasta que acepta: de quién son las cookies se sabe por `/auth/cuenta`. */
  async function conElMensaje(extra: Record<string, ManejadorFalso> = {}) {
    const s = { quien: "u-1", aceptada: false };
    const backend = cuentaSinNegocios({
      conSesion: true,
      extra: {
        "GET /auth/sesion": () =>
          s.aceptada
            ? { cuerpo: { user_id: s.quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] } }
            : SIN_SESION,
        "GET /auth/cuenta": () => ({ cuerpo: { user_id: s.quien } }),
        [ACEPTAR]: () => ((s.aceptada = true), { cuerpo: { tenant_id: NEGOCIO.id, ya_era_parte: true } }),
        "POST /auth/refrescar": () => ({ cuerpo: { expira_en: 3600 } }),
        ...extra,
      },
    });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await screen.findByText(MENSAJE);
    return { backend, usuario, s };
  }

  it("si las cookies pasan a ser de otra persona, el mensaje se descarta y el botón queda libre", async () => {
    const { backend, s } = await conElMensaje({ "GET /turnos": () => SIN_SESION });
    s.quien = "u-2";
    await act(async () => {
      await solicitar("/turnos").catch(() => undefined);
    });

    await waitFor(() => expect(screen.queryByText(MENSAJE)).not.toBeInTheDocument());
    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(backend.cuantas(ENTRAR)).toBe(0);
  });

  it("si entrar se rechaza por no saber de quién es la sesión, libera el botón y se puede reintentar", async () => {
    let entradas = 0;
    const { backend, usuario } = await conElMensaje({
      "GET /auth/cuenta": () => ({ status: 500 }),
      [ENTRAR]: () => (++entradas === 1 ? SIN_SESION : { cuerpo: { tenant_id: NEGOCIO.id, is_owner: false, permisos: [] } }),
    });
    const ir = screen.getByRole("button", { name: "Ir al panel" });
    await usuario.click(ir);

    expect(await screen.findByRole("alert")).toHaveTextContent("La sesión cambió. Probá de nuevo.");
    expect(ir).toHaveAttribute("aria-disabled", "false");
    expect(ir).toHaveFocus();
    expect(backend.cuantas(ENTRAR)).toBe(1);
    await usuario.click(ir);
    await waitFor(() => expect(backend.cuantas(ENTRAR)).toBe(2));
  });
});

describe("ingresar encima de una sesión abierta con una invitación de ella", () => {
  it.each([
    ["directo", false],
    ["con segundo factor", true],
  ])("otra persona (%s): no la acepta ni queda anotada", async (_n, conFactor) => {
    let quien = "u-1";
    const backend = cuentaSinNegocios({
      conSesion: true,
      extra: {
        "GET /auth/sesion": () => ({
          cuerpo: { user_id: quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
        }),
        "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
        "POST /auth/login": () => {
          if (conFactor) return { cuerpo: { siguiente_paso: "verificar_mfa", factor_id: "factor-uno", expira_en: 3600 } };
          quien = "u-2";
          return LOGIN_OK;
        },
        "POST /auth/mfa/verificar": () => ((quien = "u-2"), LOGIN_OK),
      },
    });
    const usuario = userEvent.setup();
    montar("/login");
    await screen.findByLabelText("Email");
    await waitFor(() => expect(backend.cuantas("GET /auth/negocios")).toBeGreaterThan(0));
    await act(async () => {});
    recordarInvitacion(ID);
    atarInvitacionASesion();
    await ingresar(usuario);
    if (conFactor) {
      await usuario.type(await screen.findByLabelText("Código de 6 dígitos"), "123456");
      await usuario.click(screen.getByRole("button", { name: "Verificar" }));
    }

    expect(await screen.findByRole("region", { name: "Hoy" })).toBeInTheDocument();
    expect(backend.cuantas(ACEPTAR)).toBe(0);
    expect(invitacionPendiente()).toBeNull();
  });
});

describe("«Ya sos parte» y la sesión pasa a ser de otra persona sin ningún 401", () => {
  it("el mensaje se descarta y no se entra al negocio de la anterior", async () => {
    let quien = "u-1";
    const backend = cuentaSinNegocios({
      conSesion: true,
      extra: {
        "GET /auth/sesion": () => ({
          cuerpo: { user_id: quien, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
        }),
        "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
        [ACEPTAR]: () => ({ cuerpo: { tenant_id: NEGOCIO.id, ya_era_parte: true } }),
      },
    });
    montar();
    await aceptarCuandoSePuede(userEvent.setup());
    await screen.findByText("Ya sos parte de este equipo.");
    quien = "u-2";
    // Quien ingresó encima se descubre en cualquier lectura de la sesión: queda recordado como la persona nueva.
    await act(async () => {
      await obtenerSesion();
    });

    await waitFor(() => expect(screen.queryByText("Ya sos parte de este equipo.")).not.toBeInTheDocument());
    await waitFor(() => esperarLibre(screen.getByRole("button", { name: "Aceptar invitación" })));
    expect(backend.cuantas(`POST /auth/negocios/${NEGOCIO.id}/entrar`)).toBe(0);
  });
});

describe("el foco cuando otra persona ingresa en otra pestaña", () => {
  /** Con la sesión de `u-1` leída; `otraPersona` deja la lectura de la sesión nueva en el aire. */
  function conSesionLeida(extra: Record<string, ManejadorFalso> = {}) {
    const releyendo = retenida();
    let quien = "u-1";
    let lecturas = 0;
    const de = (user_id: string) => ({
      cuerpo: { user_id, tenant_id: NEGOCIO.id, is_owner: false, aal: "aal1", permisos: [] },
    });
    const backend = cuentaSinNegocios({
      conSesion: true,
      extra: {
        // Tras el aviso: la comprobación de quién es contesta enseguida; la carga de la sesión nueva, cuando se la suelta.
        "GET /auth/sesion": () => (quien === "u-2" && ++lecturas === 2 ? releyendo.manejador() : de(quien)),
        "GET /auth/negocios": () => ({ cuerpo: { negocios: [NEGOCIO] } }),
        ...extra,
      },
    });
    const otraPersona = async () => {
      quien = "u-2";
      window.localStorage.setItem("marca-de-sesion", "otro-ingreso");
      await act(async () => void window.dispatchEvent(new StorageEvent("storage", { key: "marca-de-sesion" })));
      await waitFor(() => expect(lecturas).toBe(2));
    };
    return { ...backend, otraPersona, terminar: () => releyendo.responder(de("u-2")) };
  }

  it("mientras carga, «Aceptar invitación» conserva el foco y no acepta", async () => {
    const b = conSesionLeida();
    const usuario = userEvent.setup();
    montar();
    const boton = await botonAceptar();
    await waitFor(() => esperarLibre(boton));
    boton.focus();

    await b.otraPersona();

    expect(boton).toBeEnabled();
    expect(boton).toHaveAttribute("aria-disabled", "true");
    expect(boton).toHaveFocus();
    await usuario.click(boton);
    expect(b.cuantas(ACEPTAR)).toBe(0);

    await b.terminar();
    await waitFor(() => esperarLibre(boton));
    expect(boton).toHaveFocus();
  });

  it("si se va «Ir al panel», el foco pasa a «Aceptar invitación» aunque todavía esté cargando", async () => {
    const b = conSesionLeida({ [ACEPTAR]: () => ({ cuerpo: { tenant_id: NEGOCIO.id, ya_era_parte: true } }) });
    const usuario = userEvent.setup();
    montar();
    await aceptarCuandoSePuede(usuario);
    await waitFor(() => expect(screen.getByRole("button", { name: "Ir al panel" })).toHaveFocus());

    await b.otraPersona();

    const boton = await botonAceptar();
    await waitFor(() => expect(boton).toHaveFocus());
    expect(boton).toHaveAttribute("aria-disabled", "true");
    await b.terminar();
    await waitFor(() => esperarLibre(boton));
    expect(boton).toHaveFocus();
  });
});
