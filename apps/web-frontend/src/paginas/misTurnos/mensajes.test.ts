import { describe, expect, it } from "vitest";
import { ErrorApi } from "../../api/cliente";
import { textoDemasiadosCambios } from "../../compartido/turnos";
import { falloDeTurno } from "./mensajes";

function tope(motivo: string | null): ErrorApi {
  return new ErrorApi(409, "demasiados_cambios", "x", { motivo });
}

describe("falloDeTurno con demasiados_cambios", () => {
  it.each(["mover", "cancelar"] as const)("para la acción %s: contactar al negocio, sin reintentar ni elegir otro horario", (accion) => {
    const fallo = falloDeTurno(tope("turno"), accion);
    expect(fallo.tipo).toBe("fuera_de_plazo");
    expect(fallo.mensaje).toMatch(/comunicate con el negocio/);
    expect(fallo.mensaje).not.toMatch(/reintent|elegí otro/i);
  });

  it("el tope del turno dice que ese turno ya se movió el máximo de veces", () => {
    expect(falloDeTurno(tope("turno"), "mover").mensaje).toBe(textoDemasiadosCambios("turno"));
    expect(textoDemasiadosCambios("turno")).toMatch(/Este turno ya se movió el máximo de veces/);
  });

  it("el tope del cliente dice que llegó al máximo con sus turnos", () => {
    expect(falloDeTurno(tope("cliente"), "mover").mensaje).toMatch(/máximo de cambios de horario permitidos para tus turnos/);
  });

  it("los dos motivos dan textos distintos y sin motivo hay uno genérico que también manda al negocio", () => {
    const turno = falloDeTurno(tope("turno"), "mover").mensaje;
    const cliente = falloDeTurno(tope("cliente"), "mover").mensaje;
    const generico = falloDeTurno(tope(null), "mover").mensaje;
    expect(new Set([turno, cliente, generico]).size).toBe(3);
    expect(generico).toMatch(/comunicate con el negocio/);
  });
});
