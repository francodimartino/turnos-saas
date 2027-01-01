import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { instalarBackend, retenida, sesionDe, type ManejadorFalso, type RespuestaFalsa } from "../../test/falsoBackend";
import { montarConSesion } from "../../test/montar";
import { mirarComoQuedo } from "../../test/sinSaber";
import { PaginaProfesionales } from "./PaginaProfesionales";

// Todos los datos son inventados.

afterEach(() => vi.unstubAllGlobals());

const OWNER = sesionDe({ is_owner: true, aal: "aal2" });
const SIN_TURNOS = sesionDe({ is_owner: false, aal: "aal1", permisos: ["manage_staff"] });
const ANA = { id: "p-1", name: "Ana", is_active: true, tenant_user_id: null as string | null };
const CORTE = { id: "s-1", name: "Corte", duration_minutes: 30, price: "15000.00", deposit_amount: null, is_active: true };
const FUTUROS = "GET /profesionales/p-1/turnos-futuros";
const CALENDAR = "GET /profesionales/p-1/calendar";
const PATCH = "PATCH /profesionales/p-1";
const DELETE = "DELETE /profesionales/p-1";
const EN_USO: RespuestaFalsa = { status: 409, cuerpo: { detail: { codigo: "en_uso", mensaje: "en uso" } } };
const FALLO = "No pudimos limpiar su Google Calendar. Algunos turnos pueden haber quedado ahí.";

const total = (n: number): RespuestaFalsa => ({ cuerpo: { total: n, tope: 20, turnos: [] } });
const calendario = (conectado: boolean, retiro: string | null = null): RespuestaFalsa => ({
  cuerpo: {
    profesional_id: "p-1",
    conectado,
    conectado_desde: null,
    google_configurado: true,
    puede_conectar: true,
    retiro: retiro === null ? null : { estado: retiro, eventos_sin_borrar: 2, desde: "2030-01-01T10:00:00Z", cerrado: null },
  },
});

function Destino() {
  const u = useLocation();
  return <p data-testid="destino">{u.pathname + u.search}</p>;
}

async function montar(rutas: Record<string, ManejadorFalso | RespuestaFalsa[]> = {}, { sesion = OWNER, profesional = ANA as object } = {}) {
  const backend = instalarBackend({
    "GET /auth/sesion": [sesion],
    "GET /profesionales": [{ cuerpo: [profesional] }],
    "GET /servicios": [{ cuerpo: [CORTE] }],
    "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
    [FUTUROS]: [total(12)],
    [CALENDAR]: [calendario(false)],
    [PATCH]: [{ cuerpo: {} }],
    ...rutas,
  });
  const u = userEvent.setup();
  montarConSesion(
    <Routes>
      <Route path="/profesionales" element={<PaginaProfesionales />} />
      <Route path="*" element={<Destino />} />
    </Routes>,
    "/profesionales",
  );
  await u.click(await screen.findByRole("button", { name: /^Ana/ }));
  await screen.findByRole("checkbox", { name: "Corte" });
  return { u, backend };
}

type U = ReturnType<typeof userEvent.setup>;
const eliminar = (u: U) => u.click(screen.getByRole("button", { name: "Eliminar profesional" }));
const destildar = async (u: U) => {
  await u.click(screen.getByRole("checkbox", { name: "Activo (recibe turnos)" }));
  await u.click(screen.getByRole("button", { name: "Guardar" }));
};
const enHoja = () => within(screen.getByRole("dialog"));

describe("guardar con 'Activo' destildado", () => {
  it("pregunta antes con la cantidad y el calendario, y recién al confirmar guarda", async () => {
    const { u, backend } = await montar({ [CALENDAR]: [calendario(true)] }, { profesional: { ...ANA, tenant_user_id: "0b0f2c3e-1a2b-4c3d-8e9f-1234567890ab" } });
    await destildar(u);
    const hoja = screen.getByRole("dialog", { name: "¿Ana deja de atender?" });
    const boton = await within(hoja).findByRole("button", { name: "Dar de baja" });
    expect(hoja).toHaveTextContent("Tiene 12 turnos futuros. Ninguno se cancela: quedan a su nombre hasta que los resuelvas.");
    expect(hoja).toHaveTextContent("Se desconecta su Google Calendar y se borran de ahí los turnos futuros.");
    expect(hoja).toHaveTextContent("Su acceso al panel no cambia. Se saca desde Equipo.");
    // Aquí solo deja de atender: el acceso sigue, así que no se recuerda nada sobre invitaciones.
    expect(hoja).not.toHaveTextContent("invitaciones pendientes");
    expect(backend.cuantas(PATCH)).toBe(0);
    await u.click(boton);
    expect(await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." })).toHaveTextContent("12 turnos siguen a su nombre.");
    expect(backend.llamadas.find((l) => l.clave === PATCH)?.cuerpo).toMatchObject({ is_active: false });
    expect(enHoja().getByRole("button", { name: "Más tarde" })).toBeInTheDocument();
    await u.click(enHoja().getByRole("button", { name: "Pasar los turnos" }));
    expect(screen.getByTestId("destino")).toHaveTextContent("/profesionales/p-1/turnos");
  });

  it("'Volver' no guarda nada", async () => {
    const { u, backend } = await montar();
    await destildar(u);
    await screen.findByRole("button", { name: "Dar de baja" });
    await u.click(screen.getByRole("button", { name: "Volver" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(backend.cuantas(PATCH)).toBe(0);
  });

  it("mientras guarda dice 'Dando de baja…' y no se cierra", async () => {
    const r = retenida();
    const { u } = await montar({ [PATCH]: r.manejador });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    expect(screen.getByRole("button", { name: "Dando de baja…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Volver" })).toBeDisabled();
    await r.responder({ cuerpo: {} });
    expect(await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." })).toBeInTheDocument();
  });

  it("sin turnos: 'No tiene turnos futuros.' y después solo 'Listo.' y 'Cerrar'", async () => {
    const { u } = await montar({ [FUTUROS]: [total(0)] });
    await destildar(u);
    await screen.findByText("No tiene turnos futuros.");
    await u.click(screen.getByRole("button", { name: "Dar de baja" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." });
    expect(within(hoja).getAllByRole("button").map((b) => b.textContent)).toEqual(["Cerrar"]);
  });

  it("sin poder ver turnos no dice cuántos ni ofrece pasarlos", async () => {
    const { u, backend } = await montar({}, { sesion: SIN_TURNOS });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." });
    expect(hoja).not.toHaveTextContent(/\d+ turnos?|Pasar/);
    expect(backend.cuantas(FUTUROS)).toBe(0);
  });

  it("si no carga no deja dar de baja y se puede reintentar", async () => {
    const { u, backend } = await montar({ [FUTUROS]: [{ status: 500 }, total(1)] });
    await destildar(u);
    expect(await screen.findByText("No pudimos cargar los turnos.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dar de baja" })).toBeNull();
    await u.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText(/No se cancela: queda a su nombre hasta que lo resuelvas/)).toBeInTheDocument();
    expect(backend.cuantas(PATCH)).toBe(0);
  });

  it.each(["vencido", "sin_revocar"])("si el retiro del calendario quedó %s, lo dice", async (estado) => {
    const { u } = await montar({ [CALENDAR]: [calendario(true), calendario(true), calendario(false, estado)] });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." });
    expect(hoja).toHaveTextContent(FALLO);
  });

  it.each(["pendiente", "completo"])("con el retiro %s no avisa ningún fallo", async (estado) => {
    const { u } = await montar({ [CALENDAR]: [calendario(true), calendario(true), calendario(false, estado)] });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    expect(await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." })).not.toHaveTextContent("No pudimos limpiar");
  });

  it("un rechazo se ve en la hoja y no dice 'Listo'", async () => {
    const { u } = await montar({ [PATCH]: [{ status: 403, cuerpo: { detail: "sin_permiso" } }] });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No tenés permiso");
    expect(screen.queryByText(/ya no atiende/)).toBeNull();
  });

  it("sin saber si se guardó, no repite y deja ver cómo quedó", async () => {
    const { u, backend } = await montar({ [PATCH]: [{ status: 500 }] });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    await mirarComoQuedo(u);
    expect(backend.cuantas(PATCH)).toBe(1);
    expect(screen.queryByText(/ya no atiende/)).toBeNull();
  });
});

describe("Eliminar profesional", () => {
  it("con turnos futuros queda inactiva y nunca se borra", async () => {
    const { u, backend } = await montar();
    await eliminar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    expect(screen.getByRole("dialog", { name: "Listo. Ana ya no atiende." })).toBeInTheDocument();
    expect(backend.llamadas.find((l) => l.clave === PATCH)?.cuerpo).toEqual({ is_active: false });
    expect(backend.cuantas(DELETE)).toBe(0);
  });

  it("sin turnos futuros se borra como siempre", async () => {
    const { u, backend } = await montar({ [FUTUROS]: [total(0)], [DELETE]: [{ status: 204 }] });
    await eliminar(u);
    await screen.findByText("No tiene turnos futuros.");
    await u.click(enHoja().getByRole("button", { name: "Sí, eliminar" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Profesionales" })).toHaveFocus());
    expect(backend.cuantas(PATCH)).toBe(0);
  });

  it("si no se puede borrar, queda inactiva y lo dice", async () => {
    const { u, backend } = await montar({ [FUTUROS]: [total(0)], [DELETE]: [EN_USO] });
    await eliminar(u);
    await u.click(await screen.findByRole("button", { name: "Sí, eliminar" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." });
    expect(hoja).toHaveTextContent("No se puede eliminar porque tiene historial, horarios o servicios: quedó inactivo.");
    expect(backend.llamadas.find((l) => l.clave === PATCH)?.cuerpo).toEqual({ is_active: false });
  });

  it("sin ver turnos decide el servidor: con turnos queda inactiva, sin mostrar cantidad", async () => {
    const { u, backend } = await montar({ [DELETE]: [EN_USO] }, { sesion: SIN_TURNOS });
    await eliminar(u);
    await u.click(await screen.findByRole("button", { name: "Sí, eliminar" }));
    const hoja = await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." });
    expect(within(hoja).queryByRole("button", { name: /Pasar/ })).toBeNull();
    expect(backend.cuantas(PATCH)).toBe(1);
    expect(backend.cuantas(FUTUROS)).toBe(0);
  });

  it("si no se sabe si se borró, no la desactiva por las dudas", async () => {
    const { u, backend } = await montar({ [FUTUROS]: [total(0)], [DELETE]: [{ status: 500 }] });
    await eliminar(u);
    await u.click(await screen.findByRole("button", { name: "Sí, eliminar" }));
    await mirarComoQuedo(u);
    expect(backend.cuantas(PATCH)).toBe(0);
  });
});

describe("quien da de baja sin ver turnos", () => {
  const FRASE = "Si tenía turnos, los resuelve quien maneja la agenda.";

  it.each([
    ["sin turnos", [{ status: 204 }] as RespuestaFalsa[]],
    ["con turnos", [EN_USO]],
  ])("lo lee antes de confirmar, haya o no turnos (%s)", async (_caso, borrado) => {
    const { u } = await montar({ [DELETE]: borrado }, { sesion: SIN_TURNOS });
    await eliminar(u);
    await screen.findByRole("button", { name: "Sí, eliminar" });
    expect(enHoja().getByText(FRASE)).toBeInTheDocument();
  });

  it("y otra vez al terminar", async () => {
    const { u } = await montar({}, { sesion: SIN_TURNOS });
    await destildar(u);
    await u.click(await screen.findByRole("button", { name: "Dar de baja" }));
    expect(await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." })).toHaveTextContent(FRASE);
  });

  it("quien los ve no la lee", async () => {
    const { u } = await montar();
    await destildar(u);
    await screen.findByRole("button", { name: "Dar de baja" });
    expect(screen.queryByText(FRASE)).toBeNull();
    await u.click(screen.getByRole("button", { name: "Dar de baja" }));
    expect(await screen.findByRole("dialog", { name: "Listo. Ana ya no atiende." })).not.toHaveTextContent(FRASE);
  });
});

describe("volver a los turnos sin resolver", () => {
  const INACTIVA = { ...ANA, is_active: false, turnos_sin_resolver: 9 };

  it("la fila y la ficha dicen cuántos quedan y llevan a resolverlos", async () => {
    instalarBackend({});
    const { u } = await montarInactiva(INACTIVA);
    expect(screen.getByRole("heading", { name: "9 turnos sin resolver" })).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: "Resolver turnos" }));
    expect(screen.getByTestId("destino")).toHaveTextContent("/profesionales/p-1/turnos");
  });

  it("sin poder moverlos no ofrece resolverlos", async () => {
    await montarInactiva(INACTIVA, SIN_TURNOS);
    expect(screen.queryByRole("button", { name: "Resolver turnos" })).toBeNull();
  });

  it("el calendario que no se pudo limpiar se dice en la ficha", async () => {
    await montar({ [CALENDAR]: [calendario(false, "vencido")] });
    expect(await screen.findByText(FALLO)).toBeInTheDocument();
  });

  async function montarInactiva(profesional: object, sesion = OWNER) {
    instalarBackend({
      "GET /auth/sesion": [sesion],
      "GET /profesionales": [{ cuerpo: [profesional] }],
      "GET /servicios": [{ cuerpo: [] }],
      "GET /profesionales/p-1/servicios": [{ cuerpo: [] }],
      [CALENDAR]: [calendario(false)],
    });
    const u = userEvent.setup();
    montarConSesion(
      <Routes>
        <Route path="/profesionales" element={<PaginaProfesionales />} />
        <Route path="*" element={<Destino />} />
      </Routes>,
      "/profesionales",
    );
    const fila = await screen.findByRole("button", { name: /^Ana/ });
    expect(fila).toHaveTextContent("Inactivo · 9 turnos sin resolver");
    await u.click(fila);
    return { u };
  }
});
