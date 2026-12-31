import { useEffect, useRef, useState, type ReactNode } from "react";
import { Boton } from "../../compartido/ui/Boton";
import { useCarga } from "../../compartido/useCarga";

interface Props<T> {
  cargar: () => Promise<T>;
  /** Para el error: "No pudimos cargar {que}." */
  que: string;
  /** Lo que va arriba de la espera y del error (el título de la pantalla). */
  antes?: ReactNode;
  children: (datos: T) => ReactNode;
}

/** Cargando: bloques con la forma de la lista, sin giradores, que recién aparecen a los 300 ms. */
function Esqueleto({ tomarFoco }: { tomarFoco: boolean }) {
  const caja = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (tomarFoco) caja.current?.focus();
    const espera = window.setTimeout(() => setVisible(true), 300);
    return () => window.clearTimeout(espera);
  }, [tomarFoco]);
  return (
    <div ref={caja} className="disp-esqueleto" role="status" aria-busy="true" tabIndex={-1}>
      <span className="ui-solo-lectores">Cargando…</span>
      {visible && [0, 1, 2].map((i) => <span key={i} className="disp-esqueleto-fila" aria-hidden="true" />)}
    </div>
  );
}

function Intento<T>({ cargar, que, antes, children, repetido, alReintentar }: Props<T> & { repetido: boolean; alReintentar: () => void }) {
  const { carga } = useCarga(cargar);
  if (carga.estado === "cargando") {
    return (
      <>
        {antes}
        <Esqueleto tomarFoco={repetido} />
      </>
    );
  }
  if (carga.estado === "error") {
    return (
      <>
        {antes}
        <div className="ui-estado ui-estado-error">
          <div role="alert">
            <p className="ui-estado-titulo">Algo se trabó.</p>
            <p>No pudimos cargar {que}. Tus turnos siguen guardados.</p>
          </div>
          <Boton variante="contorno" onClick={alReintentar}>
            Reintentar
          </Boton>
        </div>
      </>
    );
  }
  return <>{children(carga.datos)}</>;
}

/** Lee del servidor y dibuja la espera o el error. Cada reintento arranca de cero: el error anterior no queda a la vista. */
export function Cargado<T>(props: Props<T>) {
  const [intento, setIntento] = useState(0);
  return <Intento key={intento} {...props} repetido={intento > 0} alReintentar={() => setIntento((n) => n + 1)} />;
}
