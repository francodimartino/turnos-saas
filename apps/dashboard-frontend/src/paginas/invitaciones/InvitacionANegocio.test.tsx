import { screen, waitFor } from "@testing-library/react";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../../App";
import { invitacionPendiente, recordarInvitacion } from "../../auth/invitacionPendiente";
import { ProveedorReautenticacion } from "../../auth/Reautenticacion";
import { ProveedorSesion } from "../../auth/SesionContext";
import { instalarBackend, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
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

async function ingresar(usuario: ReturnType<typeof userEvent.setup>) {
  await usuario.type(await screen.findByLabelText("Email"), "ana@ejemplo.test");
  await usuario.type(screen.getByLabelText("Contraseña"), "secreta123");
  await usuario.click(screen.getByRole("button", { name: "Ingresar" }));
}

async function aceptarCuandoSePuede(usuario: ReturnType<typeof userEvent.setup>) {
  const boton = await botonAceptar();
  await waitFor(() => expect(boton).toBeEnabled());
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
    expect(await botonAceptar()).toBeEnabled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(backend.cuantas(ACEPTAR)).toBe(1);
  });
});
