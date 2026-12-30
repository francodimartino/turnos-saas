import { useEffect, useRef, type ReactNode } from "react";
import { EstadoCargando, EstadoError } from "../../compartido/ui/Estados";
import type { Carga } from "../../compartido/useCarga";
import { iniciales } from "./presentacion";

export function Avatar({ nombre }: { nombre: string | null | undefined }) {
  return (
    <span className="clientes-avatar" aria-hidden="true">
      {iniciales(nombre)}
    </span>
  );
}

/**
 * Lleva el foco a lo que se acaba de abrir: en pantallas angostas la ficha queda arriba de la lista y, sin esto,
 * tocar "Ver" no parece hacer nada.
 */
export function useFocoAlAbrir() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return ref;
}

interface PropsEstado<T> {
  carga: Carga<T>;
  reintentar: () => void;
  children: (datos: T) => ReactNode;
}

/** Carga y error con la forma del sistema de diseño. */
export function EstadoDeCarga<T>({ carga, reintentar, children }: PropsEstado<T>) {
  if (carga.estado === "cargando") return <EstadoCargando />;
  if (carga.estado === "error") return <EstadoError mensaje={carga.mensaje} alReintentar={reintentar} />;
  return <>{children(carga.datos)}</>;
}
