import { useState, type ReactNode } from "react";
import { Boton } from "../../compartido/ui/Boton";
import { AlgoSeTrabo, Esqueleto } from "../../compartido/ui/Estados";
import { useCarga } from "../../compartido/useCarga";

interface Props<T> {
  cargar: () => Promise<T>;
  /** Para el error: "No pudimos cargar {que}." */
  que: string;
  /** Lo que va arriba de la espera y del error (el título de la pantalla). */
  antes?: ReactNode;
  children: (datos: T) => ReactNode;
}

function Intento<T>({ cargar, que, antes, children, repetido, alReintentar }: Props<T> & { repetido: boolean; alReintentar: () => void }) {
  const { carga } = useCarga(cargar);
  if (carga.estado === "cargando") {
    return (
      <>
        {antes}
        <Esqueleto className="disp-esqueleto" enfocable tomarFoco={repetido}>
          {[0, 1, 2].map((i) => <span key={i} className="disp-esqueleto-fila" aria-hidden="true" />)}
        </Esqueleto>
      </>
    );
  }
  if (carga.estado === "error") {
    return (
      <>
        {antes}
        <AlgoSeTrabo
          mensaje={<>No pudimos cargar {que}. Tus turnos siguen guardados.</>}
          accion={
            <Boton variante="contorno" onClick={alReintentar}>
              Reintentar
            </Boton>
          }
        />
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
