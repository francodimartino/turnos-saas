import type { ReactNode } from "react";
import { Boton } from "./ui/Boton";
import { AlgoSeTrabo, Esqueleto } from "./ui/Estados";
import type { Carga } from "./useCarga";

/** Cargando: bloques con la forma de las filas. */
export function Cargando() {
  return (
    <Esqueleto className="lista-cargando">
      {[0, 1, 2].map((i) => <span key={i} className="lista-bloque" aria-hidden="true" />)}
    </Esqueleto>
  );
}

export function SinPermiso() {
  return <p className="lista-nota">Esta parte la maneja quien administra el negocio.</p>;
}

interface Props<T> {
  carga: Carga<T>;
  /** Lo que no se pudo cargar, con su artículo ("los servicios"). */
  que: string;
  reintentar: () => void;
  children: (datos: T) => ReactNode;
}

/** Cargando, sin permiso y error de carga, iguales para las secciones de "Más". */
export function CargaDeSeccion<T>({ carga, que, reintentar, children }: Props<T>) {
  if (carga.estado === "cargando") return <Cargando />;
  if (carga.estado === "error") {
    if (carga.sinPermiso) return <SinPermiso />;
    return (
      <AlgoSeTrabo
        mensaje={<>No pudimos cargar {que}. Tus turnos siguen guardados.</>}
        accion={
          <Boton variante="contorno" onClick={reintentar}>
            Reintentar
          </Boton>
        }
      />
    );
  }
  return <>{children(carga.datos)}</>;
}
