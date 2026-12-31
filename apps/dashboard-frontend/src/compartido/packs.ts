import type { Pack } from "../api/turnos";
import { fechaCorta } from "./fechaCorta";

const agotado = (p: Pack) => p.used_sessions >= p.total_sessions;
const vencido = (p: Pack) => p.expires_at !== null && new Date(p.expires_at) < new Date();

/** Ya no le quedan sesiones que usar, por consumo o por fecha. */
export const packTerminado = (p: Pack) => agotado(p) || vencido(p);

/** "vence el 9 dic", "sin vencimiento", "Agotado" o "Venció el 9 dic". */
export function vencimientoDePack(p: Pack): string {
  if (agotado(p)) return "Agotado";
  if (p.expires_at === null) return "sin vencimiento";
  return `${vencido(p) ? "Venció" : "vence"} el ${fechaCorta(p.expires_at)}`;
}
