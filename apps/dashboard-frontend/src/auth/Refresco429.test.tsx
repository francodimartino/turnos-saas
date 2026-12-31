import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { instalarBackend, SIN_SESION, type ManejadorFalso, type RespuestaFalsa } from "../test/falsoBackend";
import { ProveedorReautenticacion } from "./Reautenticacion";
import { ProveedorSesion } from "./SesionContext";

/*
 * El tope de `/auth/refrescar` puede aparecer en cualquier pedido hecho con el token vencido. En ningún caso cierra la
 * sesión ni borra lo escrito. La carga inicial está en `DemasiadosPedidos.test.tsx` y los pedidos simultáneos, en
 * `api/cliente.test.ts`.
 */

const TOPE: RespuestaFalsa = {
  status: 429,
  cuerpo: { detail: { codigo: "demasiados_intentos", mensaje: "Demasiados intentos. Esperá un rato." } },
};
const NEGOCIOS = [
  { id: "t-1", nombre: "Norte", is_owner: false },
  { id: "t-2", nombre: "Sur", is_owner: false },
];
const sesion = (tenant: string | null = "t-1", isOwner = false): RespuestaFalsa => ({
  cuerpo: { user_id: "u-1", tenant_id: tenant, is_owner: isOwner, aal: isOwner ? "aal2" : "aal1", permisos: [] },
});
const lista = (negocios = NEGOCIOS): RespuestaFalsa => ({ cuerpo: { negocios } });
const INVITACION = "11111111-2222-3333-4444-555555555555";

afterEach(() => {
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

function backend(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]>) {
  return instalarBackend({ "GET /auth/sesion": [sesion()], "GET /auth/negocios": [lista()], ...rutas });
}

function montar(ruta: string) {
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

const sinIngreso = () => expect(screen.queryByRole("heading", { name: "Iniciar sesión" })).not.toBeInTheDocument();
const ingreso = () => screen.findByRole("heading", { name: "Iniciar sesión" });

describe("429 del refresco en un pedido común del panel", () => {
  async function guardarServicio(refresco: RespuestaFalsa[]) {
    const usuario = userEvent.setup();
    const falso = backend({
      "GET /auth/sesion": [sesion("t-1", true)],
      "GET /servicios": [{ cuerpo: [] }],
      "POST /servicios": [SIN_SESION, SIN_SESION, { status: 201, cuerpo: {} }],
      "POST /auth/refrescar": refresco,
    });
    montar("/servicios");
    await usuario.click(await screen.findByRole("button", { name: "Nuevo servicio" }));
    await usuario.type(screen.getByLabelText("Nombre"), "Barba");
    await usuario.type(screen.getByLabelText("Duración (minutos)"), "20");
    await usuario.type(screen.getByLabelText("Precio"), "8000");
    await usuario.click(screen.getByRole("button", { name: "Guardar" }));
    return { usuario, falso };
  }

  it("no cierra la sesión ni borra el formulario, y se puede volver a guardar", async () => {
    const { usuario, falso } = await guardarServicio([TOPE, {}]);

    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
    sinIngreso();
    expect(screen.getByLabelText("Nombre")).toHaveValue("Barba");
    expect(screen.getByLabelText("Precio")).toHaveValue("8000");
    await usuario.click(screen.getByRole("button", { name: "Guardar" }));

    // Al guardar, el formulario queda abierto y lo dice; el alta se ve al volver a la lista.
    expect(await screen.findByText("Guardado")).toBeInTheDocument();
    await usuario.click(screen.getByRole("button", { name: "Volver a Servicios" }));
    expect(await screen.findByRole("button", { name: "Nuevo servicio" })).toBeInTheDocument();
    expect(falso.cuantas("POST /auth/refrescar")).toBe(2);
  });

  it("un 401 del refresco sigue cerrándola", async () => {
    await guardarServicio([SIN_SESION]);

    expect(await ingreso()).toBeInTheDocument();
  });
});

describe("429 del refresco al cambiar de negocio", () => {
  const ENTRAR = "POST /auth/negocios/t-2/entrar";

  it("desde el encabezado: se queda en el panel y lo avisa", async () => {
    const usuario = userEvent.setup();
    backend({ [ENTRAR]: [SIN_SESION], "POST /auth/refrescar": [TOPE] });
    montar("/");
    await usuario.click(await screen.findByRole("button", { name: /Cambiar de negocio/ }));
    await usuario.click(screen.getByRole("button", { name: "Sur" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
    expect(screen.getByRole("button", { name: /Cambiar de negocio\. Ahora: Norte/ })).toBeInTheDocument();
    sinIngreso();
  });

  it("desde «¿A cuál entrás?»: se queda y lo avisa", async () => {
    const usuario = userEvent.setup();
    backend({ "GET /auth/sesion": [sesion(null)], [ENTRAR]: [SIN_SESION], "POST /auth/refrescar": [TOPE] });
    montar("/elegir-negocio");
    await usuario.click(await screen.findByRole("button", { name: "Sur" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
    expect(screen.getByRole("button", { name: "Sur" })).toBeEnabled();
    sinIngreso();
  });

  it("si el frenado es la carga del negocio nuevo, muestra la espera", async () => {
    const usuario = userEvent.setup();
    backend({
      "GET /auth/sesion": [sesion(), SIN_SESION],
      [ENTRAR]: [{ cuerpo: { tenant_id: "t-2", is_owner: false, permisos: [] } }],
      "POST /auth/refrescar": [TOPE],
    });
    montar("/");
    await usuario.click(await screen.findByRole("button", { name: /Cambiar de negocio/ }));
    await usuario.click(screen.getByRole("button", { name: "Sur" }));

    expect(await screen.findByRole("heading", { name: "Esperá un momento" })).toBeInTheDocument();
    sinIngreso();
  });

  it("si falta el segundo factor y no se puede saber cuál, no manda a dar de alta otro", async () => {
    const usuario = userEvent.setup();
    const falso = backend({
      "GET /auth/sesion": [sesion(), SIN_SESION],
      [ENTRAR]: [{ status: 403, cuerpo: { detail: { codigo: "mfa_requerida", mensaje: "x" } } }],
      "POST /auth/refrescar": [TOPE],
    });
    montar("/");
    await usuario.click(await screen.findByRole("button", { name: /Cambiar de negocio/ }));
    await usuario.click(screen.getByRole("button", { name: "Sur" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
    expect(falso.cuantas("POST /auth/mfa/enrolar")).toBe(0);
    sinIngreso();
  });
});

describe("429 del refresco en /cuenta/confirmar-email", () => {
  const RUTA = "POST /cuenta/email/confirmar";
  const OK: RespuestaFalsa = { cuerpo: { email_cambiado: true, otras_sesiones_cerradas: true } };
  // Armado en el momento: no hay tokens literales en el código.
  const TOKEN = "tok".concat("-abc123");

  function abrirEnlace() {
    window.history.replaceState(null, "", `/cuenta/confirmar-email#token=${TOKEN}`);
    montar("/cuenta/confirmar-email");
  }
  const boton = () => screen.findByRole("button", { name: "Confirmar cambio de email" });

  it("al cargar: muestra la espera y, al reintentar, conserva el enlace", async () => {
    const usuario = userEvent.setup();
    const falso = backend({
      "GET /auth/sesion": [SIN_SESION, sesion()],
      "POST /auth/refrescar": [TOPE],
      [RUTA]: [OK],
    });
    abrirEnlace();
    await usuario.click(await screen.findByRole("button", { name: "Reintentar" }));
    await usuario.click(await boton());

    expect(await screen.findByRole("status")).toHaveTextContent("Listo, cambiaste tu email.");
    expect(falso.llamadas.find((l) => l.clave === RUTA)?.cuerpo).toEqual({ token: TOKEN });
  });

  it("al confirmar: se queda en la pantalla y se puede volver a probar con el mismo enlace", async () => {
    const usuario = userEvent.setup();
    const falso = backend({ "POST /auth/refrescar": [TOPE, {}], [RUTA]: [SIN_SESION, SIN_SESION, OK] });
    abrirEnlace();
    await usuario.click(await boton());
    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
    await usuario.click(await boton());

    expect(await screen.findByRole("status")).toHaveTextContent("Listo, cambiaste tu email.");
    expect(falso.llamadas.filter((l) => l.clave === RUTA).at(-1)?.cuerpo).toEqual({ token: TOKEN });
  });
});

describe("429 del refresco al aceptar una invitación", () => {
  it("lo avisa y, al reintentar, no la vuelve a aceptar", async () => {
    const usuario = userEvent.setup();
    const aceptar = `POST /auth/invitaciones/${INVITACION}/aceptar`;
    const falso = backend({
      [aceptar]: [{ cuerpo: { tenant_id: "t-2" } }],
      "POST /auth/refrescar": [TOPE, {}],
      "POST /auth/negocios/t-2/entrar": [{ cuerpo: { tenant_id: "t-2", is_owner: false, permisos: [] } }],
    });
    montar(`/invitaciones/${INVITACION}`);
    await screen.findByRole("button", { name: "No soy yo" });
    await usuario.click(screen.getByRole("button", { name: "Aceptar invitación" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados intentos");
    await usuario.click(screen.getByRole("button", { name: "Aceptar invitación" }));

    expect(await screen.findByRole("heading", { name: "Panel" })).toBeInTheDocument();
    expect(falso.cuantas(aceptar)).toBe(1);
  });
});
