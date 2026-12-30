import type { ReactNode } from "react";
import { EstadoCargando, EstadoError } from "./ui/Estados";
import type { Carga } from "./useCarga";

interface Props<T> {
  carga: Carga<T>;
  reintentar: () => void;
  children: (datos: T) => ReactNode;
}

/** Los mismos casos que `Estado`, dibujados con los componentes del sistema de diseño. */
export function EstadoDeCarga<T>({ carga, reintentar, children }: Props<T>) {
  if (carga.estado === "cargando") return <EstadoCargando />;
  if (carga.estado === "error") return <EstadoError mensaje={carga.mensaje} alReintentar={reintentar} />;
  return <>{children(carga.datos)}</>;
}
