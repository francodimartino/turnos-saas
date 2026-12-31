import { solicitar, solicitarSinContenido } from "./cliente";
import type { Esquemas } from "./tipos";

export type MisDatos = Esquemas["MisDatosOut"];
export type CanalPropio = Esquemas["CanalOut"];
export type CambioDeDatos = Partial<Esquemas["EditarDatosIn"]>;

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

/**
 * `PATCH /negocios/{slug}/mis-datos`: cambia el nombre o el teléfono (lo que no se manda no se toca). Mismos 401 y 403
 * que al verlos; 422 `nombre_invalido`, `telefono_invalido` o `sin_cambios`.
 */
export function editarMisDatos(slug: string, cambio: CambioDeDatos, senal?: AbortSignal): Promise<MisDatos> {
  return solicitar<MisDatos>(rutaDatos(slug), { metodo: "PATCH", cuerpo: cambio, senal });
}

/** Manda un código al email nuevo (con sesión y código reciente; Turnstile y los topes de siempre). */
export function pedirCodigoDeEmail(slug: string, email: string, turnstileToken: string | null, senal?: AbortSignal): Promise<Esquemas["CodigoPedidoOut"]> {
  return solicitar<Esquemas["CodigoPedidoOut"]>(`${rutaDatos(slug)}/email/codigos`, { metodo: "POST", cuerpo: { email, turnstile_token: turnstileToken }, senal });
}

/**
 * Con el código recibido cambia el email: cierra las demás sesiones y pone una cookie nueva. 401 `codigo_invalido` o
 * `sesion_invalida`, 409 `email_no_disponible`.
 */
export function cambiarEmail(slug: string, email: string, codigo: string, senal?: AbortSignal): Promise<MisDatos> {
  return solicitar<MisDatos>(`${rutaDatos(slug)}/email`, { metodo: "POST", cuerpo: { email, codigo }, senal });
}
