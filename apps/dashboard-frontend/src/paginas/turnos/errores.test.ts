import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { avisoDeResultado, ESTADOS_DE_AVISO } from "./errores";

const RAIZ_REPO = join(import.meta.dirname, "..", "..", "..", "..", "..");
const FUENTES_DEL_AVISO = [
  "apps/dashboard-backend/dashboard_backend/avisos_turnos.py",
  "apps/shared/turnos_dominio/avisos.py",
].map((ruta) => readFileSync(join(RAIZ_REPO, ruta), "utf8"));

describe("estado del aviso al cliente", () => {
  it.each(ESTADOS_DE_AVISO)("el backend sigue devolviendo %s", (estado) => {
    expect(FUENTES_DEL_AVISO.some((f) => f.includes(`"${estado}"`))).toBe(true);
  });

  it("el éxito normal (programado) y no_aplica no agregan mensajes", () => {
    expect(avisoDeResultado({ calendario: { estado: "no_aplica" }, aviso: "programado" })).toBeNull();
    expect(avisoDeResultado({ calendario: { estado: "no_aplica" }, aviso: "no_aplica" })).toBeNull();
  });

  it("combina Calendar con error y el aviso en cola", () => {
    const texto = avisoDeResultado({ calendario: { estado: "error" }, aviso: "pendiente_de_envio" });
    expect(texto).toMatch(/Google Calendar/);
    expect(texto).toMatch(/quedó en cola, sin envío inmediato/);
  });
});
