import { solicitar } from "./cliente";
import type { HuecosParaMover } from "./negocios";
import type { Esquemas } from "./tipos";

export type TurnoPropio = Esquemas["TurnoPropioOut"];
export type TurnoCancelado = Esquemas["TurnoCanceladoOut"];
export type Cancelacion = Esquemas["CancelacionOut"];
export type Movimiento = Esquemas["MovimientoOut"];

const rutaDeTurno = (slug: string, id: string) => `/negocios/${encodeURIComponent(slug)}/reservas/${encodeURIComponent(id)}`;

/**
 * `GET /negocios/{slug}/mis-turnos`: los turnos pendientes o confirmados que todavía no terminaron de la persona de la
 * sesión y, en `cancelados`, los que no salieron (rechazados, vencidos o cancelados) hasta 7 días después. Sin sesión es un 401 `sesion_invalida` (`ErrorApi`).
 */
export async function verMisTurnos(slug: string, senal?: AbortSignal): Promise<{ turnos: TurnoPropio[]; cancelados: TurnoCancelado[] }> {
  const r = await solicitar<Esquemas["MisTurnosOut"]>(`/negocios/${encodeURIComponent(slug)}/mis-turnos`, { senal });
  return { turnos: r.turnos, cancelados: r.cancelados ?? [] };
}

/** `POST .../reservas/{id}/cancelar`: aplica el plazo del negocio (409 `fuera_de_plazo` con `horasPlazo`). */
export function cancelarTurno(slug: string, id: string, senal?: AbortSignal): Promise<Cancelacion> {
  return solicitar<Cancelacion>(`${rutaDeTurno(slug, id)}/cancelar`, { metodo: "POST", senal });
}

/** `POST .../reservas/{id}/mover`: `inicio` lleva zona horaria. El resultado es `movido` o `pendiente_de_aprobacion`. */
export function moverTurno(slug: string, id: string, inicio: string, senal?: AbortSignal): Promise<Movimiento> {
  return solicitar<Movimiento>(`${rutaDeTurno(slug, id)}/mover`, { metodo: "POST", cuerpo: { inicio }, senal });
}

/**
 * `GET .../reservas/{id}/huecos`: los horarios para mover el turno (el servicio y el profesional son los del turno, el propio
 * turno no cuenta como ocupado y su horario actual no se ofrece). Mismo formato que los horarios de la página del negocio.
 */
export function verHuecosDeTurno(slug: string, id: string, rango: { desde: string; hasta: string }, senal?: AbortSignal): Promise<HuecosParaMover> {
  return solicitar<HuecosParaMover>(`${rutaDeTurno(slug, id)}/huecos`, { consulta: { desde: rango.desde, hasta: rango.hasta }, senal });
}
