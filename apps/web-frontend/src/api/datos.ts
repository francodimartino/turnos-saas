import { solicitar, solicitarSinContenido } from "./cliente";
import type { Esquemas } from "./tipos";

export type MisDatos = Esquemas["MisDatosOut"];
export type CanalPropio = Esquemas["CanalOut"];

const rutaDatos = (slug: string) => `/negocios/${encodeURIComponent(slug)}/mis-datos`;

/**
 * `GET /negocios/{slug}/mis-datos`: los datos de la propia ficha. Exige la sesión (401 `sesion_invalida`) y un código
 * verificado hace menos de 10 minutos (403 `requiere_codigo_reciente`); los dos llegan como `ErrorApi`.
 */
export function verMisDatos(slug: string, senal?: AbortSignal): Promise<MisDatos> {
  return solicitar<MisDatos>(rutaDatos(slug), { senal });
}

/**
 * `DELETE /negocios/{slug}/mis-datos`: borra los datos de la ficha y cierra todas sus sesiones (204; el servidor borra la
 * cookie). Mismos 401 y 403 que al verlos; 503 `borrado_no_disponible` si no se pudo y no se tocó nada.
 */
export function borrarMisDatos(slug: string, senal?: AbortSignal): Promise<void> {
  return solicitarSinContenido(rutaDatos(slug), { metodo: "DELETE", senal });
}
