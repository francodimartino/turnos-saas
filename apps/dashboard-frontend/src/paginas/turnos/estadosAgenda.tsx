import { Boton } from "../../compartido/ui/Boton";
import { AlgoSeTrabo, Esqueleto } from "../../compartido/ui/Estados";

/** Cargando: bloques con la forma de la grilla. */
export function EsqueletoAgenda() {
  return (
    <Esqueleto className="agenda-esqueleto">
      {[0, 1, 2].map((i) => <span key={i} className="agenda-esqueleto-columna" aria-hidden="true" />)}
    </Esqueleto>
  );
}

export function ErrorDeAgenda({ alReintentar }: { alReintentar: () => void }) {
  return (
    <AlgoSeTrabo
      mensaje="No pudimos cargar la agenda. Tus turnos siguen guardados."
      accion={
        <Boton variante="contorno" onClick={alReintentar}>
          Reintentar
        </Boton>
      }
    />
  );
}
