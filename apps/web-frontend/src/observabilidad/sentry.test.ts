import type { ErrorEvent } from "@sentry/react";
import * as Sentry from "@sentry/react";
import { describe, expect, it, vi } from "vitest";
import { CAMPOS_PII, RECOLECCION_SIN_DATOS, iniciarSentry, limpiarEvento, quitarCamposPii, redactarTexto } from "./sentry";

vi.mock("@sentry/react", async (importarOriginal) => ({
  ...(await importarOriginal<typeof import("@sentry/react")>()),
  init: vi.fn(),
}));

describe("Sentry sin PII", () => {
  it("limpiarEvento quita usuario, request, breadcrumbs y extras, y redacta emails y teléfonos", () => {
    const evento = {
      type: undefined,
      message: "falló para ana@negocio.com",
      user: { id: "1", email: "ana@negocio.com", ip_address: "1.2.3.4" },
      request: { url: "https://x/?tel=5491155551234", cookies: { __Host-dash_acceso: "t" }, headers: { Cookie: "a" } },
      breadcrumbs: [{ message: "click en Ana Pérez" }],
      extra: { telefono: "+54 9 11 5555-1234" },
      exception: { values: [{ type: "Error", value: "cliente +54 9 11 5555-1234 no encontrado" }] },
    } as ErrorEvent;

    const limpio = limpiarEvento(evento);

    expect(limpio.user).toBeUndefined();
    expect(limpio.request).toBeUndefined();
    expect(limpio.breadcrumbs).toBeUndefined();
    expect(limpio.extra).toBeUndefined();
    expect(limpio.message).toBe("falló para [email]");
    expect(limpio.exception?.values?.[0]?.value).toBe("cliente [telefono] no encontrado");
  });

  it("quitarCamposPii saca las claves de PII en cualquier nivel", () => {
    const limpio = quitarCamposPii({ tags: { Phone: "1", ok: "x" }, contexts: [{ nombre: "Ana", id: 2 }] });
    expect(limpio).toEqual({ tags: { ok: "x" }, contexts: [{ id: 2 }] });
    expect(CAMPOS_PII).toContain("channel_user_id");
  });

  it("quita email, código y token de la web", () => {
    for (const campo of ["email", "codigo", "token"]) expect(CAMPOS_PII).toContain(campo);
    const limpio = quitarCamposPii({ contexts: { Codigo: "123456", token: "abc", email: "a@b.co", ok: 1 } });
    expect(limpio).toEqual({ contexts: { ok: 1 } });
  });

  it("redactarTexto deja intacto el texto sin datos personales", () => {
    expect(redactarTexto("Error al cargar el panel")).toBe("Error al cargar el panel");
  });

  it("sin DSN no se inicia", () => {
    expect(iniciarSentry(undefined)).toBe(false);
    expect(iniciarSentry("")).toBe(false);
  });

  it("con DSN inicia Sentry sin usuario, cookies, headers, cuerpos ni query, y con limpiarEvento", () => {
    const init = vi.mocked(Sentry.init);
    init.mockClear();
    expect(iniciarSentry("https://clave@ejemplo.ingest.sentry.io/1")).toBe(true);
    const opciones = init.mock.calls[0]?.[0];
    expect(opciones?.dataCollection).toEqual(RECOLECCION_SIN_DATOS);
    expect(opciones?.dataCollection).toMatchObject({
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
    });
    expect(opciones?.tracesSampleRate).toBe(0);
    expect(opciones?.beforeSend).toBe(limpiarEvento);
  });
});
