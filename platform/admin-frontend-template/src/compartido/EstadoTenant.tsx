import type { ComponentProps } from "react";
import { esEstadoTenant, type EstadoTenant } from "../api/panel";
import { Pastilla } from "./ui/Pastilla";

export type Tono = NonNullable<ComponentProps<typeof Pastilla>["tono"]>;

export const ETIQUETAS_ESTADO: Record<EstadoTenant, string> = {
  active: "Activo",
  suspended: "Suspendido",
  inactive: "De baja",
  purging: "Purgando",
  purged: "Purgado",
};

const TONOS: Record<EstadoTenant, Tono> = {
  active: "exito",
  suspended: "alerta",
  inactive: "error",
  purging: "alerta",
  purged: "neutro",
};

/** Estado del negocio (§2.2). El texto siempre dice el estado: el color solo refuerza. */
export function PastillaEstadoTenant({ estado }: { estado: string }) {
  const conocido = esEstadoTenant(estado);
  return <Pastilla tono={conocido ? TONOS[estado] : "neutro"}>{conocido ? ETIQUETAS_ESTADO[estado] : estado}</Pastilla>;
}
