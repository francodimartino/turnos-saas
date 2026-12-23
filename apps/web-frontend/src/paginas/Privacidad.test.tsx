import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { EMAIL_CONTACTO } from "../contacto";
import { PLAZOS, PROVEEDORES, VERSION_POLITICA } from "../politica";
import { Privacidad } from "./Privacidad";

function texto(): string {
  const { container } = render(
    <MemoryRouter>
      <Privacidad />
    </MemoryRouter>,
  );
  return container.textContent ?? "";
}

describe("política de privacidad", () => {
  it("no afirma que no se recolectan datos ni se presenta como texto provisorio", () => {
    const t = texto().toLowerCase();
    expect(t).not.toMatch(/no recolecta/);
    expect(t).not.toMatch(/todavía no recolecta/);
    expect(t).not.toMatch(/provisori/);
  });

  it("declara los datos que se piden y la identificación por huellas", () => {
    const t = texto();
    for (const dato of ["Email", "Nombre y teléfono", "Dirección IP", "Sesión", "Código de acceso", "huella"]) {
      expect(t, dato).toContain(dato);
    }
  });

  it("nombra a cada proveedor listado, sin repetirlos", () => {
    const t = texto();
    const nombres = PROVEEDORES.map((p) => p.nombre);
    expect(new Set(nombres).size).toBe(nombres.length);
    for (const nombre of nombres) expect(t, nombre).toContain(nombre);
    for (const esperado of ["Resend", "Telegram", "Cloudflare", "Turnstile", "Sentry", "Google Calendar"]) {
      expect(nombres).toContain(esperado);
    }
  });

  it("muestra cada plazo tal como lo declara la constante", () => {
    const t = texto();
    expect(t).toContain(`valen ${PLAZOS.codigoVigenciaMinutos} minutos`);
    expect(t).toContain(`hasta ${PLAZOS.topesConservacionMinutos} minutos`);
    expect(t).toContain(`hasta ${PLAZOS.sesionDias} días`);
    expect(t).toContain(`pasan ${PLAZOS.sesionInactividadDias} días sin usarla`);
    expect(t).toContain(`menos de ${PLAZOS.verificacionRecienteMinutos} minutos`);
  });

  it("los plazos son enteros positivos", () => {
    for (const valor of Object.values(PLAZOS)) {
      expect(Number.isInteger(valor) && valor > 0).toBe(true);
    }
  });

  it("menciona los derechos de la Ley 25.326 y el contacto", () => {
    const t = texto();
    for (const palabra of ["Ley 25.326", "acceder", "rectificarlos", "suprimirlos"]) expect(t, palabra).toContain(palabra);
    expect(screen.getByRole("link", { name: EMAIL_CONTACTO })).toHaveAttribute("href", `mailto:${EMAIL_CONTACTO}`);
  });

  it("muestra la versión vigente y no tiene scripts ni estilos en línea (CSP sin unsafe-*)", () => {
    const { container } = render(
      <MemoryRouter>
        <Privacidad />
      </MemoryRouter>,
    );
    expect(screen.getByTestId("version-politica")).toHaveTextContent(VERSION_POLITICA);
    expect(container.querySelector("script, [style], [onclick]")).toBeNull();
  });
});

describe("política de privacidad: reportes de un negocio", () => {
  it("dice cómo se trata el reporte: por email, sin datos de quien denuncia y con huella de IP de una hora", () => {
    const t = texto();
    expect(t).toContain("Reportar este negocio");
    expect(t).toMatch(/se envían por email al equipo de Agendemos y no se guardan en nuestra base de datos/);
    expect(t).toMatch(/el email no incluye tu dirección IP/);
    expect(t).toMatch(/se elimina sola en una hora/);
  });
});
