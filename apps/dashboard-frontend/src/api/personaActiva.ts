/**
 * Quién está adentro y en qué negocio, según la última respuesta de la sesión. Lo anota `SesionContext` antes de que
 * React vuelva a pintar, así quien se está desmontando ya ve el cambio y no manda nada a nombre de otra persona.
 */
let persona: string | null = null;

export const personaActiva = (): string | null => persona;

export function anotarPersona(sesion: { userId: string; tenantId: string } | null): void {
  persona = sesion === null ? null : `${sesion.userId}|${sesion.tenantId}`;
}
