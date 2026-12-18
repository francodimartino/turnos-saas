import { solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

export type Reserva = Esquemas["ReservaOut"];
export type PedidoDeReserva = Esquemas["ReservaIn"];

/** `POST /negocios/{slug}/reservas`: exige la sesión del negocio (cookie). `inicio` lleva zona horaria. */
export function reservar(slug: string, pedido: PedidoDeReserva, senal?: AbortSignal): Promise<Reserva> {
  return solicitar<Reserva>(`/negocios/${encodeURIComponent(slug)}/reservas`, { metodo: "POST", cuerpo: pedido, senal });
}
