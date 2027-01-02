import { mensajeDeError } from "../compartido/mensajesDeError";
import { recordarPersona, cambiandoDeSesion, cambiarDeSesion, avisandoAlResto, leyendoIdentidad, ErrorApi, solicitar, solicitarSinContenido } from "./cliente";
import { avisarCambioDeSesion } from "./avisoDeSesion";
import type { Esquemas } from "./tipos";

export type RespuestaLogin = Esquemas["SiguientePasoOut"];
export type SiguientePaso = RespuestaLogin["siguiente_paso"];
export type EnrolamientoMfa = Esquemas["EnrolarMFAOut"];
/** El contrato publica `aal` como string plano; el panel solo distingue estos dos niveles. */
export type Aal = "aal1" | "aal2";

export const CODIGO_SIN_ACCESO = "sin_acceso_admin";

export interface Sesion {
  userId: string;
  aal: Aal;
  /** Primer factor TOTP verificado de la cuenta; `null` si el backend no devolvió ninguno. */
  factorMfaId: string | null;
}

/** `turnstileToken` solo se manda si el captcha está configurado (hay site key); si no, el body queda igual que siempre. */
export async function login(email: string, password: string, turnstileToken?: string): Promise<RespuestaLogin> {
  const cuerpo =
    turnstileToken === undefined ? { email, password } : { email, password, turnstile_token: turnstileToken };
  return cambiandoDeSesion(async () => {
    const respuesta = await avisandoAlResto(() => solicitar<RespuestaLogin>("/auth/login", { metodo: "POST", cuerpo }));
    // Lo pedido antes de ingresar es de otra sesión.
    cambiarDeSesion();
    return respuesta;
  });
}

function textoEspera(segundos: number): string {
  if (segundos < 60) return `${segundos} ${segundos === 1 ? "segundo" : "segundos"}`;
  const minutos = Math.ceil(segundos / 60);
  return `${minutos} ${minutos === 1 ? "minuto" : "minutos"}`;
}

/** Mensaje en español para un error de `POST /auth/login`, incluidos los del captcha y el límite de intentos. */
export function mensajeDeErrorLogin(e: unknown): string {
  if (!(e instanceof ErrorApi)) return "No se pudo iniciar sesión";
  switch (e.codigo) {
    case "turnstile_invalido":
      return "No pudimos verificar que sos una persona. Probá de nuevo.";
    case "turnstile_no_disponible":
      return "La verificación anti-bots no está disponible en este momento. Probá de nuevo en unos segundos.";
    case "demasiados_intentos":
      return e.reintentarEnSeg === null
        ? "Demasiados intentos. Esperá un rato antes de volver a probar."
        : `Demasiados intentos. Probá de nuevo en ${textoEspera(e.reintentarEnSeg)}.`;
    default:
      return mensajeDeError(e, "No se pudo iniciar sesión");
  }
}

export function enrolarMfa(): Promise<EnrolamientoMfa> {
  return solicitar("/auth/mfa/enrolar", { metodo: "POST" });
}

export function verificarMfa(
  factorId: string,
  codigo: string,
): Promise<Esquemas["MFAVerificadaOut"]> {
  return avisandoAlResto(() => solicitar("/auth/mfa/verificar", { metodo: "POST", cuerpo: { factor_id: factorId, codigo } }));
}

/** Lo pedido antes de salir o mientras se sale queda sin dueño: se cuenta el cambio antes y después. */
export function cerrarSesion(): Promise<void> {
  return cambiandoDeSesion(async () => {
    cambiarDeSesion();
    try {
      await solicitarSinContenido("/auth/logout", { metodo: "POST" });
    } finally {
      cambiarDeSesion();
      avisarCambioDeSesion();
    }
  });
}

function esAal(valor: string): valor is Aal {
  return valor === "aal1" || valor === "aal2";
}

function desdeRespuesta(r: Esquemas["SesionOut"]): Sesion {
  // Un nivel que el panel no conoce no cuenta como verificado con MFA: se trata como aal1.
  return {
    userId: r.user_id,
    aal: esAal(r.aal) ? r.aal : "aal1",
    factorMfaId: r.factor_mfa_id ? r.factor_mfa_id : null,
  };
}

/** Quién soy. Si el access token venció, `solicitar` renueva con el refresh token (cookie) y reintenta una vez. */
export async function obtenerSesion(): Promise<Sesion> {
  const sesion = desdeRespuesta(await leyendoIdentidad(() => solicitar<Esquemas["SesionOut"]>("/auth/sesion")));
  recordarPersona(sesion.userId);
  return sesion;
}

/** La cuenta existe pero no es administradora de la plataforma (403 `sin_acceso_admin`). */
export function esSinAcceso(e: unknown): boolean {
  return e instanceof ErrorApi && e.estado === 403 && e.codigo === CODIGO_SIN_ACCESO;
}
