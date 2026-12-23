import { solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

export type PedidoDeDenuncia = Esquemas["DenunciaIn"];
export type MotivoDeDenuncia = PedidoDeDenuncia["motivo"];

/**
 * `POST /negocios/{slug}/reportes`: denuncia un negocio. Responde 202 igual exista o no el negocio, así que no revela
 * qué direcciones son reales. No lleva sesión ni datos de quien denuncia.
 */
export function denunciarNegocio(slug: string, pedido: PedidoDeDenuncia, senal?: AbortSignal): Promise<Esquemas["DenunciaOut"]> {
  return solicitar<Esquemas["DenunciaOut"]>(`/negocios/${encodeURIComponent(slug)}/reportes`, { metodo: "POST", cuerpo: pedido, senal });
}
