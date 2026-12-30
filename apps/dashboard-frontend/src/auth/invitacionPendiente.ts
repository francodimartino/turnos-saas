/**
 * La invitación que la persona eligió aceptar antes de tener sesión, para retomarla después de ingresar, del segundo
 * factor o de recuperar la contraseña.
 *
 * Se guarda en `localStorage` porque el enlace de recuperación abre otra pestaña. No es un secreto (solo la cuenta
 * invitada puede aceptarla) y caduca sola.
 */
const CLAVE = "invitacion-pendiente";
/** El enlace para recuperar la contraseña vence en una hora. */
const VIGENCIA_MS = 2 * 60 * 60 * 1000;
const FORMA_DE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function esIdDeInvitacion(valor: string | undefined): valor is string {
  return valor !== undefined && FORMA_DE_ID.test(valor);
}

export function rutaDeInvitacion(id: string): string {
  return `/invitaciones/${id}`;
}

export function recordarInvitacion(id: string): void {
  try {
    window.localStorage.setItem(CLAVE, JSON.stringify({ id, vence: Date.now() + VIGENCIA_MS }));
  } catch {
    // Sin almacenamiento se pierde al salir de la pantalla: el enlace del email sigue sirviendo.
  }
}

export function olvidarInvitacion(): void {
  try {
    window.localStorage.removeItem(CLAVE);
  } catch {
    // Nada que borrar.
  }
}

export function invitacionPendiente(): string | null {
  try {
    const guardada = JSON.parse(window.localStorage.getItem(CLAVE) ?? "null") as { id?: string; vence?: number } | null;
    if (guardada && esIdDeInvitacion(guardada.id) && (guardada.vence ?? 0) > Date.now()) return guardada.id;
  } catch {
    return null;
  }
  olvidarInvitacion();
  return null;
}
