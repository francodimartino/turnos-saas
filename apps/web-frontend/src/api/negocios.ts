import { solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

export type Negocio = Esquemas["NegocioOut"];

/**
 * `GET /negocios/{slug}`. Con un slug anterior el backend responde 301 y el navegador sigue solo hasta el vigente:
 * `Negocio.slug` es siempre la dirección vigente, que puede diferir de la pedida.
 */
export function verNegocio(slug: string, senal?: AbortSignal): Promise<Negocio> {
  return solicitar<Negocio>(`/negocios/${encodeURIComponent(slug)}`, { senal });
}
