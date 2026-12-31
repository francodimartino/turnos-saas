import { useEffect, useState, type ReactNode } from "react";
import { Boton } from "./ui/Boton";
import type { Carga } from "./useCarga";

/** Cargando: bloques con la forma de las filas, sin giradores, que recién aparecen a los 300 ms. */
export function Cargando() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const espera = window.setTimeout(() => setVisible(true), 300);
    return () => window.clearTimeout(espera);
  }, []);
  return (
    <div className="lista-cargando" role="status" aria-busy="true">
      <span className="ui-solo-lectores">Cargando…</span>
      {visible && [0, 1, 2].map((i) => <span key={i} className="lista-bloque" aria-hidden="true" />)}
    </div>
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
      <div className="ui-estado ui-estado-error">
        <div role="alert">
          <p className="ui-estado-titulo">Algo se trabó.</p>
          <p>No pudimos cargar {que}. Tus turnos siguen guardados.</p>
        </div>
        <Boton variante="contorno" onClick={reintentar}>
          Reintentar
        </Boton>
      </div>
    );
  }
  return <>{children(carga.datos)}</>;
}
