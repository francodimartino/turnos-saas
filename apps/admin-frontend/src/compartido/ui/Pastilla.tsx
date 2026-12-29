import type { ComponentProps } from "react";
import { clases } from "./clases";

interface PropsDePastilla extends ComponentProps<"span"> {
  /** El texto dice el estado: el color solo refuerza. */
  tono?: "neutro" | "marca" | "alerta" | "urgente" | "exito" | "error";
}

/** Etiqueta de estado, sin interacción. */
export function Pastilla({ tono = "neutro", className, ...resto }: PropsDePastilla) {
  return <span {...resto} className={clases("ui-pastilla", `ui-pastilla-${tono}`, className)} />;
}

/** Opción que se prende y se apaga (filtros, profesionales). */
export function Chip({ seleccionado, className, ...resto }: ComponentProps<"button"> & { seleccionado: boolean }) {
  return <button {...resto} type="button" aria-pressed={seleccionado} className={clases("ui-chip", className)} />;
}
