import type { Sesion } from "../api/auth";
import type { Permiso } from "../api/generado/permisos";

/** Bloque de la navegación al que pertenece la sección. */
export type Grupo = "dia" | "catalogo" | "local" | "cuenta";

export interface Seccion {
  ruta: string;
  etiqueta: string;
  /** `permission_key` (§2.4) que habilita la sección. Sin valor: visible para todo usuario con sesión. */
  permiso?: Permiso;
  grupo?: Grupo;
  /** En el celular queda a la vista en la barra inferior; el resto va en "Más". */
  enBarra?: boolean;
}

/** El owner implica todos los permisos (§2.4); el resto, solo los que tiene asignados. */
export function tienePermiso(sesion: Sesion, permiso: Permiso | undefined): boolean {
  if (permiso === undefined) return true;
  return sesion.isOwner || sesion.permisos.includes(permiso);
}

/** Es solo experiencia de usuario: el backend vuelve a chequear el permiso en cada endpoint. */
export function seccionesVisibles(secciones: readonly Seccion[], sesion: Sesion): Seccion[] {
  return secciones.filter((s) => tienePermiso(sesion, s.permiso));
}
