import type { ReactNode } from "react";
import { EstadoCargando, EstadoError } from "./ui/Estados";
import type { Carga } from "./useCarga";

/** Muestra "Cargando…", el error o los datos de una `Carga`. */
export function ConCarga<T>({ carga, hijos }: { carga: Carga<T>; hijos: (datos: T) => ReactNode }) {
  if (carga.tipo === "cargando") return <EstadoCargando />;
  if (carga.tipo === "error") return <EstadoError mensaje={carga.mensaje} />;
  return <>{hijos(carga.datos)}</>;
}
