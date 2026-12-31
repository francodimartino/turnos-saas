import { ErrorApi, solicitar } from "./cliente";
import type { Esquemas } from "./tipos";

export type CodigoPedido = Esquemas["CodigoPedidoOut"];
export type SesionIniciada = Esquemas["SesionIniciadaOut"];

const rutaNegocio = (slug: string) => `/negocios/${encodeURIComponent(slug)}`;

/** Estado de la sesión del negocio. `emailEnmascarado` ya viene enmascarado del servidor: se muestra tal cual. */
export interface SesionConsultada {
  autenticada: boolean;
  emailEnmascarado: string | null;
}

/**
 * `GET /negocios/{slug}/sesion`: ¿la persona ya tiene sesión en este negocio? La sesión es una cookie `HttpOnly` que el
 * navegador manda sola: acá solo se pregunta, nunca se lee. Un 401 `sesion_invalida` es "no hay sesión" (no un error);
 * cualquier otro fallo sigue siendo un error.
 */
export async function consultarSesion(slug: string, senal?: AbortSignal): Promise<SesionConsultada> {
  try {
    const sesion = await solicitar<Esquemas["SesionActualOut"]>(`${rutaNegocio(slug)}/sesion`, { senal });
    return { autenticada: sesion.autenticada, emailEnmascarado: sesion.autenticada ? (sesion.email_enmascarado ?? null) : null };
  } catch (e) {
    if (e instanceof ErrorApi && e.estado === 401) return { autenticada: false, emailEnmascarado: null };
    throw e;
  }
}

/** `POST /negocios/{slug}/codigos`: manda un código de 6 dígitos al email. Responde igual exista o no el email. */
export function pedirCodigo(slug: string, email: string, turnstileToken: string | null, senal?: AbortSignal): Promise<CodigoPedido> {
  return solicitar<CodigoPedido>(`${rutaNegocio(slug)}/codigos`, {
    metodo: "POST",
    cuerpo: { email, turnstile_token: turnstileToken },
    senal,
  });
}

/** `POST /negocios/{slug}/sesion`: canjea el código por una sesión; el backend la deja en una cookie. */
type OyenteDeSesion = (slug: string, email: string | null) => void;
const oyentes = new Set<OyenteDeSesion>();

/** Avisa cada vez que se abre una sesión (con su email) o se cierra (`null`): lo guardado de antes puede ser de otra persona. */
export function alCambiarDeSesion(oyente: OyenteDeSesion): void {
  oyentes.add(oyente);
}

export async function iniciarSesion(slug: string, email: string, codigo: string, senal?: AbortSignal): Promise<SesionIniciada> {
  const iniciada = await solicitar<SesionIniciada>(`${rutaNegocio(slug)}/sesion`, { metodo: "POST", cuerpo: { email, codigo }, senal });
  oyentes.forEach((o) => o(slug, email));
  return iniciada;
}

/**
 * `POST /negocios/{slug}/sesion/reautenticar`: con la sesión vigente, canjea un código nuevo para volver a verificar el email
 * (lo piden ver y borrar los propios datos). El email tiene que ser el de la ficha.
 */
export function reautenticar(slug: string, email: string, codigo: string, senal?: AbortSignal): Promise<Esquemas["ReautenticadaOut"]> {
  return solicitar<Esquemas["ReautenticadaOut"]>(`${rutaNegocio(slug)}/sesion/reautenticar`, { metodo: "POST", cuerpo: { email, codigo }, senal });
}

/** `POST /negocios/{slug}/sesion/cerrar`: revoca la sesión y el servidor borra la cookie. Sin sesión (401) ya está cerrada. */
export async function cerrarSesion(slug: string, senal?: AbortSignal): Promise<void> {
  try {
    await solicitar<Esquemas["SesionCerradaOut"]>(`${rutaNegocio(slug)}/sesion/cerrar`, { metodo: "POST", senal });
  } catch (e) {
    if (!(e instanceof ErrorApi && e.estado === 401)) throw e;
  }
  oyentes.forEach((o) => o(slug, null));
}
