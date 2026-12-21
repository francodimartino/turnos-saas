import { solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

export type Reserva = Esquemas["ReservaOut"];
export type PedidoDeReserva = Esquemas["ReservaIn"];

/**
 * `POST /negocios/{slug}/reservas`: exige la sesión del negocio (cookie). `inicio` lleva zona horaria.
 *
 * `clave` (un UUID por intento) viaja en `Idempotency-Key`: repetir el pedido con la misma clave y el mismo cuerpo devuelve
 * el turno ya creado en vez de crear otro.
 */
export function reservar(slug: string, pedido: PedidoDeReserva, clave: string, senal?: AbortSignal): Promise<Reserva> {
  return solicitar<Reserva>(`/negocios/${encodeURIComponent(slug)}/reservas`, {
    metodo: "POST",
    cuerpo: pedido,
    cabeceras: { "Idempotency-Key": clave },
    senal,
  });
}
