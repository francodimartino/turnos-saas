import type { Permiso } from "./generado/permisos";
import { solicitar } from "./cliente";
import { crearConClave } from "./idempotencia";

import type { Esquemas } from "./tipos";

export type MiembroStaff = Esquemas["StaffItemOut"];
export type EstadoStaff = Esquemas["EstadoStaffOut"];

export const listarStaff = () => solicitar<Esquemas["ListaStaffOut"]>("/staff");
export const invitarStaff = (email: string, nombre: string, permissionKeys: Permiso[]) =>
  crearConClave<Esquemas["InvitacionOut"]>("/staff/invitaciones", { email, nombre, permission_keys: permissionKeys });
export const cambiarPermisos = (id: string, permissionKeys: Permiso[]) =>
  solicitar<Esquemas["PermisosStaffOut"]>(`/staff/${encodeURIComponent(id)}/permisos`, {
    metodo: "PUT",
    cuerpo: { permission_keys: permissionKeys },
  });
export const cambiarOwner = (id: string, esOwner: boolean) =>
  solicitar<EstadoStaff>(`/staff/${encodeURIComponent(id)}/owner`, { metodo: "PUT", cuerpo: { is_owner: esOwner } });
/** Con `dejaDeAtender`, en la misma operación deja de recibir turnos quien atiende con esa cuenta. */
export const desactivarStaff = (id: string, dejaDeAtender = false) =>
  solicitar<EstadoStaff>(`/staff/${encodeURIComponent(id)}/desactivar`, {
    metodo: "POST",
    ...(dejaDeAtender ? { cuerpo: { deja_de_atender: true } satisfies Esquemas["BajaStaff"] } : {}),
  });
export const reactivarStaff = (id: string) =>
  solicitar<EstadoStaff>(`/staff/${encodeURIComponent(id)}/reactivar`, { metodo: "POST" });
