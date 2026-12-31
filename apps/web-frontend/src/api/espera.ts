import { solicitar, solicitarSinContenido } from "./cliente";
import type { Esquemas } from "./tipos";

export type PedidoDeEspera = Esquemas["PedidoEsperaOut"];
export type AltaEnEspera = Esquemas["PedidoEsperaIn"];
export type Franja = AltaEnEspera["franja"];

const rutaLista = (slug: string) => `/negocios/${encodeURIComponent(slug)}/lista-espera`;

/**
 * `POST /negocios/{slug}/lista-espera`: exige la sesión del negocio. Repetir el mismo pedido devuelve el que ya está (200),
 * así que un reintento no anota dos veces.
 */
export function anotarEnEspera(slug: string, pedido: AltaEnEspera, senal?: AbortSignal): Promise<PedidoDeEspera> {
  return solicitar<PedidoDeEspera>(rutaLista(slug), { metodo: "POST", cuerpo: pedido, senal });
}

/** `GET /negocios/{slug}/lista-espera`: los pedidos activos propios desde hoy. */
export async function verPedidosEnEspera(slug: string, senal?: AbortSignal): Promise<readonly PedidoDeEspera[]> {
  return (await solicitar<Esquemas["PedidosEsperaOut"]>(rutaLista(slug), { senal })).pedidos;
}

/** `DELETE /negocios/{slug}/lista-espera/{id}`: da de baja un pedido propio. Uno ya cerrado responde 404 `no_encontrado`. */
export function borrarPedidoEnEspera(slug: string, id: string, senal?: AbortSignal): Promise<void> {
  return solicitarSinContenido(`${rutaLista(slug)}/${encodeURIComponent(id)}`, { metodo: "DELETE", senal });
}
