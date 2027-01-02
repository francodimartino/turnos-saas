import { recordarPersona, cambiandoDeSesion, cambiarDeSesion, avisandoAlResto, leyendoIdentidad, solicitar, solicitarSinContenido, renovandoEnComun } from "./cliente";
import { avisarCambioDeSesion } from "./avisoDeSesion";
import { olvidarNegocio } from "./negocioActivo";

import type { Esquemas } from "./tipos";

export type RespuestaLogin = Esquemas["SiguientePasoOut"];
export type SiguientePaso = RespuestaLogin["siguiente_paso"];
export type EnrolamientoMfa = Esquemas["EnrolarMFAOut"];
export type Aal = "aal1" | "aal2";

export interface Sesion {
  userId: string;
  tenantId: string;
  isOwner: boolean;
  aal: Aal;
  /** `permission_key`s del usuario. El owner no los necesita: los tiene todos (§2.4). */
  permisos: string[];
  /** Factor TOTP verificado de la cuenta; `null` si no tiene o el backend no pudo averiguarlo. */
  factorMfaId: string | null;
}


export type Negocio = Esquemas["NegocioOut"];

/** Un pedido que abre sesión: si sale bien, lo pedido antes es de otra. */
function ingresar<T>(ruta: string, cuerpo: unknown): Promise<T> {
  return cambiandoDeSesion(async () => {
    const respuesta = await avisandoAlResto(() => solicitar<T>(ruta, { metodo: "POST", cuerpo }));
    cambiarDeSesion();
    return respuesta;
  });
}

/**
 * `turnstileToken` solo se manda si hay widget activo (sin site key el cuerpo queda como siempre). `invitacionId` es
 * la invitación que la cuenta quiere aceptar: deja ingresar a una que todavía no tiene ningún negocio.
 */
export function login(
  email: string,
  password: string,
  turnstileToken?: string,
  invitacionId?: string | null,
): Promise<RespuestaLogin> {
  // El negocio se elige en cada ingreso.
  olvidarNegocio();
  return ingresar("/auth/login", {
    email,
    password,
    ...(turnstileToken ? { turnstile_token: turnstileToken } : {}),
    ...(invitacionId ? { tenant_user_id: invitacionId } : {}),
  });
}

/** De quién es la sesión cuando `/auth/sesion` la rechaza, como a una cuenta invitada que todavía no tiene negocio. */
export async function identificarCuenta(): Promise<void> {
  const cuenta = await leyendoIdentidad(() => solicitar<Esquemas["CuentaOut"]>("/auth/cuenta"));
  recordarPersona(cuenta.user_id, "/auth/cuenta");
}

/** Los negocios de la cuenta; no hace falta haber elegido ninguno. */
export async function listarNegocios(): Promise<Negocio[]> {
  return (await solicitar<Esquemas["NegociosOut"]>("/auth/negocios")).negocios;
}

export function entrarANegocio(tenantId: string): Promise<Esquemas["ContextoNegocioOut"]> {
  return solicitar(`/auth/negocios/${encodeURIComponent(tenantId)}/entrar`, { metodo: "POST" });
}

export type Invitacion = Esquemas["InvitacionPendienteOut"];

/** Las invitaciones que la cuenta de la sesión todavía no aceptó; no hace falta tener ningún negocio. */
export async function listarInvitaciones(): Promise<Invitacion[]> {
  return (await solicitar<Esquemas["InvitacionesOut"]>("/auth/invitaciones")).invitaciones;
}

/** La cuenta de la sesión acepta su invitación pendiente. Después hay que llamar a `refrescarSesion`. */
export function aceptarInvitacionPendiente(tenantUserId: string): Promise<Esquemas["InvitacionAceptadaOut"]> {
  return solicitar(`/auth/invitaciones/${encodeURIComponent(tenantUserId)}/aceptar`, { metodo: "POST" });
}

/** Renueva el token para que ya incluya el negocio recién aceptado. */
export function refrescarSesion(): Promise<Esquemas["RefrescoOut"]> {
  return renovandoEnComun(() => solicitar<Esquemas["RefrescoOut"]>("/auth/refrescar", { metodo: "POST" }));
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

export function aceptarInvitacion(tokenHash: string, password: string, turnstileToken?: string): Promise<RespuestaLogin> {
  olvidarNegocio();
  return ingresar("/auth/invitacion/aceptar", {
    token_hash: tokenHash,
    password,
    ...(turnstileToken ? { turnstile_token: turnstileToken } : {}),
  });
}

/** Pide el email de recuperación. El backend responde igual exista o no la cuenta. */
export function pedirRecuperacion(email: string, turnstileToken?: string): Promise<Esquemas["PedirRecuperacionOut"]> {
  return solicitar("/auth/recuperar", {
    metodo: "POST",
    cuerpo: { email, ...(turnstileToken ? { turnstile_token: turnstileToken } : {}) },
  });
}

/** Fija la contraseña con el enlace del email; `codigo` es el TOTP si la cuenta tiene segundo factor. */
export function fijarContrasena(
  tokenHash: string,
  password: string,
  codigo?: string,
  turnstileToken?: string,
): Promise<Esquemas["FijarContrasenaOut"]> {
  // Cambiar la contraseña por el enlace cierra la sesión de este navegador.
  return avisandoAlResto(() =>
    solicitar("/auth/recuperar/confirmar", {
      metodo: "POST",
      cuerpo: {
        token_hash: tokenHash,
        password,
        ...(codigo ? { codigo } : {}),
        ...(turnstileToken ? { turnstile_token: turnstileToken } : {}),
      },
    }),
  );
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

function desdeRespuesta(r: Esquemas["SesionOut"]): Sesion {
  return {
    userId: r.user_id,
    tenantId: r.tenant_id ?? "",
    isOwner: r.is_owner ?? false,
    aal: r.aal === "aal2" ? "aal2" : "aal1",
    permisos: r.permisos ?? [],
    factorMfaId: r.factor_mfa_id ? r.factor_mfa_id : null,
  };
}

/** Quién soy. Si el access token venció, `solicitar` renueva con el refresh token (cookie) y reintenta una vez. */
export async function obtenerSesion(): Promise<Sesion> {
  const sesion = desdeRespuesta(await leyendoIdentidad(() => solicitar<Esquemas["SesionOut"]>("/auth/sesion")));
  recordarPersona(sesion.userId);
  return sesion;
}
