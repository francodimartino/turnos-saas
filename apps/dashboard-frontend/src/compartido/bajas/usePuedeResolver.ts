import { usePermiso } from "../usePermiso";

/** Ver cuántos turnos quedan y pasarlos pide ver y gestionar turnos (el backend decide igual). */
export function usePuedeResolver(): boolean {
  const ver = usePermiso("view_bookings");
  const gestionar = usePermiso("approve_bookings");
  return ver && gestionar;
}
